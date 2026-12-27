"""Offline integration tests for the visual, automation and reporting tools."""

import asyncio
import io
import json
import os
import tempfile
from unittest.mock import AsyncMock

import httpx
import pytest
from openpyxl import load_workbook

os.environ.setdefault("C4AI_WEBUI_DATA", tempfile.mkdtemp(prefix="c4ai_studio_"))

from app.core import automation, jobs, pagination, storage, webhooks
from app.main import app
from app.models.schemas import Pagination, Workflow


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/") as c:
        await storage.get_db()
        yield c
        await storage.close_db()


async def test_reports_and_screenshots(client):
    html = """<title>Catalog</title><meta name="description" content="Products">
        <h1>Catalog</h1><h3>Chair</h3><img src="chair"><a href="/gone">Gone</a>"""
    first, second = [await storage.create_job("batch", {}) for _ in range(2)]
    page = {
        "index": 0,
        "url": "https://store.test/",
        "screenshot": True,
        "html": html,
        "success": True,
        "markdown": " ".join(map(str, range(50))),
        "extracted_content": [{"price": 10}],
    }
    await storage.add_result(first, 0, page)
    await storage.add_result(first, 1, dict(page, index=1, url="https://store.test/b"))
    await storage.add_result(
        first, 2, {"index": 2, "success": False, "status_code": 404, "url": "https://store.test/gone"}
    )
    await storage.add_result(second, 0, dict(page, markdown=page["markdown"] + " new", extracted_content=[]))
    result = (await client.post("insights", json={"jobs": [first, second]})).json()
    assert len(result["rows"]) == 2
    assert result["empty"] == [3]
    assert result["pages"][0]["score"] == 50
    assert "Broken link · https://store.test/gone" in result["pages"][0]["issues"]
    assert [m["exact"] for m in result["groups"][0]["matches"]] == [True, False]
    unique = await client.get(f"jobs/{first}/export.jsonl?unique=true")
    assert len(unique.text.splitlines()) == 2
    assert len((await client.get(f"jobs/{first}/export.jsonl")).text.splitlines()) == 3
    captures = (await client.get(f"jobs/{second}/results/0/screenshots")).json()
    assert captures[0]["job_id"] == first


async def test_excel_literal_text(client):
    response = await client.post("insights/excel", json={"columns": ["=name"], "rows": [["=1+2"], ["café"]]})
    sheet = load_workbook(io.BytesIO(response.content)).active
    assert sheet["A1"].data_type == sheet["A2"].data_type == "s"
    assert sheet["A2"].value == "=1+2"
    assert sheet["A3"].value == "café"


async def test_visual_preview_and_extraction(client):
    html = """<meta http-equiv="refresh"><script>alert(1)</script>
        <article onclick="bad()"><a href="/item">Tea</a></article>"""
    payload = {"html": html, "extraction": {"type": "none"}}
    markup = (await client.post("extraction/preview", json=payload)).json()["html"]
    assert markup.strip() == "<article><a>Tea</a></article>"
    payload["extraction"] = {
        "type": "css",
        "schema": {
            "name": "Items",
            "baseSelector": "article",
            "fields": [{"name": "link", "selector": "a", "type": "attribute", "attribute": "href"}],
        },
    }
    result = (await client.post("extraction/test", json=payload)).json()
    assert result["data"] == [{"link": "/item"}]


def test_pagination_links():
    opts = Pagination(mode="links")
    url = "https://catalog.test/a"
    html = '<a rel="next" href="https://other.test/b">Next</a><a href="/b#x">2</a>'
    assert pagination.next_url(html, url, url, opts, 1, {url}) == "https://catalog.test/b"
    assert not pagination.next_url(html, url, url, opts, 1, {url, "https://catalog.test/b"})
    assert pagination.next_url('<a href="/c">Next »</a>', url, url, opts, 1, {url}).endswith("/c")


async def test_alerts_use_monitor_baseline(client, monkeypatch):
    sid = (
        await client.post(
            "schedules",
            json={
                "name": "Watch",
                "job_type": "scrape",
                "payload": {"url": "https://price.test", "alert": {"kind": "price", "value": "cost"}},
                "interval_minutes": 10,
            },
        )
    ).json()["id"]
    dispatch = AsyncMock()
    monkeypatch.setattr(webhooks, "dispatch_event", dispatch)
    for schedule, cost in [(sid, "$1,000.20"), (None, "$5"), (sid, "$999")]:
        key = await storage.create_job("scrape", {}, schedule_id=schedule)
        page = {
            "index": 0,
            "url": "https://price.test",
            "success": True,
            "extracted_content": [{"cost": cost}],
        }
        await storage.add_result(key, 0, page)
        await storage.update_job(key, status="completed")
        await webhooks.on_job_finished(key, "completed")
    alerts = [call for call in dispatch.await_args_list if call.args[0] == "rule.matched"]
    assert len(alerts) == 1 and alerts[0].kwargs["job_id"] == key
    for kind in ["stock", "keyword"]:
        rule = {"kind": kind, "value": "in stock"}
        assert automation.matches_rule({}, {"markdown": "In stock"}, rule)
        assert not automation.matches_rule({"markdown": "In stock"}, {"markdown": "In stock"}, rule)
    assert automation.matches_rule(page, {"extracted_content": []}, {"kind": "field", "value": "cost"})


async def test_workflow_discovery_and_export(client, monkeypatch):
    mock = AsyncMock(
        return_value={
            "results": {
                "a": [
                    {"url": "https://a.test/product"},
                    {"url": "https://b.test/product"},
                    {"url": "https://a.test/other"},
                ]
            }
        }
    )
    monkeypatch.setattr("app.api.seed.seed", mock)
    opts = Workflow(domain="a.test", limit=1, contains="tea")
    assert await automation.discover(opts) == ["https://a.test/product"]
    key = await storage.create_job("batch", {})
    await storage.add_result(
        key,
        0,
        {
            "index": 0,
            "url": "https://a.test/product",
            "success": True,
            "extracted_content": [{"item": "Tea"}, {"item": "Coffee"}],
        },
    )
    await automation.export_records(key, opts)
    assert (await storage.get_job(key))["extra"]["exported_records"] == 1
    assert json.loads((await client.get(f"jobs/{key}/artifacts/0/workflow.jsonl")).text)["record"] == {
        "item": "Tea"
    }


async def test_pause_recover_and_resume_batch(client, monkeypatch):
    saved = asyncio.Event()

    async def initial(key, publish):
        await storage.add_result(key, 0, {"index": 0, "url": "https://example.test/a", "success": True})
        saved.set()
        await asyncio.Event().wait()

    urls = ["https://example.test/a", "https://example.test/b"]
    key = await jobs.start_job("batch", {"urls": urls}, initial, total_urls=2)
    await saved.wait()
    assert (await client.post(f"jobs/{key}/pause")).status_code == 200
    assert (await storage.get_job(key))["status"] == "paused"
    await storage.update_job(key, status="running")
    await jobs.recover_interrupted()
    seen = []

    async def stream(crawler, remaining, config, dispatcher):
        from crawl4ai import CrawlResult

        seen.extend(remaining)
        yield CrawlResult(url=remaining[0], success=True, html="<p>B</p>")

    monkeypatch.setattr("app.core.crawl_streams.stream_results", stream)
    monkeypatch.setattr("app.core.runners.get_crawler", AsyncMock())
    assert (await client.post(f"jobs/{key}/resume")).status_code == 200
    events = [e async for e in jobs.sse_stream(key)]
    assert "completed" in events[-1]
    assert seen == urls[1:]
    assert [p["index"] for p in await storage.get_results(key)] == [0, 1]
    assert (await client.post(f"jobs/{key}/resume")).status_code == 409


@pytest.mark.parametrize("strategy", ["bfs", "dfs", "best_first"])
async def test_resume_deep_uses_saved_links(client, monkeypatch, strategy):
    from crawl4ai import CrawlResult

    url, target = "https://test.example/", "https://test.example/details"
    key = await storage.create_job("deep", {"url": url, "strategy": strategy, "max_pages": 2})
    await storage.add_result(
        key,
        0,
        {
            "index": 0,
            "url": url,
            "success": True,
            "links": {"internal": [{"href": target, "text": "Details"}], "external": []},
        },
    )
    await storage.update_job(key, status="paused")
    requested = []

    async def stream(crawler, remaining, config, dispatcher):
        requested.extend(remaining)
        for link in remaining:
            yield CrawlResult(url=link, success=True, html="<h1>Details</h1>")

    monkeypatch.setattr("app.core.crawl_streams.stream_results", stream)
    monkeypatch.setattr("app.core.runners.get_crawler", AsyncMock())
    assert (await client.post(f"jobs/{key}/resume")).status_code == 200
    events = [e async for e in jobs.sse_stream(key)]
    assert "completed" in events[-1]
    assert requested == [target]
    assert [p["url"] for p in await storage.get_results(key)] == [url, target]


async def test_scheduled_pipeline_and_filtered_artifact(client, monkeypatch):
    from crawl4ai import CrawlResult

    link = "https://store.example/item"
    schema = {"name": "Items", "baseSelector": "article", "fields": [{"name": "name", "type": "text"}]}
    schema_id = await storage.create_schema("Products", None, "css", schema)
    response = await client.post(
        "schedules",
        json={
            "name": "Products",
            "job_type": "batch",
            "interval_minutes": 60,
            "payload": {
                "urls": [],
                "workflow": {"domain": "store.example", "contains": "tea"},
                "config": {"extraction": {"type": "css", "schema_id": schema_id}},
            },
        },
    )
    sid = response.json()["id"]
    monkeypatch.setattr(
        "app.api.seed.seed", AsyncMock(return_value={"results": {"store.example": [{"url": link}]}})
    )
    monkeypatch.setattr("app.core.runners.get_crawler", AsyncMock())

    async def stream(crawler, remaining, config, dispatcher):
        assert remaining == [link]
        html = "<article>Tea</article><article>Coffee</article>"
        values = config.extraction_strategy.extract(link, html)
        yield CrawlResult(url=link, success=True, html=html, extracted_content=json.dumps(values))

    monkeypatch.setattr("app.core.crawl_streams.stream_results", stream)
    key = (await client.post(f"schedules/{sid}/run")).json()["job_id"]
    events = [e async for e in jobs.sse_stream(key)]
    assert "completed" in events[-1]
    result = await storage.get_job(key)
    assert result["payload"]["urls"] == [link]
    assert result["extra"]["exported_records"] == 1
    assert (await storage.get_schedule(sid))["payload"]["urls"] == []
    assert json.loads((await client.get(f"jobs/{key}/artifacts/0/workflow.jsonl")).text)["record"] == {
        "name": "Tea"
    }
