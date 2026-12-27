"""Schema generation (one-shot LLM) and instant offline extraction testing."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException

from ..core import storage
from ..core.crawler_pool import get_crawler
from ..core.mapping import MappingError, build_extraction_strategy
from ..core.settings import ARTIFACTS_DIR, get_llm_config
from ..models.schemas import ExtractionTestRequest, SchemaGenerateRequest

router = APIRouter()

MAX_SCHEMA_HTML = 120_000


@router.post("/schema/generate")
async def generate_schema(req: SchemaGenerateRequest):
    from crawl4ai import CacheMode, CrawlerRunConfig, JsonElementExtractionStrategy

    llm = get_llm_config()
    if llm is None:
        raise HTTPException(422, "Schema generation requires an LLM provider — configure one in Settings")

    html = req.html
    if not html:
        if not req.url:
            raise HTTPException(422, "Provide a url or html")
        crawler = await get_crawler()
        result = await crawler.arun(
            req.url, config=CrawlerRunConfig(cache_mode=CacheMode.ENABLED, verbose=False)
        )
        if not result.success:
            raise HTTPException(502, f"Failed to fetch {req.url}: {result.error_message}")
        html = result.cleaned_html or result.html

    if len(html) > MAX_SCHEMA_HTML:
        html = html[:MAX_SCHEMA_HTML]

    def _generate():
        return JsonElementExtractionStrategy.generate_schema(
            html=html,
            schema_type=req.schema_type,
            query=req.query,
            target_json_example=req.target_json_example,
            llm_config=llm,
        )

    try:
        schema = await asyncio.to_thread(_generate)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Schema generation failed: {exc}") from exc
    return {"schema": schema}


@router.get("/extraction/sources")
async def list_extraction_sources(limit: int = 50):
    """List recently crawled pages whose HTML can be tested instantaneously."""
    return await storage.list_extraction_sources(limit=limit)


async def _load_html_for_test(req: ExtractionTestRequest) -> tuple[str, str]:
    if req.html and req.html.strip():
        return req.html, "pasted HTML"
    if req.job_id:
        summary = await storage.get_result(req.job_id, req.result_index)
        if summary is None:
            raise HTTPException(404, f"Result {req.result_index} for job {req.job_id} not found")
        html = summary.get("html") or summary.get("cleaned_html")
        if not html:
            for fname in ("page.html", "cleaned.html"):
                path = ARTIFACTS_DIR / req.job_id / str(req.result_index) / fname
                if path.is_file():
                    html = path.read_text(encoding="utf-8", errors="replace")
                    break
        if not html:
            raise HTTPException(422, "No stored HTML available for this crawled page")
        return html, summary.get("url") or f"job {req.job_id} #{req.result_index}"
    if req.url and req.url.strip():
        from crawl4ai import CacheMode, CrawlerRunConfig

        crawler = await get_crawler()
        result = await crawler.arun(
            req.url.strip(), config=CrawlerRunConfig(cache_mode=CacheMode.ENABLED, verbose=False)
        )
        if not result.success:
            raise HTTPException(502, f"Failed to fetch {req.url}: {result.error_message}")
        return result.html or result.cleaned_html or "", req.url.strip()
    raise HTTPException(422, "Provide html, job_id, or url to test extraction")


@router.post("/extraction/test")
async def test_extraction(req: ExtractionTestRequest) -> dict[str, Any]:
    """Run a CSS, XPath, or Regex extraction strategy directly on HTML without re-crawling."""
    if req.extraction.type not in ("css", "xpath", "regex"):
        raise HTTPException(422, "Instant playground supports css, xpath, and regex strategies")

    resolved_schema = None
    if req.extraction.schema_id is not None:
        saved = await storage.get_schema(req.extraction.schema_id)
        if saved is None:
            raise HTTPException(404, f"Saved schema {req.extraction.schema_id} not found")
        resolved_schema = saved["payload"]

    try:
        strategy = build_extraction_strategy(req.extraction, None, resolved_schema)
    except MappingError as exc:
        raise HTTPException(422, str(exc)) from exc
    if strategy is None:
        raise HTTPException(422, "No extraction strategy configured")

    html, source = await _load_html_for_test(req)
    t0 = time.perf_counter()

    def _run():
        return strategy.extract(source, html)

    try:
        raw = await asyncio.to_thread(_run)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"Extraction failed: {exc}") from exc

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = raw
    else:
        data = raw

    match_count = len(data) if isinstance(data, list) else (len(data) if isinstance(data, dict) else (1 if data else 0))
    return {
        "source": source,
        "html_length": len(html),
        "elapsed_ms": elapsed_ms,
        "match_count": match_count,
        "data": data,
    }


@router.post("/extraction/preview")
async def extraction_preview(req: ExtractionTestRequest):
    """Build inert markup for a script-disabled, network-disabled picker frame."""
    from bs4 import BeautifulSoup

    html, _ = await _load_html_for_test(req)

    def clean():
        doc = BeautifulSoup(html, "html.parser")
        for tag in doc.select("script, link, meta, base, iframe, frame, object, embed, svg, template, noscript"):
            tag.decompose()
        for tag in doc.find_all(True):
            for key in list(tag.attrs):
                if key.lower().startswith("on") or key.lower() in (
                    "src", "srcset", "href", "ping", "action", "formaction", "autofocus", "srcdoc",
                ):
                    del tag[key]
        return str(doc)

    return {"html": await asyncio.to_thread(clean)}
