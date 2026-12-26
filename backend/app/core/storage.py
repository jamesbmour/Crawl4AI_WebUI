"""SQLite persistence for jobs, per-URL results, schemas and profiles."""
from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import time
import uuid
from typing import Any, Optional

import aiosqlite

from .settings import ARTIFACTS_DIR, DB_PATH, ensure_dirs

_UNSET = object()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL,
    error TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    total_urls INTEGER DEFAULT 0,
    completed_urls INTEGER DEFAULT 0,
    extra TEXT,
    collection_id INTEGER,
    schedule_id INTEGER
);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    url TEXT,
    success INTEGER,
    summary TEXT NOT NULL,
    summary_slim TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_results_job_idx ON results(job_id, idx);
CREATE INDEX IF NOT EXISTS idx_results_url ON results(url);
-- Covering indexes: the page blobs in `summary` are slow to read past.
CREATE INDEX IF NOT EXISTS idx_results_recent ON results(created_at, job_id, idx, url, success);
CREATE INDEX IF NOT EXISTS idx_results_search
    ON results(created_at, job_id, idx, url, json_extract(summary, '$.markdown'));
DROP INDEX IF EXISTS idx_results_job;
CREATE TABLE IF NOT EXISTS schemas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    config TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    color TEXT DEFAULT '#3b82f6',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_tags (
    job_id TEXT NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (job_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_job_tags_tag ON job_tags(tag);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    job_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    interval_minutes INTEGER,
    cron_expr TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    collection_id INTEGER,
    tags TEXT,
    last_run_at REAL,
    next_run_at REAL,
    last_job_id TEXT,
    last_status TEXT,
    last_changed INTEGER NOT NULL DEFAULT 0,
    run_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS webhooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'json',
    events TEXT NOT NULL,
    secret TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    webhook_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    job_id TEXT,
    status_code INTEGER,
    success INTEGER NOT NULL,
    error TEXT,
    payload_preview TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_wh ON webhook_deliveries(webhook_id, created_at DESC);
CREATE TABLE IF NOT EXISTS auth_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    domain TEXT,
    headers TEXT NOT NULL,
    cookies TEXT NOT NULL,
    storage_state TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    last_used_at REAL
);
"""

_db: Optional[aiosqlite.Connection] = None


async def get_db() -> aiosqlite.Connection:
    global _db
    if _db is None:
        ensure_dirs()
        _db = await aiosqlite.connect(DB_PATH)
        _db.row_factory = aiosqlite.Row
        # WAL lets readers (job list/detail polling) proceed while a deep
        # crawl is writing results; busy_timeout avoids "database is locked"
        # errors under the write-per-page churn of long-running jobs.
        await _db.execute("PRAGMA journal_mode=WAL")
        await _db.execute("PRAGMA busy_timeout=5000")
        await _db.execute("PRAGMA synchronous=NORMAL")
        await _db.executescript(_SCHEMA)
        # Serialize the schema upgrade across processes using the same database.
        await _db.execute("BEGIN IMMEDIATE")
        async with _db.execute("PRAGMA table_info(results)") as cur:
            result_columns = {row["name"] for row in await cur.fetchall()}
        if "summary_slim" not in result_columns:
            await _db.execute("ALTER TABLE results ADD COLUMN summary_slim TEXT")
        async with _db.execute("PRAGMA table_info(jobs)") as cur:
            job_columns = {row["name"] for row in await cur.fetchall()}
        if "collection_id" not in job_columns:
            await _db.execute("ALTER TABLE jobs ADD COLUMN collection_id INTEGER")
        if "schedule_id" not in job_columns:
            await _db.execute("ALTER TABLE jobs ADD COLUMN schedule_id INTEGER")
        await _db.commit()
    return _db


async def close_db() -> None:
    global _db
    if _db is not None:
        await _db.close()
        _db = None


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

async def create_job(
    job_type: str,
    payload: dict[str, Any],
    total_urls: int = 0,
    *,
    collection_id: Optional[int] = None,
    tags: Optional[list[str]] = None,
    schedule_id: Optional[int] = None,
) -> str:
    db = await get_db()
    job_id = uuid.uuid4().hex[:12]
    await db.execute(
        """INSERT INTO jobs (id, type, status, payload, created_at, total_urls, collection_id, schedule_id)
           VALUES (?,?,?,?,?,?,?,?)""",
        (job_id, job_type, "queued", json.dumps(payload), time.time(), total_urls, collection_id, schedule_id),
    )
    if tags:
        clean_tags = sorted({t.strip() for t in tags if t and t.strip()})
        for tag in clean_tags:
            await db.execute("INSERT OR IGNORE INTO job_tags (job_id, tag) VALUES (?, ?)", (job_id, tag))
    await db.commit()
    return job_id


async def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    db = await get_db()
    cols = ", ".join(f"{k} = ?" for k in fields)
    await db.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), job_id))
    await db.commit()


async def _tags_for_jobs(job_ids: list[str]) -> dict[str, list[str]]:
    if not job_ids:
        return {}
    db = await get_db()
    placeholders = ",".join("?" for _ in job_ids)
    async with db.execute(
        f"SELECT job_id, tag FROM job_tags WHERE job_id IN ({placeholders}) ORDER BY tag",
        job_ids,
    ) as cur:
        rows = await cur.fetchall()
    out: dict[str, list[str]] = {}
    for row in rows:
        out.setdefault(row["job_id"], []).append(row["tag"])
    return out


async def get_job(job_id: str) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        return None
    job = _job_row(row)
    job["tags"] = (await _tags_for_jobs([job_id])).get(job_id, [])
    return job


async def list_jobs(
    limit: int = 100,
    *,
    collection_id: Optional[int] = None,
    tag: Optional[str] = None,
    schedule_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    db = await get_db()
    clauses: list[str] = []
    params: list[Any] = []
    if collection_id is not None:
        clauses.append("j.collection_id = ?")
        params.append(collection_id)
    if schedule_id is not None:
        clauses.append("j.schedule_id = ?")
        params.append(schedule_id)
    if tag:
        clauses.append("EXISTS (SELECT 1 FROM job_tags jt WHERE jt.job_id = j.id AND jt.tag = ?)")
        params.append(tag)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    async with db.execute(
        f"SELECT j.* FROM jobs j {where} ORDER BY j.created_at DESC LIMIT ?",
        params,
    ) as cur:
        rows = await cur.fetchall()
    jobs_out = [_job_row(r) for r in rows]
    tags_map = await _tags_for_jobs([j["id"] for j in jobs_out])
    for j in jobs_out:
        j["tags"] = tags_map.get(j["id"], [])
    return jobs_out


async def set_job_meta(
    job_id: str,
    *,
    collection_id: Any = _UNSET,
    tags: Any = _UNSET,
) -> Optional[dict[str, Any]]:
    db = await get_db()
    if collection_id is not _UNSET:
        await db.execute("UPDATE jobs SET collection_id = ? WHERE id = ?", (collection_id, job_id))
    if tags is not _UNSET:
        await db.execute("DELETE FROM job_tags WHERE job_id = ?", (job_id,))
        clean = sorted({t.strip() for t in (tags or []) if t and t.strip()})
        for tag in clean:
            await db.execute("INSERT OR IGNORE INTO job_tags (job_id, tag) VALUES (?, ?)", (job_id, tag))
    await db.commit()
    return await get_job(job_id)


async def list_tags() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT tag, COUNT(*) AS count FROM job_tags GROUP BY tag ORDER BY count DESC, tag ASC"
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def delete_job(job_id: str) -> None:
    db = await get_db()
    await db.execute("DELETE FROM results WHERE job_id = ?", (job_id,))
    await db.execute("DELETE FROM job_tags WHERE job_id = ?", (job_id,))
    await db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    await db.commit()
    shutil.rmtree(ARTIFACTS_DIR / job_id, ignore_errors=True)


def _job_row(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    d["payload"] = json.loads(d["payload"]) if d.get("payload") else {}
    if d.get("extra"):
        d["extra"] = json.loads(d["extra"])
    return d


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

async def add_result(job_id: str, index: int, summary: dict[str, Any]) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO results (job_id, idx, url, success, summary, summary_slim, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            job_id,
            index,
            summary.get("url"),
            1 if summary.get("success") else 0,
            json.dumps(summary, default=str),
            json.dumps(slim_summary(summary), default=str),
            time.time(),
        ),
    )
    await db.execute(
        "UPDATE jobs SET completed_urls = completed_urls + 1 WHERE id = ?", (job_id,)
    )
    await db.commit()


async def get_result(job_id: str, index: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT summary FROM results WHERE job_id = ? AND idx = ? ORDER BY id LIMIT 1",
        (job_id, index),
    ) as cur:
        row = await cur.fetchone()
    return json.loads(row["summary"]) if row else None


async def get_results(job_id: str, full: bool = True) -> list[dict[str, Any]]:
    db = await get_db()
    # Older rows have no slim summary and can still be read without a rewrite.
    fields = "summary" if full else (
        "COALESCE(summary_slim, summary) AS summary, summary_slim IS NOT NULL AS is_slim"
    )
    async with db.execute(
        f"SELECT {fields} FROM results WHERE job_id = ? ORDER BY idx", (job_id,)
    ) as cur:
        rows = await cur.fetchall()
    out = []
    for row in rows:
        summary = json.loads(row["summary"])
        if not full and not row["is_slim"]:
            summary = slim_summary(summary)
        out.append(summary)
    return out


async def get_previous_result(job_id: str, index: int) -> Optional[dict[str, Any]]:
    """Latest successful result for the same URL saved by an earlier job."""
    db = await get_db()
    async with db.execute(
        """SELECT p.job_id, p.idx, p.created_at, p.summary
           FROM results c JOIN results p
             ON p.url = c.url AND p.success = 1 AND p.job_id != c.job_id AND p.created_at < c.created_at
           WHERE c.job_id = ? AND c.idx = ?
           ORDER BY p.created_at DESC LIMIT 1""",
        (job_id, index),
    ) as cur:
        row = await cur.fetchone()
    if row is None:
        return None
    return {
        "job_id": row["job_id"],
        "index": row["idx"],
        "created_at": row["created_at"],
        "summary": json.loads(row["summary"]),
    }


async def search_results(
    query: str,
    limit: int = 50,
    *,
    collection_id: Optional[int] = None,
    tag: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Case-insensitive substring search over stored page markdown and URLs."""
    db = await get_db()
    filters: list[str] = []
    params: dict[str, Any] = {"q": query, "limit": limit}
    if collection_id is not None:
        filters.append("j.collection_id = :collection_id")
        params["collection_id"] = collection_id
    if tag:
        filters.append("EXISTS (SELECT 1 FROM job_tags jt WHERE jt.job_id = r.job_id AND jt.tag = :tag)")
        params["tag"] = tag
    extra_where = (" AND " + " AND ".join(filters)) if filters else ""
    async with db.execute(
        f"""SELECT job_id, idx AS "index", url, created_at, pos > 0 AS in_content,
                  substr(md, max(1, pos - 80), 240) AS snippet
           FROM (
               SELECT r.job_id, r.idx, r.url, r.created_at, md, instr(lower(md), lower(:q)) AS pos
               FROM (
                   SELECT r.job_id, r.idx, r.url, r.created_at,
                          COALESCE(json_extract(r.summary, '$.markdown'), '') AS md
                   FROM results r
                   JOIN jobs j ON j.id = r.job_id
                   WHERE 1=1 {extra_where}
               ) r
           )
           WHERE pos > 0 OR instr(lower(COALESCE(url, '')), lower(:q)) > 0
           ORDER BY created_at DESC LIMIT :limit""",
        params,
    ) as cur:
        return [dict(row) for row in await cur.fetchall()]


async def list_extraction_sources(limit: int = 50) -> list[dict[str, Any]]:
    """Recent successful results suitable for instant offline extraction testing."""
    db = await get_db()
    async with db.execute(
        """SELECT r.job_id, r.idx AS "index", r.url, r.created_at, j.type AS job_type
           FROM results r
           JOIN jobs j ON j.id = r.job_id
           WHERE r.success = 1 AND r.url IS NOT NULL
           ORDER BY r.created_at DESC
           LIMIT ?""",
        (limit,),
    ) as cur:
        return [dict(row) for row in await cur.fetchall()]


def slim_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Lightweight view for job lists / streaming tables."""
    md = summary.get("markdown") or ""
    return {
        "index": summary.get("index"),
        "url": summary.get("url"),
        "success": summary.get("success"),
        "status_code": summary.get("status_code"),
        "error_message": summary.get("error_message"),
        "depth": summary.get("depth"),
        "score": summary.get("score"),
        "markdown_length": len(md),
        "artifacts": summary.get("artifacts", []),
    }


# ---------------------------------------------------------------------------
# Schemas library
# ---------------------------------------------------------------------------

async def create_schema(name: str, description: Optional[str], kind: str, payload: dict) -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        "INSERT INTO schemas (name, description, kind, payload, created_at, updated_at) VALUES (?,?,?,?,?,?)",
        (name, description, kind, json.dumps(payload), now, now),
    )
    await db.commit()
    return cur.lastrowid


async def list_schemas() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM schemas ORDER BY updated_at DESC") as cur:
        rows = await cur.fetchall()
    return [_schema_row(r) for r in rows]


async def get_schema(schema_id: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM schemas WHERE id = ?", (schema_id,)) as cur:
        row = await cur.fetchone()
    return _schema_row(row) if row else None


async def update_schema(schema_id: int, name: str, description: Optional[str], kind: str, payload: dict) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE schemas SET name=?, description=?, kind=?, payload=?, updated_at=? WHERE id=?",
        (name, description, kind, json.dumps(payload), time.time(), schema_id),
    )
    await db.commit()


async def delete_schema(schema_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM schemas WHERE id = ?", (schema_id,))
    await db.commit()


def _schema_row(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    d["payload"] = json.loads(d["payload"])
    return d


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

async def create_profile(name: str, description: Optional[str], config: dict) -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        "INSERT INTO profiles (name, description, config, created_at, updated_at) VALUES (?,?,?,?,?)",
        (name, description, json.dumps(config), now, now),
    )
    await db.commit()
    return cur.lastrowid


async def list_profiles() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM profiles ORDER BY updated_at DESC") as cur:
        rows = await cur.fetchall()
    return [_profile_row(r) for r in rows]


async def get_profile(profile_id: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)) as cur:
        row = await cur.fetchone()
    return _profile_row(row) if row else None


async def update_profile(profile_id: int, name: str, description: Optional[str], config: dict) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE profiles SET name=?, description=?, config=?, updated_at=? WHERE id=?",
        (name, description, json.dumps(config), time.time(), profile_id),
    )
    await db.commit()


async def delete_profile(profile_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
    await db.commit()


def _profile_row(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    d["config"] = json.loads(d["config"])
    return d


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

async def create_collection(name: str, description: Optional[str] = None, color: Optional[str] = "#3b82f6") -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        "INSERT INTO collections (name, description, color, created_at, updated_at) VALUES (?,?,?,?,?)",
        (name.strip(), description, color or "#3b82f6", now, now),
    )
    await db.commit()
    return cur.lastrowid


async def list_collections() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        """SELECT c.*, COUNT(j.id) AS job_count
           FROM collections c
           LEFT JOIN jobs j ON j.collection_id = c.id
           GROUP BY c.id
           ORDER BY c.name ASC"""
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def get_collection(collection_id: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        """SELECT c.*, COUNT(j.id) AS job_count
           FROM collections c
           LEFT JOIN jobs j ON j.collection_id = c.id
           WHERE c.id = ?
           GROUP BY c.id""",
        (collection_id,),
    ) as cur:
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_collection(
    collection_id: int, name: str, description: Optional[str] = None, color: Optional[str] = None
) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE collections SET name=?, description=?, color=COALESCE(?, color), updated_at=? WHERE id=?",
        (name.strip(), description, color, time.time(), collection_id),
    )
    await db.commit()


async def delete_collection(collection_id: int) -> None:
    db = await get_db()
    await db.execute("UPDATE jobs SET collection_id = NULL WHERE collection_id = ?", (collection_id,))
    await db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
    await db.commit()


async def get_results_for_jobs(job_ids: list[str], full: bool = True) -> list[dict[str, Any]]:
    if not job_ids:
        return []
    db = await get_db()
    placeholders = ",".join("?" for _ in job_ids)
    fields = "job_id, summary" if full else (
        "job_id, COALESCE(summary_slim, summary) AS summary, summary_slim IS NOT NULL AS is_slim"
    )
    async with db.execute(
        f"SELECT {fields} FROM results WHERE job_id IN ({placeholders}) ORDER BY created_at DESC, idx ASC",
        job_ids,
    ) as cur:
        rows = await cur.fetchall()
    out = []
    for row in rows:
        summary = json.loads(row["summary"])
        if not full and not row["is_slim"]:
            summary = slim_summary(summary)
        summary["job_id"] = row["job_id"]
        out.append(summary)
    return out


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------

async def create_schedule(
    *,
    name: str,
    job_type: str,
    payload: dict[str, Any],
    interval_minutes: Optional[int],
    cron_expr: Optional[str],
    enabled: bool,
    collection_id: Optional[int],
    tags: list[str],
    next_run_at: Optional[float],
) -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        """INSERT INTO schedules
           (name, job_type, payload, interval_minutes, cron_expr, enabled, collection_id, tags, next_run_at, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            name,
            job_type,
            json.dumps(payload),
            interval_minutes,
            cron_expr,
            1 if enabled else 0,
            collection_id,
            json.dumps(tags),
            next_run_at,
            now,
            now,
        ),
    )
    await db.commit()
    return cur.lastrowid


async def list_schedules() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM schedules ORDER BY created_at DESC") as cur:
        rows = await cur.fetchall()
    return [_schedule_row(r) for r in rows]


async def get_schedule(schedule_id: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)) as cur:
        row = await cur.fetchone()
    return _schedule_row(row) if row else None


async def update_schedule(schedule_id: int, **fields: Any) -> None:
    if not fields:
        return
    db = await get_db()
    serialized: dict[str, Any] = {}
    for k, v in fields.items():
        if k in ("payload", "tags") and not isinstance(v, str):
            serialized[k] = json.dumps(v)
        elif k in ("enabled", "last_changed") and isinstance(v, bool):
            serialized[k] = 1 if v else 0
        else:
            serialized[k] = v
    serialized["updated_at"] = time.time()
    cols = ", ".join(f"{k} = ?" for k in serialized)
    await db.execute(f"UPDATE schedules SET {cols} WHERE id = ?", (*serialized.values(), schedule_id))
    await db.commit()


async def delete_schedule(schedule_id: int) -> None:
    db = await get_db()
    await db.execute("UPDATE jobs SET schedule_id = NULL WHERE schedule_id = ?", (schedule_id,))
    await db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    await db.commit()


async def list_due_schedules(now: float) -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM schedules WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ?",
        (now,),
    ) as cur:
        rows = await cur.fetchall()
    return [_schedule_row(r) for r in rows]


def _schedule_row(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    d["payload"] = json.loads(d["payload"]) if d.get("payload") else {}
    d["tags"] = json.loads(d["tags"]) if d.get("tags") else []
    d["enabled"] = bool(d.get("enabled"))
    d["last_changed"] = bool(d.get("last_changed"))
    return d


# ---------------------------------------------------------------------------
# Webhooks & Deliveries
# ---------------------------------------------------------------------------

async def create_webhook(
    *,
    name: str,
    url: str,
    fmt: str,
    events: list[str],
    secret: Optional[str],
    enabled: bool,
) -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        """INSERT INTO webhooks (name, url, format, events, secret, enabled, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (name, url, fmt, json.dumps(events), secret or None, 1 if enabled else 0, now, now),
    )
    await db.commit()
    return cur.lastrowid


async def list_webhooks(include_secret: bool = False) -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM webhooks ORDER BY created_at DESC") as cur:
        rows = await cur.fetchall()
    return [_webhook_row(r, include_secret=include_secret) for r in rows]


async def get_webhook(webhook_id: int, include_secret: bool = False) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)) as cur:
        row = await cur.fetchone()
    return _webhook_row(row, include_secret=include_secret) if row else None


async def update_webhook(
    webhook_id: int,
    *,
    name: str,
    url: str,
    fmt: str,
    events: list[str],
    secret: Optional[str],
    enabled: bool,
) -> None:
    db = await get_db()
    if secret is not None and secret.startswith("********"):
        await db.execute(
            "UPDATE webhooks SET name=?, url=?, format=?, events=?, enabled=?, updated_at=? WHERE id=?",
            (name, url, fmt, json.dumps(events), 1 if enabled else 0, time.time(), webhook_id),
        )
    else:
        await db.execute(
            "UPDATE webhooks SET name=?, url=?, format=?, events=?, secret=?, enabled=?, updated_at=? WHERE id=?",
            (name, url, fmt, json.dumps(events), secret or None, 1 if enabled else 0, time.time(), webhook_id),
        )
    await db.commit()


async def delete_webhook(webhook_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM webhook_deliveries WHERE webhook_id = ?", (webhook_id,))
    await db.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
    await db.commit()


async def add_webhook_delivery(
    webhook_id: int,
    event: str,
    job_id: Optional[str],
    status_code: Optional[int],
    success: bool,
    error: Optional[str],
    payload_preview: Optional[str],
) -> int:
    db = await get_db()
    cur = await db.execute(
        """INSERT INTO webhook_deliveries
           (webhook_id, event, job_id, status_code, success, error, payload_preview, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (webhook_id, event, job_id, status_code, 1 if success else 0, error, payload_preview, time.time()),
    )
    await db.commit()
    return cur.lastrowid


async def list_webhook_deliveries(webhook_id: int, limit: int = 30) -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM webhook_deliveries WHERE webhook_id = ? ORDER BY created_at DESC LIMIT ?",
        (webhook_id, limit),
    ) as cur:
        rows = await cur.fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["success"] = bool(d["success"])
        out.append(d)
    return out


def _webhook_row(row: aiosqlite.Row, *, include_secret: bool = False) -> dict[str, Any]:
    d = dict(row)
    d["events"] = json.loads(d["events"]) if d.get("events") else []
    d["enabled"] = bool(d.get("enabled"))
    if not include_secret:
        sec = d.get("secret") or ""
        d["has_secret"] = bool(sec)
        d["secret"] = ("*" * 8 + sec[-4:]) if sec else ""
    return d


# ---------------------------------------------------------------------------
# Auth & Session Profiles
# ---------------------------------------------------------------------------

async def create_auth_profile(
    *,
    name: str,
    description: Optional[str],
    domain: Optional[str],
    headers: dict[str, str],
    cookies: list[dict[str, Any]],
    storage_state: Optional[dict[str, Any]],
) -> int:
    db = await get_db()
    now = time.time()
    cur = await db.execute(
        """INSERT INTO auth_profiles
           (name, description, domain, headers, cookies, storage_state, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (
            name,
            description,
            domain,
            json.dumps(headers or {}),
            json.dumps(cookies or []),
            json.dumps(storage_state) if storage_state is not None else None,
            now,
            now,
        ),
    )
    await db.commit()
    return cur.lastrowid


async def list_auth_profiles() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM auth_profiles ORDER BY updated_at DESC") as cur:
        rows = await cur.fetchall()
    return [_auth_profile_row(r) for r in rows]


async def get_auth_profile(profile_id: int) -> Optional[dict[str, Any]]:
    db = await get_db()
    async with db.execute("SELECT * FROM auth_profiles WHERE id = ?", (profile_id,)) as cur:
        row = await cur.fetchone()
    return _auth_profile_row(row) if row else None


async def update_auth_profile(
    profile_id: int,
    *,
    name: str,
    description: Optional[str],
    domain: Optional[str],
    headers: dict[str, str],
    cookies: list[dict[str, Any]],
    storage_state: Optional[dict[str, Any]],
) -> None:
    db = await get_db()
    await db.execute(
        """UPDATE auth_profiles
           SET name=?, description=?, domain=?, headers=?, cookies=?, storage_state=?, updated_at=?
           WHERE id=?""",
        (
            name,
            description,
            domain,
            json.dumps(headers or {}),
            json.dumps(cookies or []),
            json.dumps(storage_state) if storage_state is not None else None,
            time.time(),
            profile_id,
        ),
    )
    await db.commit()


async def delete_auth_profile(profile_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM auth_profiles WHERE id = ?", (profile_id,))
    await db.commit()


def _auth_profile_row(row: aiosqlite.Row) -> dict[str, Any]:
    d = dict(row)
    d["headers"] = json.loads(d["headers"]) if d.get("headers") else {}
    d["cookies"] = json.loads(d["cookies"]) if d.get("cookies") else []
    d["storage_state"] = json.loads(d["storage_state"]) if d.get("storage_state") else None
    return d


# ---------------------------------------------------------------------------
# API Keys
# ---------------------------------------------------------------------------

def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


async def create_api_key(name: str) -> dict[str, Any]:
    db = await get_db()
    raw = f"c4ai_{secrets.token_urlsafe(32)}"
    prefix = raw[:12]
    now = time.time()
    cur = await db.execute(
        "INSERT INTO api_keys (name, key_prefix, key_hash, created_at) VALUES (?,?,?,?)",
        (name.strip(), prefix, _hash_key(raw), now),
    )
    await db.commit()
    return {"id": cur.lastrowid, "name": name.strip(), "key_prefix": prefix, "key": raw, "created_at": now}


async def list_api_keys() -> list[dict[str, Any]]:
    db = await get_db()
    async with db.execute(
        "SELECT id, name, key_prefix, created_at, last_used_at FROM api_keys ORDER BY created_at DESC"
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def delete_api_key(key_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
    await db.commit()


async def verify_api_key(raw_key: str) -> bool:
    db = await get_db()
    h = _hash_key(raw_key)
    async with db.execute("SELECT id FROM api_keys WHERE key_hash = ?", (h,)) as cur:
        row = await cur.fetchone()
    if row is None:
        return False
    await db.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (time.time(), row["id"]))
    await db.commit()
    return True


async def count_api_keys() -> int:
    db = await get_db()
    async with db.execute("SELECT COUNT(*) AS n FROM api_keys") as cur:
        row = await cur.fetchone()
    return int(row["n"]) if row else 0


async def vacuum_db() -> None:
    db = await get_db()
    await db.execute("VACUUM")
