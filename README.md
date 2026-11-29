---
title: OpenData Best MCP
emoji: 🗂️
colorFrom: indigo
colorTo: green
sdk: gradio
sdk_version: 6.32.0
app_file: app.py
pinned: false
license: mit
short_description: MCP server for structured public web data
tags:
  - mcp-server
  - web-data
  - b2b
  - datasets
---

# OpenData Best MCP Server

Structured Public Web Data API as an MCP server. Find a source among 100+ public websites (e-commerce, jobs,
real estate, travel, local businesses, B2B suppliers), read its input schema, and collect rows as JSON.

## Tools

| Tool | Key needed | What it does |
|---|---|---|
| `search_sources` | No | Search the catalog by words and category |
| `describe_source` | No | Endpoints, JSON input schema, row price and row limits of one source |
| `run_extraction` | Your key | Collect rows from one endpoint, billed per delivered row |
| `get_job_results` | Your key | Read more rows of a running or finished job |

## Run it

```bash
pip install -r requirements.txt
python app.py            # UI at http://127.0.0.1:7860, MCP at /gradio_api/mcp/
OPENDATA_LIVE=1 pytest   # unit tests plus a live keyless catalog check
```

It also runs unchanged as a Hugging Face Gradio Space (the YAML header above is the Space config).

## Connect an MCP client

```json
{
  "mcpServers": {
    "opendata-best": {
      "url": "http://127.0.0.1:7860/gradio_api/mcp/",
      "headers": { "x-opendata-api-key": "odk_your_key" }
    }
  }
}
```

Replace the URL with your host's address when you deploy it. Leave out `headers` to use only the free catalog tools. Create a key on the [OpenData Best API keys page](https://shop.opendata.best/pages/account/ai).
The Space forwards your key to `https://ai.opendata.best/mcp` for that request only and never stores it.

For the shortest path, connect your client straight to `https://ai.opendata.best/mcp` (OAuth 2.1 or API key);
the keyless catalog is at `https://ai.opendata.best/public/mcp`.

## Example

```
search_sources(query="amazon")
describe_source(site="amazon-com")
run_extraction(site="amazon-com", endpoint="search",
               arguments_json='{"keywords": ["usb hub"], "market": "US"}', max_results=5)
```

If the job is still running (`done: false`), call `get_job_results(job_id, offset=nextOffset)`.

## Duplicate privately

Duplicate this Space as private and add an `OPENDATA_API_KEY` secret to use your key without sending a header.
Keep such a copy private, since anyone who can reach it spends from that key.

Free CSV samples: [kane120/opendata-best-public-samples](https://huggingface.co/datasets/kane120/opendata-best-public-samples)
· Data collection and compliance: [opendata-best-docs](https://kaneliu120.github.io/opendata-best-docs/compliance/)
