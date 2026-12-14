"""Lightweight in-process recurring crawl scheduler (intervals + 5-field cron)."""
from __future__ import annotations

import asyncio
import datetime as dt
import time
import traceback
from typing import Optional

from . import storage

_scheduler_task: Optional[asyncio.Task] = None
POLL_INTERVAL_SECONDS = 15


def _parse_cron_field(field: str, min_val: int, max_val: int) -> set[int]:
    """Parse one 5-field cron token (*, */n, a, a-b, a-b/n, comma-separated)."""
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError("Empty cron segment")
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ValueError("Cron step must be positive")
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            start, end = int(s_str), int(e_str)
        else:
            start = end = int(base)

        if start < min_val or end > max_val or start > end:
            raise ValueError(f"Cron value out of bounds ({min_val}-{max_val}): {part}")
        values.update(range(start, end + 1, step))
    if not values:
        raise ValueError(f"Invalid cron field: {field}")
    return values


def parse_cron(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError("Cron expression must have 5 space-separated fields: min hour dom month dow")
    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    # Cron dow: 0 or 7 = Sunday, 1 = Monday .. 6 = Saturday. Convert to Python weekday (Mon=0..Sun=6).
    raw_dows = _parse_cron_field(parts[4], 0, 7)
    dows = {(d - 1) % 7 for d in raw_dows}
    return minutes, hours, doms, months, dows


def compute_next_run(
    interval_minutes: Optional[int],
    cron_expr: Optional[str],
    *,
    after: Optional[float] = None,
) -> float:
    """Compute the next UTC epoch timestamp when a schedule should fire."""
    base_ts = after if after is not None else time.time()
    if cron_expr and cron_expr.strip():
        minutes, hours, doms, months, dows = parse_cron(cron_expr)
        cur = dt.datetime.fromtimestamp(base_ts, tz=dt.timezone.utc).replace(second=0, microsecond=0) + dt.timedelta(
            minutes=1
        )
        # Search up to 366 days ahead
        limit = cur + dt.timedelta(days=366)
        while cur <= limit:
            if cur.month not in months:
                # Jump to first day of next month
                year = cur.year + (1 if cur.month == 12 else 0)
                month = 1 if cur.month == 12 else cur.month + 1
                cur = cur.replace(year=year, month=month, day=1, hour=0, minute=0)
                continue
            if cur.day not in doms or cur.weekday() not in dows:
                cur = (cur + dt.timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if cur.hour not in hours:
                cur = (cur + dt.timedelta(hours=1)).replace(minute=0)
                continue
            if cur.minute not in minutes:
                cur += dt.timedelta(minutes=1)
                continue
            return cur.timestamp()
        raise ValueError("Cron expression has no matching time within the next year")

    if interval_minutes is not None and interval_minutes >= 1:
        return base_ts + interval_minutes * 60
    raise ValueError("Schedule requires either interval_minutes or cron_expr")


async def trigger_schedule(schedule_id: int, *, advance_next: bool = True) -> str:
    """Launch a job immediately for the given schedule and record its metadata."""
    from ..api.crawl import launch_crawl_job

    sched = await storage.get_schedule(schedule_id)
    if sched is None:
        raise KeyError("Schedule not found")

    now = time.time()
    job_id = await launch_crawl_job(
        sched["job_type"],
        sched["payload"],
        collection_id=sched.get("collection_id"),
        tags=sched.get("tags") or [],
        schedule_id=schedule_id,
    )
    updates: dict = {
        "last_run_at": now,
        "last_job_id": job_id,
        "last_status": "running",
        "run_count": (sched.get("run_count") or 0) + 1,
    }
    if advance_next and sched.get("enabled"):
        try:
            updates["next_run_at"] = compute_next_run(
                sched.get("interval_minutes"), sched.get("cron_expr"), after=now
            )
        except ValueError:
            updates["next_run_at"] = None
    await storage.update_schedule(schedule_id, **updates)
    return job_id


async def run_due_schedules() -> list[str]:
    """Check and launch any enabled schedules whose next_run_at <= now."""
    now = time.time()
    due = await storage.list_due_schedules(now)
    launched: list[str] = []
    for sched in due:
        try:
            job_id = await trigger_schedule(sched["id"], advance_next=True)
            launched.append(job_id)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            # Push next_run_at forward so a bad schedule doesn't tight-loop.
            try:
                nxt = compute_next_run(sched.get("interval_minutes"), sched.get("cron_expr"), after=now)
            except ValueError:
                nxt = None
            await storage.update_schedule(
                sched["id"],
                last_run_at=now,
                last_status=f"error: {exc}",
                next_run_at=nxt,
            )
    return launched


async def _loop() -> None:
    while True:
        try:
            await run_due_schedules()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


def start_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(_loop())


async def stop_scheduler() -> None:
    global _scheduler_task
    if _scheduler_task is not None and not _scheduler_task.done():
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass
    _scheduler_task = None
