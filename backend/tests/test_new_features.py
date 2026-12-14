"""Tests covering all 10 new Crawl4AI Studio features."""
from __future__ import annotations

import json
import os
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

os.environ.setdefault("C4AI_WEBUI_DATA", tempfile.mkdtemp(prefix="c4ai_webui_feat_test_"))

import httpx  # noqa: E402

from app.api.ask import rank_chunks  # noqa: E402
from app.api.auth_profiles import parse_imported_auth  # noqa: E402
from app.api.crawl import _resolve_auth_profile  # noqa: E402
from app.core import scheduler, settings, storage, webhooks  # noqa: E402
from app.main import app  # noqa: E402
from app.models.schemas import CrawlConfigPayload  # noqa: E402


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        await storage.get_db()
        # Reset API key enforcement between tests
        settings.save_settings({"require_api_key": False})
        yield c
        settings.save_settings({"require_api_key": False})
        await storage.close_db()


# ---------------------------------------------------------------------------
# 1. Schedules & Cron
# ---------------------------------------------------------------------------

def test_cron_parser_and_next_run():
    mins, hrs, doms, months, dows = scheduler.parse_cron("*/15 9-17 * * 1-5")
    assert mins == {0, 15, 30, 45}
    assert hrs == set(range(9, 18))
    assert len(doms) == 31
    assert len(months) == 12
    assert dows == {0, 1, 2, 3, 4}

    base = 1_700_000_000.0
    nxt = scheduler.compute_next_run(None, "0 * * * *", after=base)
    assert nxt > base
    assert int(nxt) % 3600 == 0

    nxt_interval = scheduler.compute_next_run(30, None, after=base)
    assert nxt_interval == pytest.approx(base + 1800)


@pytest.mark.asyncio
async def test_schedules_crud_and_toggle(client):
    r = await client.post(
        "/api/schedules",
        json={
            "name": "Hourly docs monitor",
            "job_type": "scrape",
            "payload": {"url": "https://example.com"},
            "interval_minutes": 60,
            "tags": ["monitor", "docs"],
        },
    )
    assert r.status_code == 200
    sched = r.json()
    sid = sched["id"]
    assert sched["enabled"] is True
    assert sched["next_run_at"] is not None
    assert sched["tags"] == ["monitor", "docs"]

    r = await client.post(f"/api/schedules/{sid}/toggle")
    assert r.status_code == 200
    assert r.json()["enabled"] is False
    assert r.json()["next_run_at"] is None

    r = await client.get(f"/api/schedules/{sid}/runs")
    assert r.status_code == 200
    assert isinstance(r.json(), list)

    r = await client.delete(f"/api/schedules/{sid}")
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# 2. Webhooks & Signing
# ---------------------------------------------------------------------------

def test_webhook_formatters_and_hmac():
    data = {"job_id": "abc123", "job_type": "scrape", "status": "completed", "url": "https://example.com", "completed_urls": 1}
    slack = webhooks.format_webhook_payload("slack", "job.completed", data)
    assert "text" in slack and "abc123" in slack["text"]

    discord = webhooks.format_webhook_payload("discord", "content.changed", {**data, "changed_urls": ["https://example.com"]})
    assert "embeds" in discord and discord["embeds"][0]["title"] == "content.changed"

    sig = webhooks.sign_payload("mysecret", b'{"ok":true}')
    assert sig.startswith("sha256=") and len(sig) == 71


@pytest.mark.asyncio
async def test_webhooks_crud(client):
    r = await client.post(
        "/api/webhooks",
        json={
            "name": "Local hook",
            "url": "https://example.com/hook",
            "format": "json",
            "events": ["job.completed", "content.changed"],
            "secret": "supersecret1234",
        },
    )
    assert r.status_code == 200
    hook = r.json()
    assert hook["has_secret"] is True
    assert hook["secret"].startswith("********")

    r = await client.get(f"/api/webhooks/{hook['id']}/deliveries")
    assert r.status_code == 200
    assert r.json() == []

    r = await client.delete(f"/api/webhooks/{hook['id']}")
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# 3. Collections, Tags & Filtered Search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_collections_tags_search_and_export(client):
    col_resp = await client.post("/api/collections", json={"name": f"Docs-{int(time.time() * 1000)}"})
    assert col_resp.status_code == 200
    cid = col_resp.json()["id"]

    job_id = await storage.create_job("scrape", {"url": "https://docs.example.com/intro"}, total_urls=1)
    await storage.add_result(
        job_id,
        0,
        {
            "index": 0,
            "url": "https://docs.example.com/intro",
            "success": True,
            "status_code": 200,
            "markdown": "# Intro\nCrawl4AI Studio unique_keyword_xyz documentation.",
            "metadata": {"title": "Intro Docs"},
        },
    )
    await storage.update_job(job_id, status="completed", started_at=time.time() - 2, finished_at=time.time())

    meta = await client.patch(f"/api/jobs/{job_id}/meta", json={"collection_id": cid, "tags": ["release", "docs"]})
    assert meta.status_code == 200
    assert meta.json()["collection_id"] == cid
    assert meta.json()["tags"] == ["docs", "release"]

    jobs_in_col = await client.get(f"/api/jobs?collection_id={cid}&tag=release")
    assert jobs_in_col.status_code == 200
    assert any(j["id"] == job_id for j in jobs_in_col.json())

    search = await client.get(f"/api/search?q=unique_keyword_xyz&collection_id={cid}&tag=docs")
    assert search.status_code == 200
    assert len(search.json()) == 1

    exp_md = await client.get(f"/api/collections/{cid}/export.md")
    assert exp_md.status_code == 200
    assert "unique_keyword_xyz" in exp_md.text

    exp_jsonl = await client.get(f"/api/collections/{cid}/export.jsonl")
    assert exp_jsonl.status_code == 200
    row = json.loads(exp_jsonl.text.strip().splitlines()[0])
    assert row["url"] == "https://docs.example.com/intro"


# ---------------------------------------------------------------------------
# 4. Live Extraction Playground (CSS & Regex offline test)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_instant_extraction_css_and_regex(client):
    sample_html = """
    <html><body>
      <div class="card"><h2>Widget A</h2><span class="price">$10</span></div>
      <div class="card"><h2>Widget B</h2><span class="price">$25</span></div>
      <p>Contact sales@example.com for bulk orders.</p>
    </body></html>
    """
    r = await client.post(
        "/api/extraction/test",
        json={
            "html": sample_html,
            "extraction": {
                "type": "css",
                "schema": {
                    "name": "Products",
                    "baseSelector": ".card",
                    "fields": [
                        {"name": "title", "selector": "h2", "type": "text"},
                        {"name": "price", "selector": ".price", "type": "text"},
                    ],
                },
            },
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["match_count"] == 2
    assert body["data"][0]["title"] == "Widget A"
    assert body["data"][1]["price"] == "$25"

    r2 = await client.post(
        "/api/extraction/test",
        json={
            "html": sample_html,
            "extraction": {"type": "regex", "regex_builtin": ["email"]},
        },
    )
    assert r2.status_code == 200
    assert any(item.get("value") == "sales@example.com" for item in r2.json()["data"])


# ---------------------------------------------------------------------------
# 5. Deep Crawl Link Graph
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_job_link_graph(client):
    job_id = await storage.create_job("deep", {"url": "https://site.test"}, total_urls=3)
    await storage.add_result(
        job_id,
        0,
        {
            "index": 0,
            "url": "https://site.test/",
            "success": True,
            "status_code": 200,
            "depth": 0,
            "markdown": "Home",
            "links": {"internal": [{"href": "https://site.test/about"}], "external": []},
        },
    )
    await storage.add_result(
        job_id,
        1,
        {
            "index": 1,
            "url": "https://site.test/about",
            "success": True,
            "status_code": 200,
            "depth": 1,
            "markdown": "About page",
            "links": {"internal": [], "external": []},
        },
    )
    r = await client.get(f"/api/jobs/{job_id}/graph")
    assert r.status_code == 200
    g = r.json()
    assert len(g["nodes"]) == 2
    assert any(e["source"] == "n0" and e["target"] == "n1" and e["kind"] == "internal" for e in g["edges"])
    assert g["depth_counts"] == {"0": 1, "1": 1}


# ---------------------------------------------------------------------------
# 6. Streaming Ask & Multi-Job Chunk Ranking
# ---------------------------------------------------------------------------

def test_rank_chunks_prioritizes_relevant_page():
    docs = [
        {"job_id": "j1", "index": 0, "url": "https://a.test/cats", "markdown": "Cats love sleeping on sunny windowsills."},
        {"job_id": "j2", "index": 0, "url": "https://a.test/pricing", "markdown": "Enterprise pricing starts at $499 per month with SLA."},
    ]
    ctx, sources = rank_chunks(docs, "What is the enterprise pricing?", top_k=2)
    assert sources[0]["url"] == "https://a.test/pricing"
    assert "[1]" in ctx


@pytest.mark.asyncio
async def test_ask_stream_sse(client):
    job_id = await storage.create_job("scrape", {"url": "https://rag.test"}, total_urls=1)
    await storage.add_result(
        job_id,
        0,
        {
            "index": 0,
            "url": "https://rag.test",
            "success": True,
            "markdown": "Crawl4AI supports CSS, XPath, Regex, and LLM extraction.",
            "metadata": {"title": "RAG Test"},
        },
    )

    async def fake_stream(**_kwargs):
        async def gen():
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="It supports "))])
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="CSS [1]."))])
        return gen()

    fake_llm = SimpleNamespace(provider="openai/gpt-4o-mini", api_token="sk-test", base_url=None)
    with patch("app.api.ask.get_llm_config", return_value=fake_llm), patch(
        "litellm.acompletion", new=AsyncMock(side_effect=fake_stream)
    ):
        r = await client.post("/api/ask/stream", json={"job_ids": [job_id], "question": "What does it support?"})
        assert r.status_code == 200
        events = [
            json.loads(line[6:])
            for line in r.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[0]["type"] == "sources"
        assert events[0]["sources"][0]["job_id"] == job_id
        deltas = "".join(e["content"] for e in events if e["type"] == "delta")
        assert deltas == "It supports CSS [1]."
        assert events[-1]["type"] == "done"


# ---------------------------------------------------------------------------
# 7. Auth & Session Profiles
# ---------------------------------------------------------------------------

def test_parse_imported_auth_formats():
    netscape = "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t1900000000\tsid\tabc123\n"
    res = parse_imported_auth(netscape, "auto")
    assert len(res["cookies"]) == 1
    assert res["cookies"][0]["name"] == "sid"

    storage_json = json.dumps({"cookies": [{"name": "tok", "value": "xyz", "domain": "example.com"}], "origins": []})
    res2 = parse_imported_auth(storage_json, "auto")
    assert res2["storage_state"] is not None
    assert len(res2["cookies"]) == 1

    hdrs = "Authorization: Bearer secret\nCookie: a=1; b=2"
    res3 = parse_imported_auth(hdrs, "auto", default_domain="example.com")
    assert res3["headers"]["Authorization"] == "Bearer secret"
    assert len(res3["cookies"]) == 2


@pytest.mark.asyncio
async def test_auth_profile_crud_and_merge(client):
    r = await client.post(
        "/api/auth-profiles",
        json={
            "name": "Portal Auth",
            "domain": "portal.test",
            "headers": {"X-Auth": "from-profile"},
            "cookies": [{"name": "session", "value": "s1", "domain": "portal.test", "path": "/"}],
        },
    )
    assert r.status_code == 200
    pid = r.json()["id"]

    cfg = CrawlConfigPayload(browser={"auth_profile_id": pid, "headers": {"X-Custom": "override"}})
    await _resolve_auth_profile(cfg)
    assert cfg.browser.headers == {"X-Auth": "from-profile", "X-Custom": "override"}
    assert len(cfg.browser.cookies or []) == 1

    await client.delete(f"/api/auth-profiles/{pid}")


# ---------------------------------------------------------------------------
# 8. Analytics & Storage Cleanup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_analytics_and_cleanup(client):
    r = await client.get("/api/analytics?days=7")
    assert r.status_code == 200
    body = r.json()
    assert len(body["daily"]) == 7
    assert "total_bytes" in body["storage"]

    dry = await client.post(
        "/api/storage/cleanup",
        json={"older_than_days": 0, "statuses": ["failed"], "artifacts_only": True, "dry_run": True},
    )
    assert dry.status_code == 200
    assert dry.json()["dry_run"] is True


# ---------------------------------------------------------------------------
# 9. API Keys & Built-in MCP Server
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_mcp_server_and_api_key_auth(client):
    # MCP discovery + initialize + tools/list
    info = await client.get("/mcp")
    assert info.status_code == 200
    assert "scrape_url" in info.json()["tools"]

    init = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"]["name"] == "crawl4ai-studio"

    tools = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert len(tools.json()["result"]["tools"]) == 7

    call = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_jobs", "arguments": {"limit": 5}}},
    )
    assert call.status_code == 200
    assert call.json()["result"]["isError"] is False

    # Create API key and enforce auth
    key_resp = await client.post("/api/keys", json={"name": "CI Agent"})
    assert key_resp.status_code == 200
    raw_key = key_resp.json()["key"]
    key_id = key_resp.json()["id"]
    assert raw_key.startswith("c4ai_")

    settings.save_settings({"require_api_key": True})
    try:
        unauth = await client.get("/api/jobs")
        assert unauth.status_code == 401
        unauth_mcp = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "ping"})
        assert unauth_mcp.status_code == 401

        # Health stays public
        health = await client.get("/api/health")
        assert health.status_code == 200

        # Authorized via Bearer and X-API-Key
        ok_bearer = await client.get("/api/jobs", headers={"Authorization": f"Bearer {raw_key}"})
        assert ok_bearer.status_code == 200
        ok_xkey = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 5, "method": "ping"},
            headers={"X-API-Key": raw_key},
        )
        assert ok_xkey.status_code == 200
    finally:
        settings.save_settings({"require_api_key": False})
        await client.delete(f"/api/keys/{key_id}")
