"""Job runner factories — the code that actually drives crawl4ai per job type."""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from contextlib import aclosing
from typing import Any, Awaitable, Callable, Optional

from ..models.schemas import (
    AdaptiveRequest,
    BatchCrawlRequest,
    CrawlRequest,
    DeepCrawlRequest,
)
from . import storage
from .crawler_pool import get_crawler
from .mapping import (
    build_adaptive_config,
    build_crawler_config,
    build_deep_crawl_strategy,
    build_dispatcher,
)
from .results import artifact_dir, serialize_result
from .settings import get_llm_config

Publish = Callable[..., Awaitable[None]]


async def _save_crawl_result(
    result, job_id: str, index: int, publish: Publish, total: Optional[int] = None
) -> bool:
    async def save() -> bool:
        summary = await asyncio.to_thread(serialize_result, result, job_id, index)
        await storage.add_result(job_id, index, summary)
        event: dict[str, Any] = {"result": storage.slim_summary(summary), "completed": index + 1}
        if total is not None:
            event["total"] = total
        await publish(job_id, "result", event)
        return summary["success"]

    # A stop can interrupt navigation immediately; finish saving a page already returned.
    pending = asyncio.create_task(save())
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        await pending
        raise


def make_single_crawl_runner(req: CrawlRequest, resolved_schema: Optional[dict] = None):
    async def runner(job_id: str, publish: Publish) -> None:
        from .crawl_attempts import RetryingCrawler
        from .pagination import button_pages, expand_script, next_url

        llm = get_llm_config()
        config = build_crawler_config(req.config, llm, resolved_schema)
        crawler = await get_crawler(req.config.browser)

        options = req.pagination
        if options and options.mode == "button":
            async with aclosing(button_pages(crawler, config, req.url, options, job_id)) as pages:
                index = 0
                async for result in pages:
                    await storage.update_job(job_id, total_urls=index + 1)
                    if not await _save_crawl_result(result, job_id, index, publish, total=index + 1):
                        raise RuntimeError(result.error_message or "Crawl failed")
                    index += 1
            return
        if options and options.mode != "links":
            scripts = config.js_code or []
            config.js_code = ([scripts] if isinstance(scripts, str) else scripts) + [expand_script(options)]
        url = req.url
        seen = set()
        while url:
            index = len(seen)
            seen.add(url)
            await publish(job_id, "progress", {"message": f"Crawling {url}"})
            result = await RetryingCrawler(crawler).arun(url, config=config)
            if not await _save_crawl_result(result, job_id, index, publish, total=index + 1):
                raise RuntimeError(result.error_message or "Crawl failed")
            if not options or options.mode != "links" or len(seen) >= options.limit:
                break
            url = await asyncio.to_thread(next_url, result.html, result.redirected_url or url,
                                          req.url, options, len(seen), seen)
            if url:
                await storage.update_job(job_id, total_urls=index + 2)

    return runner


def make_batch_crawl_runner(req: BatchCrawlRequest, resolved_schema: Optional[dict] = None):
    async def runner(job_id: str, publish: Publish) -> None:
        from .crawl_streams import stream_results
        from .automation import discover, export_records

        if req.workflow and not req.urls:
            await publish(job_id, "progress", {"message": "Discovering sitemap URLs"})
            req.urls = await discover(req.workflow)
            # Persist the discovered input once, without resolved browser credentials.
            payload = (await storage.get_job(job_id))["payload"]
            payload["urls"] = req.urls
            await storage.update_job(job_id, payload=json.dumps(payload), total_urls=len(req.urls))

        llm = get_llm_config()
        config = build_crawler_config(req.config, llm, resolved_schema, stream=True)
        dispatcher = build_dispatcher(req.dispatcher)
        crawler = await get_crawler(req.config.browser)
        await publish(
            job_id, "progress", {"message": f"Crawling {len(req.urls)} URLs"}
        )
        saved = await storage.get_results(job_id, full=False)
        index = len(saved)
        failures = sum(not r["success"] for r in saved)
        completed = Counter(r["url"] for r in saved)
        remaining = []
        for url in req.urls:
            if completed[url]:
                completed[url] -= 1
            else:
                remaining.append(url)
        if remaining:
            async with aclosing(stream_results(crawler, remaining, config, dispatcher)) as results:
                async for result in results:
                    if not await _save_crawl_result(result, job_id, index, publish, total=len(req.urls)):
                        failures += 1
                    index += 1
        if failures == len(req.urls) and req.urls:
            raise RuntimeError("All URLs failed to crawl")
        if req.workflow:
            await export_records(job_id, req.workflow)

    return runner


def make_deep_crawl_runner(req: DeepCrawlRequest, resolved_schema: Optional[dict] = None):
    async def runner(job_id: str, publish: Publish) -> None:
        from .crawl_streams import DeepCrawlStreams

        llm = get_llm_config()
        strategy = build_deep_crawl_strategy(req)
        page_limit = req.max_pages
        if page_limit is not None and page_limit > 0 and req.strategy in ("bfs", "best_first"):
            # Crawl4AI 0.7 breaks before yielding the page that reaches its limit.
            strategy.max_pages += 1
        config = build_crawler_config(req.config, llm, resolved_schema, stream=True)
        crawler = await get_crawler(req.config.browser)
        await publish(
            job_id,
            "progress",
            {"message": f"Deep crawl ({req.strategy}) from {req.url}, depth ≤ {req.max_depth}"},
        )
        saved = await storage.get_results(job_id)
        index = len(saved)
        successes = sum(r["success"] for r in saved)
        streams = DeepCrawlStreams(crawler)
        streams.checkpoint = {r["url"]: r for r in saved}
        if page_limit and successes >= page_limit:
            return
        try:
            async with aclosing(await strategy.arun(start_url=req.url, crawler=streams, config=config)) as results:
                async for result in results:
                    if getattr(result, "replayed", False):
                        continue
                    success = await _save_crawl_result(result, job_id, index, publish)
                    index += 1
                    if success:
                        successes += 1
                        if page_limit is not None and successes >= page_limit:
                            break
        finally:
            await streams.close()
            await strategy.shutdown()
        if index == 0:
            raise RuntimeError("Deep crawl produced no pages")
        if successes == 0:
            raise RuntimeError("All pages failed to crawl")

    return runner


def make_adaptive_runner(req: AdaptiveRequest):
    async def runner(job_id: str, publish: Publish) -> None:
        from crawl4ai import AdaptiveCrawler

        config = build_adaptive_config(req)
        crawler = await get_crawler()
        adaptive = AdaptiveCrawler(crawler=crawler, config=config)
        await publish(
            job_id,
            "progress",
            {"message": f"Adaptive crawl from {req.start_url} for query: {req.query!r}"},
        )
        state = await adaptive.digest(start_url=req.start_url, query=req.query)

        confidence = None
        for attr in ("confidence",):
            value = getattr(adaptive, attr, None)
            if isinstance(value, (int, float)):
                confidence = float(value)
        metrics = dict(getattr(state, "metrics", {}) or {})

        relevant: list[dict[str, Any]] = []
        try:
            relevant = adaptive.get_relevant_content(top_k=min(req.max_pages, 20)) or []
        except Exception:
            pass

        index = 0
        for item in relevant:
            url = item.get("url") if isinstance(item, dict) else None
            content = (item.get("content") if isinstance(item, dict) else None) or ""
            score = item.get("score") if isinstance(item, dict) else None
            name = "relevant.md"
            (artifact_dir(job_id, index) / name).write_text(content, encoding="utf-8")
            summary = {
                "index": index,
                "url": url,
                "success": True,
                "score": score,
                "markdown": content,
                "artifacts": [name],
            }
            await storage.add_result(job_id, index, summary)
            await publish(job_id, "result", {"result": storage.slim_summary(summary)})
            index += 1

        stats = {
            "confidence": confidence,
            "pages_crawled": len(getattr(state, "crawled_urls", []) or []),
            "metrics": json.loads(json.dumps(metrics, default=str)),
            "crawl_order": list(getattr(state, "crawl_order", []) or []),
        }
        await storage.update_job(job_id, extra=json.dumps(stats, default=str))
        await publish(job_id, "adaptive_stats", {"stats": stats})

    return runner
