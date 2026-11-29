"""Minimal client for the OpenData Best MCP endpoint (JSON-RPC over Streamable HTTP)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import requests

BASE_URL = "https://ai.opendata.best"
MCP_PATH = "/mcp"
PUBLIC_MCP_PATH = "/public/mcp"
PROTOCOL_VERSION = "2025-06-18"
USER_AGENT = "hf-space-opendata-best-mcp/1.0"

# The server waits for a collection job inside the call and hands back a jobId
# when the job outlasts its own wait budget, so the read timeout only has to
# cover that budget plus network latency.
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 240

SIGNUP_HINT = "your OpenData Best account (API keys page)"


class OpenDataError(Exception):
    def __init__(
        self,
        message: str,
        code: str | None = None,
        *,
        retryable: bool = False,
        charged: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.charged = charged
        self.details = details or {}


def _parse_body(resp: requests.Response) -> dict[str, Any]:
    ctype = (resp.headers.get("content-type") or "").lower()
    text = resp.text
    if "text/event-stream" in ctype:
        last: dict[str, Any] | None = None
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                msg = json.loads(chunk)
            except ValueError:
                continue
            if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                last = msg
        if last is None:
            raise OpenDataError("The OpenData Best server returned an empty event stream.", "bad_response", retryable=True)
        return last
    try:
        msg = resp.json()
    except ValueError as exc:
        raise OpenDataError("The OpenData Best server returned a response that is not JSON.", "bad_response", retryable=True) from exc
    if not isinstance(msg, dict):
        raise OpenDataError("The OpenData Best server returned an unexpected response.", "bad_response", retryable=True)
    return msg


def _tool_payload(result: dict[str, Any]) -> Any:
    data = result.get("structuredContent")
    if data is not None:
        return data
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                return json.loads(block.get("text") or "")
            except ValueError:
                return {"text": block.get("text")}
    return {}


class OpenDataClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str = BASE_URL,
        session: requests.Session | None = None,
        read_timeout: float = READ_TIMEOUT,
    ) -> None:
        # Without a key the client talks to the keyless catalog endpoint, which only
        # serves search_sources and describe_source.
        self._api_key = (api_key or "").strip()
        path = MCP_PATH if self._api_key else PUBLIC_MCP_PATH
        self._url = base_url.rstrip("/") + path
        self._session = session or requests.Session()
        self._read_timeout = read_timeout

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
            "User-Agent": USER_AGENT,
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            resp = self._session.post(
                self._url,
                json=payload,
                headers=headers,
                timeout=(CONNECT_TIMEOUT, self._read_timeout),
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise OpenDataError("The request to OpenData Best timed out. Nothing was charged; retry later.", "timeout", retryable=True) from exc
        except requests.RequestException as exc:
            raise OpenDataError(f"Could not reach OpenData Best: {exc.__class__.__name__}.", "network_error", retryable=True) from exc

        if resp.status_code in (401, 403):
            raise OpenDataError(
                f"OpenData Best rejected the API key (HTTP {resp.status_code}). Check the key or create a new one in {SIGNUP_HINT}.",
                "authentication_required",
            )
        if resp.status_code == 429:
            raise OpenDataError("OpenData Best rate limit reached. Wait a moment and retry.", "rate_limited", retryable=True)
        if resp.status_code >= 400:
            raise OpenDataError(f"OpenData Best returned HTTP {resp.status_code}.", "http_error", retryable=resp.status_code >= 500)

        msg = _parse_body(resp)
        if "error" in msg:
            err = msg.get("error") or {}
            raise OpenDataError(str(err.get("message") or "Request failed."), str(err.get("code") or "rpc_error"))

        result = msg.get("result") or {}
        data = _tool_payload(result)
        if result.get("isError"):
            err = data.get("error") if isinstance(data, dict) else None
            if not isinstance(err, dict):
                err = {"message": str(data) if data else "The tool call failed."}
            raise OpenDataError(
                str(err.get("message") or "The tool call failed."),
                str(err.get("code") or "tool_error"),
                retryable=bool(err.get("retryable")),
                charged=bool(err.get("charged")),
                details=data if isinstance(data, dict) else None,
            )
        return data

    def search_sources(self, query: str, category: str | None = None, limit: int | None = None) -> Any:
        args: dict[str, Any] = {"query": query or ""}
        if category:
            args["category"] = category
        if limit:
            args["limit"] = max(1, min(int(limit), 50))
        return self.call_tool("search_sources", args)

    def describe_source(self, site: str) -> Any:
        return self.call_tool("describe_source", {"site": site})

    def run_extraction(self, site: str, endpoint: str, arguments: dict[str, Any], max_results: int | None = None) -> Any:
        args: dict[str, Any] = {"site": site, "endpoint": endpoint, "arguments": arguments}
        if max_results:
            args["maxResults"] = int(max_results)
        return self.call_tool("run_extraction", args)

    def get_job_results(self, job_id: str, offset: int = 0) -> Any:
        return self.call_tool("get_job_results", {"jobId": job_id, "offset": max(0, int(offset or 0))})

    def get_account_usage(self) -> Any:
        return self.call_tool("get_account_usage", {})


def parse_arguments(raw: Any) -> dict[str, Any]:
    """Accept endpoint arguments as a dict or as JSON object text."""
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError as exc:
            raise ValueError("arguments must be a JSON object, for example {\"query\": \"coffee\", \"market\": \"US\"}.") from exc
        if not isinstance(value, dict):
            raise ValueError("arguments must be a JSON object, not a list or a single value.")
        return value
    raise ValueError("arguments must be a JSON object.")
