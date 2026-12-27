"""Offline reports across saved jobs. Never navigate links while auditing."""

import asyncio
import io
import re
from collections import defaultdict
from urllib.parse import urldefrag, urljoin

from bs4 import BeautifulSoup
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..core import storage
from ..core.automation import records
from ..core.duplicates import duplicate_groups, page_text
from ..core.settings import ARTIFACTS_DIR

router = APIRouter()


class Selection(BaseModel):
    jobs: list[str] = Field(min_length=1, max_length=20)


def audit(job_id, page, broken):
    url = page.get("url") or ""
    issues = []
    html = page.get("html")
    if not html and "page.html" in (page.get("artifacts") or []):
        path = ARTIFACTS_DIR / job_id / str(page["index"]) / "page.html"
        if path.is_file():
            html = path.read_text(errors="replace")
    if not page.get("success") or (page.get("status_code") or 0) >= 400:
        return ["Crawl failed · " + str(page.get("status_code") or "no response")], "", ""
    if not html:
        return ["HTML unavailable"], "", ""
    doc = BeautifulSoup(html, "html.parser")
    title = doc.title.get_text(strip=True) if doc.title else ""
    meta = doc.find("meta", attrs={"name": re.compile("^description$", re.IGNORECASE)})
    description = (meta.get("content") or "").strip() if meta else ""
    if not title:
        issues.append("Missing title")
    if not description:
        issues.append("Missing description")
    count = len(doc.find_all("h1"))
    if count != 1:
        issues.append(f"{count} H1 headings")
    level = 0
    for h in doc.find_all(re.compile("^h[1-6]$")):
        if int(h.name[1]) > level + 1:
            issues.append("Skipped heading level")
            break
        level = int(h.name[1])
    missing = len(doc.select("img:not([alt])"))
    if missing:
        issues.append(f"{missing} images missing alt attributes")
    targets = set()
    for a in doc.select("a[href]"):
        try:
            targets.add(urldefrag(urljoin(page.get("redirected_url") or url, a["href"]))[0])
        except ValueError:
            continue
    issues.extend(f"Broken link · {target}" for target in sorted(targets & broken))
    return issues, title, description


def report(inputs):
    pages, texts, rows = [], [], []
    meta = defaultdict(set)
    broken = {p.get("url") for _, results, _ in inputs for p in results if (p.get("status_code") or 0) >= 400}
    expected = set()
    empty = []
    for job, results, fields in inputs:
        expected.update(fields)
        for p in results:
            idx = len(pages)
            issues, title, description = audit(job["id"], p, broken)
            url = p.get("url") or ""
            for key, value in (("title", title), ("description", description)):
                if value:
                    meta[key, value.casefold()].add(url)
            pages.append(
                {
                    "job": job["id"],
                    "index": p["index"],
                    "url": url,
                    "title": title,
                    "description": description,
                    "issues": issues,
                }
            )
            texts.append(page_text(p))
            data = records(p)
            if not data and p.get("success"):
                empty.append(idx)
            rows.extend({"page": idx, "data": row} for row in data)
    for page in pages:
        for key in ("title", "description"):
            if len(meta[key, page[key].casefold()]) > 1:
                page["issues"].append("Duplicate " + key)
        page["score"] = (
            None
            if any(i.startswith(("HTML unavailable", "Crawl failed")) for i in page["issues"])
            else max(0, 100 - 10 * len(page["issues"]))
        )
    return {
        "pages": pages,
        "groups": duplicate_groups(texts),
        "rows": rows,
        "expected": sorted(expected),
        "empty": empty,
    }


@router.post("/insights")
async def insights(selection: Selection):
    inputs = []
    for job_id in dict.fromkeys(selection.jobs):
        job = await storage.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        extraction = job["payload"].get("config", {}).get("extraction") or {}
        schema = extraction.get("schema_json") or extraction.get("schema") or {}
        if extraction.get("schema_id"):
            saved = await storage.get_schema(extraction["schema_id"])
            schema = (saved or {}).get("payload") or {}
        fields = [
            f["name"]
            for f in schema.get("fields") or []
            if isinstance(f, dict) and isinstance(f.get("name"), str)
        ]
        inputs.append((job, await storage.get_results(job_id), fields))
    return await asyncio.to_thread(report, inputs)


class Sheet(BaseModel):
    columns: list[str] = Field(min_length=1, max_length=16384)
    rows: list[list[str]] = Field(max_length=1048575)


@router.post("/insights/excel")
def excel(sheet: Sheet):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    book = Workbook(write_only=True)
    tab = book.create_sheet("Dataset")

    def cell(value):
        item = WriteOnlyCell(tab, value=ILLEGAL_CHARACTERS_RE.sub("", value))
        item.data_type = "s"  # Crawled values, including formulas, are literal text.
        return item

    if any(len(row) != len(sheet.columns) or any(len(v) > 32767 for v in row) for row in sheet.rows):
        raise HTTPException(422, "Check row widths and Excel's 32,767-character limit per cell")
    tab.append([cell(v) for v in sheet.columns])
    for row in sheet.rows:
        tab.append([cell(v) for v in row])
    out = io.BytesIO()
    book.save(out)
    return Response(
        out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
