"""Crawl analytics, disk usage metrics, and retention/cleanup endpoints."""
from __future__ import annotations

import datetime as dt
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter

from ..core import jobs, storage
from ..core.settings import ARTIFACTS_DIR, DB_PATH
from ..models.schemas import StorageCleanupRequest

router = APIRouter()


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


@router.get("/analytics")
async def get_analytics(days: int = 30) -> dict[str, Any]:
    days = max(1, min(days, 365))
    db = await storage.get_db()
    now = time.time()
    since = now - days * 86400

    async with db.execute("SELECT id, type, status, created_at, started_at, finished_at, completed_urls FROM jobs") as cur:
        all_jobs = [dict(r) for r in await cur.fetchall()]

    async with db.execute("SELECT job_id, url, success, created_at FROM results") as cur:
        all_results = [dict(r) for r in await cur.fetchall()]

    schedules = await storage.list_schedules()
    active_schedules = sum(1 for s in schedules if s.get("enabled"))

    total_jobs = len(all_jobs)
    status_counts = Counter(j["status"] for j in all_jobs)
    type_counts = Counter(j["type"] for j in all_jobs)

    durations = [
        max(0.0, j["finished_at"] - j["started_at"])
        for j in all_jobs
        if j.get("started_at") and j.get("finished_at")
    ]
    avg_duration_s = round(sum(durations) / len(durations), 2) if durations else 0.0

    total_pages = len(all_results)
    successful_pages = sum(1 for r in all_results if r.get("success"))
    success_rate = round((successful_pages / total_pages) * 100, 1) if total_pages else 0.0

    # Daily time series over the requested window
    today = dt.datetime.fromtimestamp(now, tz=dt.timezone.utc).date()
    daily_map: dict[str, dict[str, Any]] = {}
    for offset in range(days - 1, -1, -1):
        day = (today - dt.timedelta(days=offset)).isoformat()
        daily_map[day] = {"date": day, "jobs": 0, "completed": 0, "failed": 0, "pages": 0}

    for j in all_jobs:
        if j["created_at"] < since:
            continue
        day = dt.datetime.fromtimestamp(j["created_at"], tz=dt.timezone.utc).date().isoformat()
        if day in daily_map:
            daily_map[day]["jobs"] += 1
            if j["status"] == "completed":
                daily_map[day]["completed"] += 1
            elif j["status"] == "failed":
                daily_map[day]["failed"] += 1

    domain_stats: dict[str, dict[str, Any]] = {}
    for r in all_results:
        if r["created_at"] >= since:
            day = dt.datetime.fromtimestamp(r["created_at"], tz=dt.timezone.utc).date().isoformat()
            if day in daily_map:
                daily_map[day]["pages"] += 1
        url = r.get("url") or ""
        host = urlparse(url).netloc or "(local)"
        entry = domain_stats.setdefault(host, {"domain": host, "pages": 0, "succeeded": 0})
        entry["pages"] += 1
        if r.get("success"):
            entry["succeeded"] += 1

    top_domains = sorted(domain_stats.values(), key=lambda d: d["pages"], reverse=True)[:12]
    for d in top_domains:
        d["success_rate"] = round((d["succeeded"] / d["pages"]) * 100, 1) if d["pages"] else 0.0

    # Disk storage footprint
    db_bytes = DB_PATH.stat().st_size if DB_PATH.is_file() else 0
    for suffix in ("-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.is_file():
            db_bytes += p.stat().st_size

    artifacts_bytes = 0
    job_sizes: list[dict[str, Any]] = []
    if ARTIFACTS_DIR.is_dir():
        for entry in ARTIFACTS_DIR.iterdir():
            if entry.is_dir():
                sz = _dir_size(entry)
                artifacts_bytes += sz
                if sz > 0:
                    job_sizes.append({"job_id": entry.name, "bytes": sz})
    job_sizes.sort(key=lambda x: x["bytes"], reverse=True)

    return {
        "window_days": days,
        "summary": {
            "total_jobs": total_jobs,
            "total_pages": total_pages,
            "successful_pages": successful_pages,
            "success_rate": success_rate,
            "avg_duration_s": avg_duration_s,
            "active_schedules": active_schedules,
            "status_counts": dict(status_counts),
            "type_counts": dict(type_counts),
        },
        "daily": list(daily_map.values()),
        "top_domains": top_domains,
        "storage": {
            "db_bytes": db_bytes,
            "artifacts_bytes": artifacts_bytes,
            "total_bytes": db_bytes + artifacts_bytes,
            "largest_jobs": job_sizes[:10],
        },
    }


@router.post("/storage/cleanup")
async def cleanup_storage(body: StorageCleanupRequest) -> dict[str, Any]:
    """Preview or execute pruning of old jobs or their binary artifacts."""
    db = await storage.get_db()
    clauses: list[str] = []
    params: list[Any] = []

    if body.older_than_days is not None:
        cutoff = time.time() - body.older_than_days * 86400
        clauses.append("created_at <= ?")
        params.append(cutoff)
    if body.statuses:
        placeholders = ",".join("?" for _ in body.statuses)
        clauses.append(f"status IN ({placeholders})")
        params.extend(body.statuses)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    async with db.execute(f"SELECT id, status, created_at FROM jobs {where}", params) as cur:
        candidates = [dict(r) for r in await cur.fetchall()]

    # Never prune currently running jobs.
    matched = [c for c in candidates if c["status"] != "paused" and not jobs.is_running(c["id"])]
    reclaim_bytes = 0
    for c in matched:
        reclaim_bytes += _dir_size(ARTIFACTS_DIR / c["id"])

    if not body.dry_run:
        for c in matched:
            if body.artifacts_only:
                shutil.rmtree(ARTIFACTS_DIR / c["id"], ignore_errors=True)
            else:
                await storage.delete_job(c["id"])
        if body.vacuum:
            await storage.vacuum_db()

    return {
        "dry_run": body.dry_run,
        "artifacts_only": body.artifacts_only,
        "matched_jobs": len(matched),
        "reclaimed_bytes": reclaim_bytes,
        "job_ids": [c["id"] for c in matched[:50]],
    }
