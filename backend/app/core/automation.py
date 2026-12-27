"""Scheduled discovery, record exports and per-monitor change rules."""

import asyncio
import json
import re
from decimal import Decimal
from urllib.parse import urlsplit

from ..models.schemas import SeedRequest
from . import storage
from .results import artifact_dir


async def discover(workflow):
    from ..api.seed import seed

    domain = urlsplit("//" + workflow.domain.removeprefix("https://").removeprefix("http://")).hostname
    if not domain:
        raise ValueError("Missing sitemap domain")
    found = await seed(
        SeedRequest(domains=[domain], pattern=workflow.pattern, max_urls=workflow.limit, force=True)
    )
    urls = {}
    for entries in found["results"].values():
        for entry in entries:
            url = entry.get("url")
            if url and urlsplit(url).scheme in ("http", "https") and urlsplit(url).hostname == domain:
                urls[url] = None
    if not urls:
        raise ValueError("No matching sitemap URLs on this domain")
    return list(urls)[: workflow.limit]


def records(page):
    data = page.get("extracted_content")
    if data is None:
        return []
    return [
        row if isinstance(row, dict) else {"value": row}
        for row in (data if isinstance(data, list) else [data])
    ]


async def export_records(job_id, workflow):
    pages = await storage.get_results(job_id)

    def write():
        count = 0
        path = artifact_dir(job_id, 0) / "workflow.jsonl"
        with path.open("w", encoding="utf-8") as out:
            for page in pages:
                for row in records(page):
                    encoded = json.dumps(row, ensure_ascii=False)
                    if workflow.contains.casefold() in encoded.casefold():
                        out.write(json.dumps({"url": page["url"], "record": row}, ensure_ascii=False) + "\n")
                        count += 1
        return count

    count = await asyncio.to_thread(write)
    await storage.update_job(job_id, extra=json.dumps({"exported_records": count}))


def matches_rule(old, new, rule):
    key = rule["value"].strip()
    if rule["kind"] in ("keyword", "stock"):

        def present(page):
            text = " ".join((page.get("markdown") or "").casefold().split())
            return key.casefold() in text

        return present(new) and not present(old)

    before, after = ([row.get(key) for row in records(p)] for p in (old, new))
    if rule["kind"] == "field":
        return before != after and any(v is not None for v in before + after)

    def price(value):
        match = re.fullmatch(r"\s*[$£€]?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*", str(value))
        return Decimal(match[1].replace(",", "") + "." + (match[2] or "0")) if match else None

    return any(
        a is not None and b is not None and b < a for a, b in zip(map(price, before), map(price, after))
    )


async def matching_urls(job, pages, rule):
    """Do not compare against ad-hoc scrapes or other monitors of the same URL."""
    db = await storage.get_db()
    matches = []
    for page in pages:
        if not page.get("success"):
            continue
        async with db.execute(
            """
            SELECT r.summary FROM results r JOIN jobs j ON r.job_id=j.id
            WHERE j.schedule_id=? AND j.status='completed' AND j.created_at<?
              AND r.success=1 AND r.url=? ORDER BY j.created_at DESC LIMIT 1
        """,
            (job["schedule_id"], job["created_at"], page["url"]),
        ) as cursor:
            previous = await cursor.fetchone()
        if previous and matches_rule(json.loads(previous["summary"]), page, rule):
            matches.append(page["url"])
    return matches
