"""Webhook configuration, testing, and delivery history endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..core import storage, webhooks
from ..models.schemas import WebhookIn

router = APIRouter()


@router.get("/webhooks")
async def list_webhooks():
    return await storage.list_webhooks(include_secret=False)


@router.post("/webhooks")
async def create_webhook(body: WebhookIn):
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(422, "Webhook URL must start with http:// or https://")
    webhook_id = await storage.create_webhook(
        name=body.name.strip(),
        url=body.url.strip(),
        fmt=body.format,
        events=list(body.events),
        secret=body.secret,
        enabled=body.enabled,
    )
    return await storage.get_webhook(webhook_id, include_secret=False)


@router.put("/webhooks/{webhook_id}")
async def update_webhook(webhook_id: int, body: WebhookIn):
    if await storage.get_webhook(webhook_id) is None:
        raise HTTPException(404, "Webhook not found")
    if not body.url.startswith(("http://", "https://")):
        raise HTTPException(422, "Webhook URL must start with http:// or https://")
    await storage.update_webhook(
        webhook_id,
        name=body.name.strip(),
        url=body.url.strip(),
        fmt=body.format,
        events=list(body.events),
        secret=body.secret,
        enabled=body.enabled,
    )
    return await storage.get_webhook(webhook_id, include_secret=False)


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: int):
    await storage.delete_webhook(webhook_id)
    return {"ok": True}


@router.post("/webhooks/{webhook_id}/test")
async def test_webhook(webhook_id: int):
    hook = await storage.get_webhook(webhook_id, include_secret=True)
    if hook is None:
        raise HTTPException(404, "Webhook not found")
    return await webhooks.deliver_webhook(
        hook,
        "webhook.test",
        {
            "job_id": "test_job",
            "job_type": "scrape",
            "status": "completed",
            "url": "https://example.com",
            "completed_urls": 1,
            "message": "Test notification from Crawl4AI Studio",
        },
    )


@router.get("/webhooks/{webhook_id}/deliveries")
async def list_deliveries(webhook_id: int, limit: int = 30):
    if await storage.get_webhook(webhook_id) is None:
        raise HTTPException(404, "Webhook not found")
    return await storage.list_webhook_deliveries(webhook_id, limit=limit)
