"""API key management endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from ..core import storage
from ..models.schemas import ApiKeyIn

router = APIRouter()


@router.get("/keys")
async def list_keys():
    return await storage.list_api_keys()


@router.post("/keys")
async def create_key(body: ApiKeyIn):
    return await storage.create_api_key(body.name)


@router.delete("/keys/{key_id}")
async def delete_key(key_id: int):
    await storage.delete_api_key(key_id)
    return {"ok": True}
