import json
import os

import pytest

import app
from opendata_client import OpenDataError


class FakeClient:
    calls = []

    def __init__(self, key):
        self.key = key

    def search_sources(self, q, c, lim):
        FakeClient.calls.append(("search", self.key, q, c, lim))
        return {"matches": [{"site": "amazon-com", "title": "Amazon", "category": "eCommerce", "endpoints": ["search"], "unitPriceMicrousd": 5000, "maxRows": 10}], "count": 1}

    def describe_source(self, site):
        return {"site": site, "endpoints": {"search": {"inputSchema": {"required": ["keywords", "market"], "properties": {"keywords": {"type": "array"}, "market": {"type": "string"}}}}}}

    def run_extraction(self, site, ep, args, rows):
        FakeClient.calls.append(("run", self.key, site, ep, args, rows))
        return {"jobId": "j1", "status": "succeeded", "done": True, "rowCount": 1, "rows": [{"a": 1}], "nextOffset": None}

    def get_job_results(self, job, off):
        raise OpenDataError("ahead", "offset_ahead", retryable=True, details={"error": {"code": "offset_ahead", "nextOffset": 3}})


@pytest.fixture
def fake(monkeypatch):
    FakeClient.calls = []
    monkeypatch.setattr(app, "OpenDataClient", FakeClient)
    monkeypatch.delenv("OPENDATA_API_KEY", raising=False)
    return FakeClient


def test_search_is_keyless_and_clamps_limit(fake):
    assert app.search_sources("amazon", "", 500)["count"] == 1
    assert fake.calls[-1] == ("search", None, "amazon", None, 50)


def test_run_requires_key(fake):
    out = app.run_extraction("amazon-com", "search", "{}", 5, None)
    assert out["error"]["code"] == "authentication_required"
    assert not fake.calls


def test_run_uses_header_key_and_clamps_rows(fake):
    out = app.run_extraction("amazon-com", "search", '{"keywords":["usb hub"]}', 999, "Bearer odk_x")
    assert out["rowCount"] == 1
    assert fake.calls[-1] == ("run", "odk_x", "amazon-com", "search", {"keywords": ["usb hub"]}, 100)


def test_run_env_key_fallback(fake, monkeypatch):
    monkeypatch.setenv("OPENDATA_API_KEY", "odk_env")
    app.run_extraction("amazon-com", "search", "{}", 1, None)
    assert fake.calls[-1][1] == "odk_env"


def test_bad_json_is_reported(fake):
    out = app.run_extraction("amazon-com", "search", "[1]", 1, "odk_x")
    assert out["error"]["code"] == "invalid_input"


def test_offset_ahead_keeps_next_offset(fake):
    out = app.get_job_results("j1", 9, "odk_x")
    assert out["error"]["code"] == "offset_ahead" and out["error"]["nextOffset"] == 3


def test_ui_helpers(fake):
    rows, msg = app._catalog_table("amazon", "", 5)
    assert rows[0][0] == "amazon-com" and rows[0][4] == 0.005 and "1 source" in msg
    _, tpl = app._example_arguments("amazon-com", "search")
    assert json.loads(tpl) == {"keywords": [""], "market": ""}


@pytest.mark.skipif(not os.environ.get("OPENDATA_LIVE"), reason="live network test")
def test_live_public_catalog():
    out = app.search_sources("amazon", "", 3)
    assert any(m["site"] == "amazon-com" for m in out["matches"])
    d = app.describe_source("indeed-com")
    assert "search" in d["endpoints"]
    bad = app.run_extraction("amazon-com", "search", "{}", 1, "odk_invalid_test_key")
    assert bad["error"]["code"] == "authentication_required"
