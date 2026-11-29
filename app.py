"""OpenData Best MCP Space: browse 100+ public web data sources and collect structured rows.

Catalog tools need no key. Collecting rows needs your own OpenData Best API key, sent as the
`x-opendata-api-key` header by MCP clients or typed into the "Collect rows" tab.
"""

from __future__ import annotations

import json
import os
from typing import Any

import gradio as gr

from opendata_client import OpenDataClient, OpenDataError, parse_arguments

MAX_ROWS = 100
CATALOG_COLUMNS = ["site", "title", "category", "endpoints", "unitPriceUsd", "maxRows", "shortDescription"]
SIGNUP_URL = "https://shop.opendata.best/pages/account/ai"


def _error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, OpenDataError):
        body: dict[str, Any] = {"code": exc.code, "message": str(exc), "retryable": exc.retryable, "charged": exc.charged}
        next_offset = (exc.details.get("error") or {}).get("nextOffset") if exc.details else None
        if next_offset is not None:
            body["nextOffset"] = next_offset
        return {"error": body}
    return {"error": {"code": "invalid_input", "message": str(exc), "retryable": False, "charged": False}}


def _client(api_key: str | None) -> OpenDataClient:
    return OpenDataClient(api_key or None)


def _resolve_key(header_value: str | None) -> str:
    key = (header_value or "").strip()
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    # A duplicated private Space can store its owner's key as a secret.
    return key or os.environ.get("OPENDATA_API_KEY", "").strip()


def _missing_key() -> dict[str, Any]:
    return {
        "error": {
            "code": "authentication_required",
            "message": (
                "Collecting rows needs your own OpenData Best API key. Create one at "
                f"{SIGNUP_URL} and send it as the x-opendata-api-key header (MCP) or paste it "
                "into the Collect rows tab. Catalog tools work without a key."
            ),
            "retryable": False,
            "charged": False,
        }
    }


def search_sources(query: str = "", category: str = "", limit: int = 10) -> dict:
    """Search the OpenData Best catalog of public web data sources. No API key needed.

    Args:
        query: Words describing the data you want, for example "amazon prices", "jobs in germany" or "real estate". Leave empty to list sources.
        category: Optional category filter, for example "eCommerce", "Jobs" or "Real Estate".
        limit: Maximum number of sources to return, 1 to 50.

    Returns:
        A dict with "matches" (site id, title, category, endpoints, unit price, short description) and "count".
    """
    try:
        return _client(None).search_sources(query or "", category or None, max(1, min(int(limit or 10), 50)))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def describe_source(site: str) -> dict:
    """Show one source's endpoints, the JSON input schema of each endpoint, row price and row limits. No API key needed.

    Args:
        site: Site id from search_sources, for example "amazon-com", "indeed-com" or "zillow-com".

    Returns:
        A dict with the site's title, unit price, default and maximum rows, and an "endpoints" map with each endpoint's inputSchema.
    """
    site = (site or "").strip()
    if not site:
        return _error(ValueError("site is required, for example amazon-com. Use search_sources to find site ids."))
    try:
        return _client(None).describe_source(site)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def run_extraction(
    site: str,
    endpoint: str,
    arguments_json: str = "{}",
    max_results: int = 10,
    x_opendata_api_key: gr.Header = None,
) -> dict:
    """Collect structured rows from one source endpoint with your own OpenData Best API key (billed per delivered row).

    Args:
        site: Site id from search_sources, for example "amazon-com".
        endpoint: Endpoint name from describe_source, for example "search".
        arguments_json: Endpoint arguments as a JSON object that follows the endpoint's inputSchema, for example {"keywords": ["usb hub"], "market": "US"}.
        max_results: Maximum rows to deliver and bill for each input, 1 to 100.

    Returns:
        A dict with jobId, status, done, rowCount, rows and nextOffset. When done is false, call get_job_results with the jobId and nextOffset.
    """
    key = _resolve_key(x_opendata_api_key)
    if not key:
        return _missing_key()
    try:
        args = parse_arguments(arguments_json)
        site, endpoint = (site or "").strip(), (endpoint or "").strip()
        if not site or not endpoint:
            raise ValueError("site and endpoint are required. Use describe_source to see a site's endpoints.")
        rows = max(1, min(int(max_results or 10), MAX_ROWS))
        return _client(key).run_extraction(site, endpoint, args, rows)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def get_job_results(job_id: str, offset: int = 0, x_opendata_api_key: gr.Header = None) -> dict:
    """Read more rows of a collection job started by run_extraction, using your own OpenData Best API key.

    Args:
        job_id: The jobId returned by run_extraction.
        offset: Row offset to read from; pass the nextOffset of the previous response.

    Returns:
        A dict with status, done, rowCount, rows and nextOffset.
    """
    key = _resolve_key(x_opendata_api_key)
    if not key:
        return _missing_key()
    if not (job_id or "").strip():
        return _error(ValueError("job_id is required."))
    try:
        return _client(key).get_job_results(job_id.strip(), int(offset or 0))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def _catalog_table(query: str, category: str, limit: float):
    data = search_sources(query, category, int(limit or 20))
    if "error" in data:
        return [], data["error"]["message"]
    rows = []
    for m in data.get("matches") or []:
        price = m.get("unitPriceUsd")
        if price is None and m.get("unitPriceMicrousd") is not None:
            price = m["unitPriceMicrousd"] / 1_000_000
        rows.append([
            m.get("site"), m.get("title"), m.get("category"),
            ", ".join(m.get("endpoints") or []), price, m.get("maxRows"), m.get("shortDescription"),
        ])
    return rows, f"{data.get('count', len(rows))} source(s) found."


def _example_arguments(site: str, endpoint: str):
    data = describe_source(site)
    if "error" in data:
        return data, "{}"
    schema = ((data.get("endpoints") or {}).get(endpoint) or {}).get("inputSchema") or {}
    example = {}
    for name in (schema.get("required") or [])[:5]:
        prop = (schema.get("properties") or {}).get(name) or {}
        example[name] = [""] if prop.get("type") == "array" else ""
    return data, json.dumps(example)


def _ui_run(site: str, endpoint: str, arguments_json: str, max_results: float, api_key: str):
    result = run_extraction(site, endpoint, arguments_json, int(max_results or 10), api_key)
    rows = result.get("rows") if isinstance(result, dict) else None
    table = rows if isinstance(rows, list) else []
    meta = {k: v for k, v in result.items() if k != "rows"} if isinstance(result, dict) else result
    return table, meta


INTRO = """
# OpenData Best: Structured Public Web Data API

Browse 100+ public web sources (e-commerce, jobs, real estate, travel, local businesses, B2B suppliers) and collect
rows as structured JSON. This Space is also an **MCP server**: add it to Claude Desktop, Cursor-compatible clients,
VS Code or any MCP client from the "Use via API or MCP" link at the bottom of the page.

* **No key needed** for `search_sources` and `describe_source`.
* **Your own key** for `run_extraction` and `get_job_results`: create one on the [API keys page](https://shop.opendata.best/pages/account/ai),
  then send it as the `x-opendata-api-key` header. Rows are billed per delivered row to your account; the Space never stores keys.
* Prefer a direct connection? Use the native endpoint `https://ai.opendata.best/mcp` (OAuth or API key).
"""

with gr.Blocks(title="OpenData Best MCP") as demo:
    gr.Markdown(INTRO)
    with gr.Tab("Browse catalog"):
        with gr.Row():
            q = gr.Textbox(label="What data do you need?", placeholder="amazon prices, jobs in germany, real estate")
            cat = gr.Textbox(label="Category (optional)", placeholder="eCommerce")
            lim = gr.Slider(1, 50, value=20, step=1, label="Max sources")
        go = gr.Button("Search sources", variant="primary")
        status = gr.Markdown()
        table = gr.Dataframe(headers=["site", "title", "category", "endpoints", "USD per row", "max rows", "description"], wrap=True)
        go.click(_catalog_table, [q, cat, lim], [table, status], api_visibility="private")
    with gr.Tab("Source details"):
        with gr.Row():
            ds_site = gr.Textbox(label="Site id", value="amazon-com")
            ds_ep = gr.Textbox(label="Endpoint (for an argument template)", value="search")
        ds_btn = gr.Button("Describe source", variant="primary")
        ds_tpl = gr.Code(label="Argument template (required fields)", language="json")
        ds_out = gr.JSON(label="Source description")
        ds_btn.click(_example_arguments, [ds_site, ds_ep], [ds_out, ds_tpl], api_visibility="private")
    with gr.Tab("Collect rows"):
        gr.Markdown("Uses **your** OpenData Best API key for this request only. Rows are billed to your account.")
        with gr.Row():
            r_site = gr.Textbox(label="Site id", value="amazon-com")
            r_ep = gr.Textbox(label="Endpoint", value="search")
            r_max = gr.Slider(1, MAX_ROWS, value=5, step=1, label="Max rows")
        r_args = gr.Code(label="Arguments (JSON)", language="json", value='{"keywords": ["usb hub"], "market": "US"}')
        r_key = gr.Textbox(label="OpenData Best API key", type="password", placeholder="odk_...")
        r_btn = gr.Button("Collect rows", variant="primary")
        r_meta = gr.JSON(label="Job status")
        r_rows = gr.JSON(label="Rows")
        r_btn.click(_ui_run, [r_site, r_ep, r_args, r_max, r_key], [r_rows, r_meta], api_visibility="private")

    gr.api(search_sources, api_name="search_sources")
    gr.api(describe_source, api_name="describe_source")
    gr.api(run_extraction, api_name="run_extraction")
    gr.api(get_job_results, api_name="get_job_results")


if __name__ == "__main__":
    demo.launch(mcp_server=True)
