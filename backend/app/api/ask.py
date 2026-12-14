"""Q&A over crawled content using the configured LLM (via litellm), with
multi-job/collection relevance ranking, inline citations, and SSE streaming."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any, AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from ..core import storage
from ..core.crawler_pool import get_crawler
from ..core.settings import get_llm_config
from ..models.schemas import AskRequest

router = APIRouter()

MAX_CONTEXT_CHARS = 120_000
CHUNK_SIZE = 2400
CHUNK_OVERLAP = 250
_WORD_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)
_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "what", "when", "where",
    "which", "who", "how", "why", "are", "was", "were", "have", "has", "had",
    "not", "but", "you", "your", "about", "into", "over", "does", "did", "can",
}


def _tokenize(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text) if w.lower() not in _STOPWORDS]


def _chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if len(text) <= chunk_size:
        return [text] if text else []
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + chunk_size)
        if end < len(text):
            # Prefer breaking on paragraph or newline boundary
            br = text.rfind("\n\n", start + chunk_size // 2, end)
            if br == -1:
                br = text.rfind("\n", start + chunk_size // 2, end)
            if br > start:
                end = br
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def rank_chunks(
    docs: list[dict[str, Any]],
    question: str,
    *,
    top_k: int = 8,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> tuple[str, list[dict[str, Any]]]:
    """Split documents into chunks, score with BM25-like term overlap, and build cited context."""
    raw_chunks: list[dict[str, Any]] = []
    for doc in docs:
        md = doc.get("fit_markdown") or doc.get("markdown") or ""
        if not md.strip():
            continue
        for ctext in _chunk_text(md):
            tokens = _tokenize(ctext)
            raw_chunks.append(
                {
                    "job_id": doc.get("job_id"),
                    "index": doc.get("index", 0),
                    "url": doc.get("url") or "",
                    "title": (doc.get("metadata") or {}).get("title") or "",
                    "text": ctext,
                    "tokens": tokens,
                    "tf": Counter(tokens),
                }
            )

    if not raw_chunks:
        return "", []

    q_tokens = _tokenize(question)
    n_docs = len(raw_chunks)
    df: Counter[str] = Counter()
    for ch in raw_chunks:
        for tok in ch["tf"]:
            df[tok] += 1
    avg_len = sum(len(ch["tokens"]) for ch in raw_chunks) / max(1, n_docs)

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for order, ch in enumerate(raw_chunks):
        score = 0.0
        dl = len(ch["tokens"]) or 1
        for qt in q_tokens:
            freq = ch["tf"].get(qt, 0)
            if freq:
                idf = math.log(1 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
                score += idf * ((freq * 2.2) / (freq + 1.2 * (1 - 0.75 + 0.75 * dl / max(1.0, avg_len))))
            if qt in (ch["url"].lower() + " " + ch["title"].lower()):
                score += 1.5
        scored.append((score, -order, ch))

    # If no keyword overlapped (e.g. "summarize this"), preserve original order.
    if any(s[0] > 0 for s in scored):
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    selected = [item[2] for item in scored[:top_k]]
    sources: list[dict[str, Any]] = []
    parts: list[str] = []
    total_len = 0

    for num, ch in enumerate(selected, start=1):
        header = f"[{num}] {ch['title'] + ' — ' if ch['title'] else ''}{ch['url']}"
        block = f"### {header}\n{ch['text']}"
        if total_len + len(block) > max_chars and parts:
            break
        parts.append(block)
        total_len += len(block)
        sources.append(
            {
                "num": num,
                "job_id": ch["job_id"],
                "index": ch["index"],
                "url": ch["url"],
                "title": ch["title"] or ch["url"],
                "snippet": ch["text"][:220].replace("\n", " "),
            }
        )

    return "\n\n".join(parts), sources


async def _load_docs(req: AskRequest) -> tuple[list[dict[str, Any]], str]:
    job_ids: list[str] = []
    if req.job_id:
        job_ids.append(req.job_id)
    for jid in req.job_ids:
        if jid and jid not in job_ids:
            job_ids.append(jid)

    if req.collection_id is not None:
        col = await storage.get_collection(req.collection_id)
        if col is None:
            raise HTTPException(404, "Collection not found")
        col_jobs = await storage.list_jobs(limit=200, collection_id=req.collection_id)
        for j in col_jobs:
            if j["id"] not in job_ids:
                job_ids.append(j["id"])
        docs = await storage.get_results_for_jobs(job_ids, full=True)
        return docs, f"collection '{col['name']}' ({len(job_ids)} jobs)"

    if job_ids:
        docs = await storage.get_results_for_jobs(job_ids, full=True)
        label = f"job {job_ids[0]}" if len(job_ids) == 1 else f"{len(job_ids)} jobs"
        return docs, label

    if req.url:
        from crawl4ai import CacheMode, CrawlerRunConfig

        crawler = await get_crawler()
        result = await crawler.arun(
            req.url, config=CrawlerRunConfig(cache_mode=CacheMode.ENABLED, verbose=False)
        )
        if not result.success:
            raise HTTPException(502, f"Failed to fetch {req.url}: {result.error_message}")
        md = result.markdown.raw_markdown if result.markdown else ""
        return (
            [{"job_id": None, "index": 0, "url": req.url, "markdown": md, "metadata": getattr(result, "metadata", None)}],
            req.url,
        )

    return [], ""


def _build_messages(req: AskRequest, context: str, source_label: str) -> list[dict[str, str]]:
    system = (
        "You are a helpful assistant answering questions about crawled web page content. "
        "Use ONLY the provided numbered source excerpts to answer. If the answer is not in the "
        "sources, say so clearly. Cite supporting sources inline using bracketed numbers like [1] or [2].\n\n"
        f"=== SOURCES ({source_label}) ===\n{context[:MAX_CONTEXT_CHARS]}"
    )
    messages = [{"role": "system", "content": system}]
    for turn in req.history[-10:]:
        role = turn.get("role")
        content = turn.get("content")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": req.question})
    return messages


def _litellm_kwargs(llm: Any, messages: list[dict[str, str]], *, stream: bool = False) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"model": llm.provider, "messages": messages, "stream": stream}
    if llm.api_token:
        kwargs["api_key"] = llm.api_token
    if llm.base_url:
        kwargs["base_url"] = llm.base_url
    return kwargs


@router.post("/ask")
async def ask(req: AskRequest):
    llm = get_llm_config()
    if llm is None:
        raise HTTPException(422, "Ask requires an LLM provider — configure one in Settings")

    docs, source_label = await _load_docs(req)
    context, sources = rank_chunks(docs, req.question, top_k=req.top_k)
    if not context:
        raise HTTPException(422, "No content found — provide a job_id, job_ids, collection_id, or url")

    messages = _build_messages(req, context, source_label)
    try:
        import litellm

        response = await litellm.acompletion(**_litellm_kwargs(llm, messages, stream=False))
        answer = response.choices[0].message.content
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"LLM call failed: {exc}") from exc

    return {"answer": answer, "source": source_label, "sources": sources}


@router.post("/ask/stream")
async def ask_stream(req: AskRequest):
    """Stream Ask responses as Server-Sent Events with citation metadata first."""
    llm = get_llm_config()
    if llm is None:
        raise HTTPException(422, "Ask requires an LLM provider — configure one in Settings")

    docs, source_label = await _load_docs(req)
    context, sources = rank_chunks(docs, req.question, top_k=req.top_k)
    if not context:
        raise HTTPException(422, "No content found — provide a job_id, job_ids, collection_id, or url")

    messages = _build_messages(req, context, source_label)

    async def event_stream() -> AsyncIterator[str]:
        yield f"data: {json.dumps({'type': 'sources', 'source': source_label, 'sources': sources})}\n\n"
        try:
            import litellm

            stream_resp = await litellm.acompletion(**_litellm_kwargs(llm, messages, stream=True))
            async for chunk in stream_resp:
                delta = ""
                choices = getattr(chunk, "choices", None) or []
                if choices:
                    d = getattr(choices[0], "delta", None)
                    delta = (getattr(d, "content", None) or "") if d is not None else ""
                if delta:
                    yield f"data: {json.dumps({'type': 'delta', 'content': delta})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except Exception as exc:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
