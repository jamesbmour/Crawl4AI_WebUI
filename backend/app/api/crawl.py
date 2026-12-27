"""Crawl job endpoints: single, batch, deep, adaptive."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from ..core import jobs, storage
from ..core.mapping import MappingError
from ..core.runners import (
    make_adaptive_runner,
    make_batch_crawl_runner,
    make_deep_crawl_runner,
    make_single_crawl_runner,
)
from ..models.schemas import (
    AdaptiveRequest,
    BatchCrawlRequest,
    CrawlConfigPayload,
    CrawlRequest,
    DeepCrawlRequest,
)

router = APIRouter()


async def _resolve_schema(config: CrawlConfigPayload) -> Optional[dict[str, Any]]:
    schema_id = config.extraction.schema_id
    if schema_id is None:
        return None
    saved = await storage.get_schema(schema_id)
    if saved is None:
        raise HTTPException(404, f"Saved schema {schema_id} not found")
    return saved["payload"]


async def _resolve_auth_profile(config: CrawlConfigPayload) -> None:
    profile_id = config.browser.auth_profile_id
    if profile_id is None:
        return
    profile = await storage.get_auth_profile(profile_id)
    if profile is None:
        raise HTTPException(404, f"Auth profile {profile_id} not found")
    # Merge saved profile beneath explicit per-request overrides.
    if profile.get("headers"):
        config.browser.headers = {**profile["headers"], **(config.browser.headers or {})}
    if profile.get("cookies"):
        config.browser.cookies = [*profile["cookies"], *(config.browser.cookies or [])]
    if profile.get("storage_state") and config.browser.storage_state is None:
        config.browser.storage_state = profile["storage_state"]


def _validate(fn, *args, **kwargs):
    """Run a mapping build eagerly so config errors return 422 instead of failing the job."""
    try:
        return fn(*args, **kwargs)
    except MappingError as exc:
        raise HTTPException(422, str(exc)) from exc


async def launch_crawl_job(
    job_type: str,
    payload: dict[str, Any],
    *,
    collection_id: Optional[int] = None,
    tags: Optional[list[str]] = None,
    schedule_id: Optional[int] = None,
) -> str:
    """Validate and start a scrape, batch, or deep crawl job programmatically."""
    from ..core.mapping import build_crawler_config, build_deep_crawl_strategy, build_dispatcher
    from ..core.settings import get_llm_config

    if job_type == "scrape":
        req = CrawlRequest.model_validate(payload)
        stored_payload = req.model_dump(mode="json")
        await _resolve_auth_profile(req.config)
        resolved = await _resolve_schema(req.config)
        _validate(build_crawler_config, req.config, get_llm_config(), resolved)
        return await jobs.start_job(
            "scrape",
            stored_payload,
            make_single_crawl_runner(req, resolved),
            total_urls=1,
            collection_id=collection_id if collection_id is not None else req.collection_id,
            tags=tags if tags is not None else req.tags,
            schedule_id=schedule_id,
        )
    if job_type == "batch":
        req = BatchCrawlRequest.model_validate(payload)
        urls = [u.strip() for u in req.urls if u.strip()]
        if not urls and not req.workflow:
            raise HTTPException(422, "No URLs provided")
        req.urls = urls
        stored_payload = req.model_dump(mode="json")
        await _resolve_auth_profile(req.config)
        resolved = await _resolve_schema(req.config)
        _validate(build_crawler_config, req.config, get_llm_config(), resolved)
        _validate(build_dispatcher, req.dispatcher)
        return await jobs.start_job(
            "batch",
            stored_payload,
            make_batch_crawl_runner(req, resolved),
            total_urls=len(urls),
            collection_id=collection_id if collection_id is not None else req.collection_id,
            tags=tags if tags is not None else req.tags,
            schedule_id=schedule_id,
        )
    if job_type == "deep":
        req = DeepCrawlRequest.model_validate(payload)
        stored_payload = req.model_dump(mode="json")
        await _resolve_auth_profile(req.config)
        resolved = await _resolve_schema(req.config)
        _validate(build_deep_crawl_strategy, req)
        _validate(build_crawler_config, req.config, get_llm_config(), resolved)
        return await jobs.start_job(
            "deep",
            stored_payload,
            make_deep_crawl_runner(req, resolved),
            collection_id=collection_id if collection_id is not None else req.collection_id,
            tags=tags if tags is not None else req.tags,
            schedule_id=schedule_id,
        )
    raise HTTPException(422, f"Unsupported job type: {job_type}")


@router.post("/jobs/{job_id}/pause")
async def pause(job_id: str):
    job = await storage.get_job(job_id)
    if not job or job["type"] not in ("batch", "deep") or not await jobs.pause_job(job_id):
        raise HTTPException(409, "Only active batch or deep crawls can pause")
    return {"job_id": job_id}


@router.post("/jobs/{job_id}/resume")
async def resume(job_id: str):
    job = await storage.get_job(job_id)
    if not job or job["type"] not in ("batch", "deep") or job["status"] != "paused":
        raise HTTPException(409, "Expected a paused batch or deep crawl")
    batch = job["type"] == "batch"
    req = (BatchCrawlRequest if batch else DeepCrawlRequest).model_validate(job["payload"])
    await _resolve_auth_profile(req.config)
    schema = await _resolve_schema(req.config)
    runner = (make_batch_crawl_runner if batch else make_deep_crawl_runner)(req, schema)
    db = await storage.get_db()
    claim = await db.execute("UPDATE jobs SET status='queued' WHERE id=? AND status='paused'", (job_id,))
    await db.commit()
    if not claim.rowcount:
        raise HTTPException(409, "Job already resumed")
    return {"job_id": await jobs.run_existing(job_id, runner)}


@router.post("/crawl")
async def start_crawl(req: CrawlRequest) -> dict[str, str]:
    job_id = await launch_crawl_job("scrape", req.model_dump(mode="json", by_alias=True))
    return {"job_id": job_id}


@router.post("/crawl/batch")
async def start_batch(req: BatchCrawlRequest) -> dict[str, str]:
    job_id = await launch_crawl_job("batch", req.model_dump(mode="json", by_alias=True))
    return {"job_id": job_id}


@router.post("/crawl/deep")
async def start_deep(req: DeepCrawlRequest) -> dict[str, str]:
    job_id = await launch_crawl_job("deep", req.model_dump(mode="json", by_alias=True))
    return {"job_id": job_id}


@router.post("/adaptive")
async def start_adaptive(req: AdaptiveRequest) -> dict[str, str]:
    from ..core.mapping import build_adaptive_config

    _validate(build_adaptive_config, req)
    job_id = await jobs.start_job(
        "adaptive",
        req.model_dump(mode="json"),
        make_adaptive_runner(req),
        collection_id=req.collection_id,
        tags=req.tags,
    )
    return {"job_id": job_id}
