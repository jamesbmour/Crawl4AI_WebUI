"""Guards for speedups that would otherwise regress without any visible failure."""
import asyncio

import httpx
import pytest

from tests.test_api import client  # noqa: F401  (fixture; also isolates the data dir)


def test_browser_launch_skips_flags_that_slow_down_every_tab():
    from crawl4ai import AsyncWebCrawler, BrowserConfig

    from app.core.crawler_pool import _SLOW_TAB_FLAGS, _drop_slow_tab_flags

    def launch_args(**options):
        crawler = AsyncWebCrawler(config=BrowserConfig(**options))
        _drop_slow_tab_flags(crawler)
        return set(crawler.crawler_strategy.browser_manager._build_browser_args()["args"])

    args = launch_args()
    assert not args & _SLOW_TAB_FLAGS
    assert "--disable-blink-features=AutomationControlled" in args
    # A flag the user asked for stays.
    assert "--disable-gpu" in launch_args(extra_args=["--disable-gpu"])


@pytest.mark.asyncio
async def test_crashed_tab_is_closed_so_the_crawl_can_retry():
    from crawl4ai import CrawlerRunConfig, CrawlResult

    from app.core.crawl_attempts import RetryingCrawler, remember_crawl_page

    class CrashingPage:
        def __init__(self):
            self.closed = asyncio.Event()

        def on(self, event, handler):
            assert event == "crash"
            self.crash = handler

        async def close(self):
            self.closed.set()

    class Crawler:
        attempts = 0

        async def arun(self, url, config, **kwargs):
            self.attempts += 1
            if self.attempts == 1:
                page = await remember_crawl_page(CrashingPage(), config=config)
                await page.crash(page)
                await page.closed.wait()  # a real call on this tab would never return
                raise RuntimeError("Target page has been closed")
            return CrawlResult(url=url, html="<p>ok</p>", success=True)

    crawl = RetryingCrawler(Crawler()).arun("https://crash.example/", config=CrawlerRunConfig())
    assert (await asyncio.wait_for(crawl, timeout=5)).success


@pytest.mark.asyncio
async def test_search_and_light_result(client: httpx.AsyncClient):  # noqa: F811
    from app.core import storage

    job_id = await storage.create_job("scrape", {}, 1)
    await storage.add_result(job_id, 0, {
        "index": 0, "url": "https://perf.example/", "success": True,
        "markdown": "needle " * 400, "markdown_with_citations": "x", "html": "<p>needle</p>",
    })
    db = await storage.get_db()
    # Must match the expression in search_results, or every search parses every stored page.
    async with db.execute(
        "EXPLAIN QUERY PLAN SELECT job_id, idx, url, json_extract(summary, '$.markdown')"
        " FROM results ORDER BY created_at DESC"
    ) as cur:
        plan = " ".join(row["detail"] for row in await cur.fetchall())
    assert "COVERING INDEX idx_results_search" in plan
    assert [hit["job_id"] for hit in (await client.get("/api/search?q=NEEDLE")).json()] == [job_id]

    path = f"/api/jobs/{job_id}/results/0"
    full = await client.get(path)
    light = (await client.get(path, params={"light": True})).json()
    assert full.headers["content-encoding"] == "gzip"
    assert full.json()["html"] == "<p>needle</p>"
    assert light["html_omitted"] is True and "html" not in light
    assert light["markdown"] == full.json()["markdown"]
