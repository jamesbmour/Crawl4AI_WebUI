"""Recurring crawl schedule (monitor) endpoints."""
from __future__ import annotations

import time
from fastapi import APIRouter, HTTPException

from ..core import scheduler, storage
from ..models.schemas import AlertRule, ScheduleIn, Workflow
from pydantic import ValidationError

router = APIRouter()


def _validate_and_compute_next(body: ScheduleIn) -> float | None:
    try:
        if body.payload.get("alert"):
            rule = AlertRule.model_validate(body.payload["alert"])
            if not rule.value.strip():
                raise HTTPException(422, "Specify an alert value")
        if body.payload.get("workflow"):
            Workflow.model_validate(body.payload["workflow"])
            if body.job_type != "batch":
                raise HTTPException(422, "Workflows require batch mode")
    except ValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not body.enabled:
        if body.cron_expr and body.cron_expr.strip():
            try:
                scheduler.parse_cron(body.cron_expr)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        elif body.interval_minutes is None:
            raise HTTPException(422, "Provide either interval_minutes or cron_expr")
        return None
    try:
        return scheduler.compute_next_run(body.interval_minutes, body.cron_expr)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/schedules")
async def list_schedules():
    return await storage.list_schedules()


@router.post("/schedules")
async def create_schedule(body: ScheduleIn):
    next_run = _validate_and_compute_next(body)
    schedule_id = await storage.create_schedule(
        name=body.name.strip(),
        job_type=body.job_type,
        payload=body.payload,
        interval_minutes=body.interval_minutes,
        cron_expr=body.cron_expr.strip() if body.cron_expr else None,
        enabled=body.enabled,
        collection_id=body.collection_id,
        tags=body.tags,
        next_run_at=next_run,
    )
    return await storage.get_schedule(schedule_id)


@router.get("/schedules/{schedule_id}")
async def get_schedule(schedule_id: int):
    sched = await storage.get_schedule(schedule_id)
    if sched is None:
        raise HTTPException(404, "Schedule not found")
    return sched


@router.put("/schedules/{schedule_id}")
async def update_schedule(schedule_id: int, body: ScheduleIn):
    if await storage.get_schedule(schedule_id) is None:
        raise HTTPException(404, "Schedule not found")
    next_run = _validate_and_compute_next(body)
    await storage.update_schedule(
        schedule_id,
        name=body.name.strip(),
        job_type=body.job_type,
        payload=body.payload,
        interval_minutes=body.interval_minutes,
        cron_expr=body.cron_expr.strip() if body.cron_expr else None,
        enabled=body.enabled,
        collection_id=body.collection_id,
        tags=body.tags,
        next_run_at=next_run,
    )
    return await storage.get_schedule(schedule_id)


@router.post("/schedules/{schedule_id}/toggle")
async def toggle_schedule(schedule_id: int):
    sched = await storage.get_schedule(schedule_id)
    if sched is None:
        raise HTTPException(404, "Schedule not found")
    new_enabled = not sched["enabled"]
    next_run = None
    if new_enabled:
        try:
            next_run = scheduler.compute_next_run(
                sched.get("interval_minutes"), sched.get("cron_expr"), after=time.time()
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    await storage.update_schedule(schedule_id, enabled=new_enabled, next_run_at=next_run)
    return await storage.get_schedule(schedule_id)


@router.post("/schedules/{schedule_id}/run")
async def run_schedule_now(schedule_id: int):
    try:
        job_id = await scheduler.trigger_schedule(schedule_id, advance_next=True)
    except KeyError as exc:
        raise HTTPException(404, "Schedule not found") from exc
    return {"job_id": job_id}


@router.get("/schedules/{schedule_id}/runs")
async def list_schedule_runs(schedule_id: int, limit: int = 30):
    if await storage.get_schedule(schedule_id) is None:
        raise HTTPException(404, "Schedule not found")
    return await storage.list_jobs(limit=limit, schedule_id=schedule_id)


@router.delete("/schedules/{schedule_id}")
async def delete_schedule(schedule_id: int):
    await storage.delete_schedule(schedule_id)
    return {"ok": True}
