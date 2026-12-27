"""Job listing, detail, SSE streaming, artifacts, cancel/delete, export."""
from __future__ import annotations

import asyncio
import csv
import difflib
import io
import json
import zipfile
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urljoin, urlparse

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse

from ..core import jobs, storage
from ..core.duplicates import unique_pages
from ..core.settings import ARTIFACTS_DIR
from ..models.schemas import JobMetaUpdate

router = APIRouter()


@router.get("/jobs")
async def list_jobs(
    limit: int = 100,
    collection_id: Optional[int] = None,
    tag: Optional[str] = None,
):
    rows = await storage.list_jobs(limit=limit, collection_id=collection_id, tag=tag)
    for row in rows:
        row["running"] = jobs.is_running(row["id"])
    return rows


@router.get("/tags")
async def list_tags():
    return await storage.list_tags()


@router.patch("/jobs/{job_id}/meta")
async def update_job_meta(job_id: str, body: JobMetaUpdate):
    if await storage.get_job(job_id) is None:
        raise HTTPException(404, "Job not found")
    fields = body.model_fields_set
    kwargs: dict[str, Any] = {}
    if "collection_id" in fields:
        if body.collection_id is not None and await storage.get_collection(body.collection_id) is None:
            raise HTTPException(404, "Collection not found")
        kwargs["collection_id"] = body.collection_id
    if "tags" in fields:
        kwargs["tags"] = body.tags or []
    updated = await storage.set_job_meta(job_id, **kwargs)
    if updated is not None:
        updated["running"] = jobs.is_running(job_id)
    return updated


@router.get("/jobs/{job_id}")
async def get_job(job_id: str):
    job = await storage.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    job["running"] = jobs.is_running(job_id)
    return job


@router.get("/jobs/{job_id}/results")
async def get_job_results(job_id: str, full: bool = False):
    job = await storage.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return await storage.get_results(job_id, full=full)


@router.get("/jobs/{job_id}/results/{index}")
async def get_job_result(job_id: str, index: int, light: bool = False):
    """One page's full result. `light` leaves out the HTML and the citation copies of the markdown."""
    summary = await storage.get_result(job_id, index)
    if summary is None:
        raise HTTPException(404, "Result not found")
    if light:
        summary["html_omitted"] = bool(summary.get("html") or summary.get("cleaned_html"))
        for key in ("html", "cleaned_html", "markdown_with_citations", "references_markdown"):
            summary.pop(key, None)
    return summary


@router.get("/jobs/{job_id}/results/{index}/screenshots")
async def screenshots(job_id: str, index: int):
    db = await storage.get_db()
    async with db.execute("""
        SELECT p.job_id, p.idx AS 'index', p.created_at FROM results c
        JOIN results p ON p.url=c.url AND p.job_id!=c.job_id
        WHERE c.job_id=? AND c.idx=? AND p.success=1 AND json_extract(p.summary,'$.screenshot')=1
        ORDER BY p.created_at DESC LIMIT 100
    """, (job_id, index)) as cursor:
        return [dict(row) for row in await cursor.fetchall()]


DIFF_MAX_LINES = 2000


def _markdown_diff(old: str, new: str) -> list[str]:
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2)
    return list(diff)[2:]  # drop the ---/+++ file header


@router.get("/jobs/{job_id}/results/{index}/diff")
async def diff_job_result(job_id: str, index: int):
    """Compare a page's markdown with the previous crawl of the same URL."""
    current = await storage.get_result(job_id, index)
    if current is None:
        raise HTTPException(404, "Result not found")
    previous = await storage.get_previous_result(job_id, index)
    if previous is None:
        return {"previous": None}
    # difflib is CPU-bound and slow on large pages; keep it off the event loop.
    lines = await asyncio.to_thread(
        _markdown_diff, previous["summary"].get("markdown") or "", current.get("markdown") or ""
    )
    return {
        "previous": {k: previous[k] for k in ("job_id", "index", "created_at")},
        "added": sum(1 for line in lines if line.startswith("+")),
        "removed": sum(1 for line in lines if line.startswith("-")),
        "diff": lines[:DIFF_MAX_LINES],
        "truncated": len(lines) > DIFF_MAX_LINES,
    }


@router.get("/search")
async def search(
    q: str = Query(min_length=2, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    collection_id: Optional[int] = None,
    tag: Optional[str] = None,
):
    """Search every stored page by markdown content or URL."""
    return await storage.search_results(q.strip(), limit=limit, collection_id=collection_id, tag=tag)


def _normalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme}://{parsed.netloc}{path}" + (f"?{parsed.query}" if parsed.query else "")


@router.get("/jobs/{job_id}/graph")
async def get_job_graph(job_id: str):
    """Build a link graph & depth tree for a job's crawled pages."""
    job = await storage.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    results = await storage.get_results(job_id, full=True)

    nodes: list[dict[str, Any]] = []
    url_to_node_id: dict[str, str] = {}
    depth_counts: dict[int, int] = {}

    for r in results:
        idx = r.get("index", 0)
        url = r.get("url") or f"result-{idx}"
        node_id = f"n{idx}"
        parsed = urlparse(url)
        depth = r.get("depth")
        if depth is None:
            depth = 0 if idx == 0 else 1
        depth_int = int(depth)
        depth_counts[depth_int] = depth_counts.get(depth_int, 0) + 1
        links = r.get("links") or {}
        internal = links.get("internal") if isinstance(links, dict) else []
        external = links.get("external") if isinstance(links, dict) else []
        title = (r.get("metadata") or {}).get("title")
        path_label = parsed.path.strip("/") or parsed.netloc or url
        if len(path_label) > 42:
            path_label = "…" + path_label[-41:]

        nodes.append(
            {
                "id": node_id,
                "index": idx,
                "url": url,
                "title": title,
                "label": path_label,
                "domain": parsed.netloc,
                "depth": depth_int,
                "success": bool(r.get("success")),
                "status_code": r.get("status_code"),
                "score": r.get("score"),
                "markdown_length": len(r.get("markdown") or ""),
                "internal_links": len(internal) if isinstance(internal, list) else 0,
                "external_links": len(external) if isinstance(external, list) else 0,
            }
        )
        url_to_node_id[url] = node_id
        url_to_node_id[_normalize_url(url)] = node_id

    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str]] = set()
    has_parent: set[str] = set()

    for r in results:
        src_id = f"n{r.get('index', 0)}"
        base_url = r.get("url") or ""
        links = r.get("links")
        if not isinstance(links, dict):
            continue
        for kind in ("internal", "external"):
            for item in links.get(kind) or []:
                href = item.get("href") if isinstance(item, dict) else (item if isinstance(item, str) else None)
                if not href:
                    continue
                resolved = urljoin(base_url, href)
                dst_id = url_to_node_id.get(resolved) or url_to_node_id.get(_normalize_url(resolved))
                if not dst_id or dst_id == src_id:
                    continue
                pair = (src_id, dst_id)
                if pair not in seen_edges:
                    seen_edges.add(pair)
                    edges.append({"source": src_id, "target": dst_id, "kind": kind})
                    has_parent.add(dst_id)

    # Connect any deeper node that had no explicit link match to an ancestor at depth - 1 (fallback tree edge)
    by_depth: dict[int, list[dict[str, Any]]] = {}
    for n in nodes:
        by_depth.setdefault(n["depth"], []).append(n)
    for n in nodes:
        if n["depth"] > 0 and n["id"] not in has_parent:
            parents = by_depth.get(n["depth"] - 1) or by_depth.get(0) or []
            if parents:
                src_id = parents[0]["id"]
                if (src_id, n["id"]) not in seen_edges:
                    seen_edges.add((src_id, n["id"]))
                    edges.append({"source": src_id, "target": n["id"], "kind": "inferred"})

    return {
        "job_id": job_id,
        "nodes": nodes,
        "edges": edges,
        "depth_counts": {str(k): v for k, v in sorted(depth_counts.items())},
    }


@router.get("/jobs/{job_id}/stream")
async def stream_job(job_id: str):
    return StreamingResponse(
        jobs.sse_stream(job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    if not await jobs.cancel_job(job_id):
        raise HTTPException(409, "Job is not running")
    return {"ok": True}


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: str):
    await jobs.cancel_job(job_id, wait=True)
    await storage.delete_job(job_id)
    return {"ok": True}


_MEDIA_TYPES = {
    ".png": "image/png",
    ".pdf": "application/pdf",
    ".md": "text/markdown; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json",
    ".mhtml": "message/rfc822",
}


def _safe_artifact_path(job_id: str, index: int, name: str) -> Path:
    base = (ARTIFACTS_DIR / job_id / str(index)).resolve()
    path = (base / name).resolve()
    if not str(path).startswith(str(base)) or not path.is_file():
        raise HTTPException(404, "Artifact not found")
    return path


@router.get("/jobs/{job_id}/artifacts/{index}/{name}")
async def get_artifact(job_id: str, index: int, name: str, download: bool = False):
    path = _safe_artifact_path(job_id, index, name)
    media_type = _MEDIA_TYPES.get(path.suffix, "application/octet-stream")
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{job_id}_{index}_{name}"'
    return FileResponse(path, media_type=media_type, headers=headers)


@router.get("/jobs/{job_id}/export.zip")
async def export_job(job_id: str, unique: bool = False):
    job = await storage.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    results = await storage.get_results(job_id, full=True)

    if unique:
        results = await asyncio.to_thread(unique_pages, results)
    included = {str(r["index"]) for r in results}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("job.json", json.dumps({k: v for k, v in job.items() if k != "running"}, indent=2, default=str))
        zf.writestr("results.json", json.dumps(results, indent=2, default=str))
        job_dir = ARTIFACTS_DIR / job_id
        if job_dir.is_dir():
            for path in sorted(job_dir.rglob("*")):
                if unique and (path.relative_to(job_dir).parts[0] not in included or path.name == "workflow.jsonl"):
                    continue
                if path.is_file():
                    zf.write(path, arcname=str(path.relative_to(job_dir)))
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="crawl_{job_id}.zip"'},
    )


def _csv_cell(value: Any) -> Any:
    """Crawled text must not run as a formula when the CSV opens in a spreadsheet."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


_EXPORT_TYPES = {
    "md": "text/markdown; charset=utf-8",
    "jsonl": "application/x-ndjson",
    "csv": "text/csv; charset=utf-8",
}
_CSV_FIELDS = ["index", "url", "success", "status_code", "depth", "score", "title", "markdown_length", "error_message"]


@router.get("/jobs/{job_id}/export.{fmt}")
async def export_job_as(job_id: str, fmt: Literal["md", "jsonl", "csv"], unique: bool = False):
    """Whole job as one file: combined markdown, JSON lines, or a CSV page index."""
    if await storage.get_job(job_id) is None:
        raise HTTPException(404, "Job not found")
    results = await storage.get_results(job_id, full=True)
    if unique:
        results = await asyncio.to_thread(unique_pages, results)
    for result in results:
        result["title"] = (result.get("metadata") or {}).get("title")

    if fmt == "md":
        body = "\n\n---\n\n".join(
            f"> Source: {r.get('url')}\n\n{r['markdown']}" for r in results if r.get("markdown")
        )
    elif fmt == "jsonl":
        keys = ("url", "title", "success", "status_code", "depth", "score", "markdown", "extracted_content", "metadata")
        body = "".join(json.dumps({k: r.get(k) for k in keys}, default=str) + "\n" for r in results)
    else:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=_CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            r["markdown_length"] = len(r.get("markdown") or "")
            writer.writerow({k: _csv_cell(r.get(k)) for k in _CSV_FIELDS})
        body = out.getvalue()
    return Response(
        body,
        media_type=_EXPORT_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="crawl_{job_id}.{fmt}"'},
    )
