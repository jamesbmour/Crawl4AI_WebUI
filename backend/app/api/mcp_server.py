"""Built-in Model Context Protocol (MCP) JSON-RPC 2.0 server over HTTP (/mcp).

Exposes Crawl4AI Studio's scraping, deep crawling, extraction, search, and job
library directly to AI agents (Claude Desktop, Cursor, Antigravity, etc.).
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..core import jobs, storage
from ..models.schemas import ExtractionOptions, ExtractionTestRequest
from .crawl import launch_crawl_job
from .extraction import test_extraction

router = APIRouter()

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "crawl4ai-studio", "version": "1.0.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "scrape_url",
        "description": "Start a single-page crawl job for a URL and return its job_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Web URL to scrape"},
                "css_selector": {"type": "string", "description": "Optional CSS selector to scope extraction"},
                "screenshot": {"type": "boolean", "description": "Capture a screenshot artifact"},
                "collection_id": {"type": "integer", "description": "Optional collection ID"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Optional tags"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "start_deep_crawl",
        "description": "Start a recursive deep crawl job from a start URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Starting URL"},
                "strategy": {"type": "string", "enum": ["bfs", "dfs", "best_first"], "default": "bfs"},
                "max_depth": {"type": "integer", "default": 2},
                "max_pages": {"type": "integer", "default": 20},
                "include_external": {"type": "boolean", "default": False},
            },
            "required": ["url"],
        },
    },
    {
        "name": "search_crawls",
        "description": "Full-text search across all stored crawled pages.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (min 2 characters)"},
                "limit": {"type": "integer", "default": 20},
                "collection_id": {"type": "integer"},
                "tag": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "list_jobs",
        "description": "List recent crawl jobs with status, type, tags, and URL counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 25},
                "collection_id": {"type": "integer"},
                "tag": {"type": "string"},
            },
        },
    },
    {
        "name": "get_job_results",
        "description": "Fetch results (including markdown) for a specific crawl job.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "full": {"type": "boolean", "default": True},
                "max_chars": {"type": "integer", "default": 20000},
            },
            "required": ["job_id"],
        },
    },
    {
        "name": "list_schemas",
        "description": "List saved CSS, XPath, Regex, and LLM extraction schemas.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "run_extraction_test",
        "description": "Run a CSS, XPath, or Regex extraction schema against a stored crawl result's HTML.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string"},
                "result_index": {"type": "integer", "default": 0},
                "type": {"type": "string", "enum": ["css", "xpath", "regex"], "default": "css"},
                "schema_id": {"type": "integer"},
                "schema": {"type": "object"},
                "regex_builtin": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["job_id"],
        },
    },
]


async def _call_tool(name: str, args: dict[str, Any]) -> Any:
    if name == "scrape_url":
        config: dict[str, Any] = {}
        if args.get("css_selector"):
            config["content"] = {"css_selector": args["css_selector"]}
        if args.get("screenshot"):
            config["capture"] = {"screenshot": True}
        job_id = await launch_crawl_job(
            "scrape",
            {
                "url": args["url"],
                "config": config,
                "collection_id": args.get("collection_id"),
                "tags": args.get("tags") or [],
            },
        )
        return {"job_id": job_id, "status": "started"}

    if name == "start_deep_crawl":
        job_id = await launch_crawl_job(
            "deep",
            {
                "url": args["url"],
                "strategy": args.get("strategy", "bfs"),
                "max_depth": args.get("max_depth", 2),
                "max_pages": args.get("max_pages", 20),
                "include_external": bool(args.get("include_external", False)),
            },
        )
        return {"job_id": job_id, "status": "started"}

    if name == "search_crawls":
        q = str(args.get("query") or "").strip()
        if len(q) < 2:
            raise ValueError("query must be at least 2 characters")
        return await storage.search_results(
            q,
            limit=int(args.get("limit", 20)),
            collection_id=args.get("collection_id"),
            tag=args.get("tag"),
        )

    if name == "list_jobs":
        rows = await storage.list_jobs(
            limit=int(args.get("limit", 25)),
            collection_id=args.get("collection_id"),
            tag=args.get("tag"),
        )
        for row in rows:
            row["running"] = jobs.is_running(row["id"])
        return rows

    if name == "get_job_results":
        job_id = str(args["job_id"])
        job = await storage.get_job(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found")
        full = bool(args.get("full", True))
        max_chars = int(args.get("max_chars", 20000))
        results = await storage.get_results(job_id, full=full)
        if full:
            for r in results:
                if r.get("markdown") and len(r["markdown"]) > max_chars:
                    r["markdown"] = r["markdown"][:max_chars] + "\n…[truncated]"
                r.pop("html", None)
                r.pop("cleaned_html", None)
        return {"job": job, "results": results}

    if name == "list_schemas":
        return await storage.list_schemas()

    if name == "run_extraction_test":
        ext = ExtractionOptions.model_validate(
            {
                "type": args.get("type", "css"),
                "schema_id": args.get("schema_id"),
                "schema": args.get("schema"),
                "regex_builtin": args.get("regex_builtin"),
            }
        )
        req = ExtractionTestRequest(
            extraction=ext,
            job_id=args["job_id"],
            result_index=int(args.get("result_index", 0)),
        )
        return await test_extraction(req)

    raise KeyError(f"Unknown tool: {name}")


def _rpc_ok(req_id: Any, result: Any) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _rpc_err(req_id: Any, code: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


@router.get("/mcp")
async def mcp_info():
    """Discovery metadata for the built-in Crawl4AI Studio MCP server."""
    return {
        "protocolVersion": PROTOCOL_VERSION,
        "serverInfo": SERVER_INFO,
        "transport": "streamable-http-jsonrpc",
        "tools": [t["name"] for t in TOOLS],
    }


@router.post("/mcp")
async def mcp_rpc(request: Request):
    """JSON-RPC 2.0 MCP endpoint (initialize, tools/list, tools/call, resources/list, resources/read)."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return _rpc_err(None, -32700, "Parse error")

    req_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    if method == "initialize":
        return _rpc_ok(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        )

    if method in ("notifications/initialized", "initialized"):
        return JSONResponse(status_code=202, content={"ok": True})

    if method == "ping":
        return _rpc_ok(req_id, {})

    if method == "tools/list":
        return _rpc_ok(req_id, {"tools": TOOLS})

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}
        if not tool_name:
            return _rpc_err(req_id, -32602, "Missing tool name")
        try:
            data = await _call_tool(tool_name, arguments)
            return _rpc_ok(
                req_id,
                {"content": [{"type": "text", "text": json.dumps(data, indent=2, default=str)}], "isError": False},
            )
        except KeyError as exc:
            return _rpc_err(req_id, -32601, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _rpc_ok(
                req_id,
                {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
            )

    if method == "resources/list":
        recent = await storage.list_jobs(limit=20)
        resources = [
            {
                "uri": f"crawl4ai://jobs/{j['id']}",
                "name": f"{j['type']} job {j['id']} ({j['status']})",
                "mimeType": "application/json",
            }
            for j in recent
        ]
        return _rpc_ok(req_id, {"resources": resources})

    if method == "resources/read":
        uri = str(params.get("uri") or "")
        if not uri.startswith("crawl4ai://jobs/"):
            return _rpc_err(req_id, -32602, f"Unsupported resource URI: {uri}")
        job_id = uri.removeprefix("crawl4ai://jobs/").strip("/")
        job = await storage.get_job(job_id)
        if job is None:
            return _rpc_err(req_id, -32002, f"Job {job_id} not found")
        results = await storage.get_results(job_id, full=False)
        return _rpc_ok(
            req_id,
            {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "application/json",
                        "text": json.dumps({"job": job, "results": results}, indent=2, default=str),
                    }
                ]
            },
        )

    return _rpc_err(req_id, -32601, f"Method not found: {method}")
