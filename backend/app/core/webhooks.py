"""Outbound webhook delivery (JSON, Slack, Discord) with optional HMAC-SHA256 signing."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Optional

import httpx

from . import storage


def format_webhook_payload(fmt: str, event: str, data: dict[str, Any]) -> dict[str, Any]:
    """Build the JSON body for generic JSON, Slack, or Discord webhooks."""
    job_id = data.get("job_id")
    job_type = data.get("job_type") or "crawl"
    status = data.get("status") or event
    url = data.get("url") or ""
    pages = data.get("completed_urls")
    error = data.get("error")
    changed = data.get("changed_urls") or []

    if data.get("rule"):
        url = f"{url} · {data['rule']}"
    if fmt == "slack":
        title = {
            "job.completed": f"Crawl completed ({job_type})",
            "job.failed": f"Crawl failed ({job_type})",
            "content.changed": f"Content change detected ({job_type})",
            "webhook.test": "Crawl4AI Studio — Test Notification",
        }.get(event, f"Crawl4AI Studio — {event}")
        lines = [f"*{title}*"]
        if job_id:
            lines.append(f"Job: `{job_id}` · Status: `{status}`")
        if url:
            lines.append(f"Target: {url}")
        if pages is not None:
            lines.append(f"Pages: {pages}")
        if changed:
            lines.append(f"Changed URLs ({len(changed)}): " + ", ".join(changed[:5]))
        if error:
            lines.append(f"Error: `{error}`")
        return {"text": "\n".join(lines)}

    if fmt == "discord":
        color = {
            "job.completed": 0x22C55E,
            "job.failed": 0xEF4444,
            "content.changed": 0xF59E0B,
            "webhook.test": 0x3B82F6,
        }.get(event, 0x3B82F6)
        fields = []
        if job_id:
            fields.append({"name": "Job", "value": f"`{job_id}`", "inline": True})
        if status:
            fields.append({"name": "Status", "value": str(status), "inline": True})
        if pages is not None:
            fields.append({"name": "Pages", "value": str(pages), "inline": True})
        if url:
            fields.append({"name": "Target", "value": url, "inline": False})
        if changed:
            fields.append({"name": "Changed URLs", "value": "\n".join(changed[:5]), "inline": False})
        if error:
            fields.append({"name": "Error", "value": str(error)[:500], "inline": False})
        return {
            "content": f"Crawl4AI Studio: `{event}`",
            "embeds": [{"title": event, "color": color, "fields": fields}],
        }

    return {
        "event": event,
        "timestamp": time.time(),
        "data": data,
    }


def sign_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def deliver_webhook(
    webhook: dict[str, Any],
    event: str,
    data: dict[str, Any],
    *,
    job_id: Optional[str] = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send a single webhook HTTP POST and log the delivery result."""
    payload = format_webhook_payload(webhook.get("format") or "json", event, data)
    raw_body = json.dumps(payload, default=str).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Crawl4AI-Studio-Webhook/1.0",
        "X-Crawl4AI-Event": event,
    }
    secret = webhook.get("secret")
    if secret:
        headers["X-Crawl4AI-Signature"] = sign_payload(secret, raw_body)

    status_code: Optional[int] = None
    success = False
    error_msg: Optional[str] = None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(webhook["url"], content=raw_body, headers=headers)
            status_code = resp.status_code
            success = 200 <= resp.status_code < 300
            if not success:
                error_msg = f"HTTP {resp.status_code}: {resp.text[:240]}"
    except Exception as exc:  # noqa: BLE001
        error_msg = str(exc)[:300]

    preview = raw_body.decode("utf-8", errors="replace")[:500]
    delivery_id = await storage.add_webhook_delivery(
        webhook["id"],
        event,
        job_id,
        status_code,
        success,
        error_msg,
        preview,
    )
    return {
        "id": delivery_id,
        "webhook_id": webhook["id"],
        "event": event,
        "status_code": status_code,
        "success": success,
        "error": error_msg,
    }


async def dispatch_event(event: str, data: dict[str, Any], *, job_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Send an event to every enabled webhook subscribed to it."""
    hooks = await storage.list_webhooks(include_secret=True)
    results = []
    for hook in hooks:
        if not hook.get("enabled"):
            continue
        if event not in (hook.get("events") or []):
            continue
        results.append(await deliver_webhook(hook, event, data, job_id=job_id))
    return results


async def on_job_finished(job_id: str, status: str, error: Optional[str] = None) -> None:
    """Job completion hook: detects changes, updates schedule status, and fires webhooks."""
    job = await storage.get_job(job_id)
    if job is None:
        return
    payload = job.get("payload") or {}
    target_url = payload.get("url") or payload.get("start_url") or (
        f"{len(payload.get('urls', []))} URLs" if isinstance(payload.get("urls"), list) else ""
    )
    base_data: dict[str, Any] = {
        "job_id": job_id,
        "job_type": job["type"],
        "status": status,
        "url": target_url,
        "completed_urls": job.get("completed_urls", 0),
        "total_urls": job.get("total_urls", 0),
        "error": error,
        "collection_id": job.get("collection_id"),
        "tags": job.get("tags", []),
    }

    event = "job.completed" if status == "completed" else "job.failed"
    await dispatch_event(event, base_data, job_id=job_id)

    # Check if any page's markdown changed relative to its previous crawl.
    changed_urls: list[str] = []
    if status == "completed":
        results = await storage.get_results(job_id, full=True)
        for item in results[:25]:
            idx = item.get("index", 0)
            prev = await storage.get_previous_result(job_id, idx)
            if prev is None:
                continue
            old_md = (prev["summary"].get("markdown") or "").strip()
            new_md = (item.get("markdown") or "").strip()
            if old_md != new_md and item.get("url"):
                changed_urls.append(item["url"])

    if job.get("schedule_id") is not None:
        schedule = await storage.get_schedule(job["schedule_id"])
        rule = schedule and schedule["payload"].get("alert")
        if rule and status == "completed":
            from .automation import matching_urls

            matches = await matching_urls(job, results, rule)
            if matches:
                await dispatch_event("rule.matched", {
                    **base_data, "changed_urls": matches,
                    "rule": f"{rule['kind']} · {rule['value']}",
                }, job_id=job_id)
        await storage.update_schedule(
            job["schedule_id"],
            last_status=status,
            last_changed=bool(changed_urls),
        )

    if changed_urls:
        await dispatch_event(
            "content.changed",
            {**base_data, "changed_urls": changed_urls},
            job_id=job_id,
        )
