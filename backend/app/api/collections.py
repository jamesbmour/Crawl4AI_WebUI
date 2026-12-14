"""Collections CRUD and whole-collection export."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..core import storage
from ..models.schemas import CollectionIn
from .jobs_api import _CSV_FIELDS, _EXPORT_TYPES, _csv_cell

router = APIRouter()


@router.get("/collections")
async def list_collections():
    return await storage.list_collections()


@router.post("/collections")
async def create_collection(body: CollectionIn):
    try:
        cid = await storage.create_collection(body.name, body.description, body.color)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"Collection '{body.name}' already exists") from exc
    return await storage.get_collection(cid)


@router.put("/collections/{collection_id}")
async def update_collection(collection_id: int, body: CollectionIn):
    if await storage.get_collection(collection_id) is None:
        raise HTTPException(404, "Collection not found")
    try:
        await storage.update_collection(collection_id, body.name, body.description, body.color)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, f"Collection '{body.name}' already exists") from exc
    return await storage.get_collection(collection_id)


@router.delete("/collections/{collection_id}")
async def delete_collection(collection_id: int):
    await storage.delete_collection(collection_id)
    return {"ok": True}


@router.get("/collections/{collection_id}/export.{fmt}")
async def export_collection(collection_id: int, fmt: Literal["md", "jsonl", "csv"]):
    col = await storage.get_collection(collection_id)
    if col is None:
        raise HTTPException(404, "Collection not found")
    col_jobs = await storage.list_jobs(limit=500, collection_id=collection_id)
    results = await storage.get_results_for_jobs([j["id"] for j in col_jobs], full=True)
    for r in results:
        r["title"] = (r.get("metadata") or {}).get("title")

    slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in col["name"]).strip("_") or f"collection_{collection_id}"
    if fmt == "md":
        body = "\n\n---\n\n".join(
            f"> Source: {r.get('url')} (job {r.get('job_id')})\n\n{r['markdown']}" for r in results if r.get("markdown")
        )
    elif fmt == "jsonl":
        keys = ("job_id", "url", "title", "success", "status_code", "depth", "score", "markdown", "extracted_content", "metadata")
        body = "".join(json.dumps({k: r.get(k) for k in keys}, default=str) + "\n" for r in results)
    else:
        fields = ["job_id", *_CSV_FIELDS]
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            r["markdown_length"] = len(r.get("markdown") or "")
            writer.writerow({k: _csv_cell(r.get(k)) for k in fields})
        body = out.getvalue()

    return Response(
        body,
        media_type=_EXPORT_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{slug}.{fmt}"'},
    )
