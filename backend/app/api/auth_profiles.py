"""Named Auth & Session Profile CRUD + cookie/storage_state import parser."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from ..core import storage
from ..models.schemas import AuthProfileIn, CookieImportRequest

router = APIRouter()


def parse_imported_auth(
    content: str, fmt: str = "auto", default_domain: str | None = None
) -> dict[str, Any]:
    """Parse Playwright storage_state JSON, cookie JSON arrays, Netscape cookies.txt,
    or HTTP Cookie/Header lines into {cookies, headers, storage_state}."""
    text = content.strip()
    detected = fmt
    if detected == "auto":
        if text.startswith("{") or text.startswith("["):
            detected = "json"
        elif any(line.count("\t") >= 6 for line in text.splitlines() if line.strip() and not line.startswith("#")):
            detected = "netscape"
        else:
            detected = "header"

    if detected == "json":
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON: {exc}") from exc
        if isinstance(parsed, dict) and ("cookies" in parsed or "origins" in parsed):
            return {
                "cookies": parsed.get("cookies") if isinstance(parsed.get("cookies"), list) else [],
                "headers": {},
                "storage_state": parsed,
            }
        if isinstance(parsed, list):
            cookies = [c for c in parsed if isinstance(c, dict) and c.get("name")]
            return {"cookies": cookies, "headers": {}, "storage_state": None}
        if isinstance(parsed, dict):
            headers = {str(k): str(v) for k, v in parsed.items()}
            return {"cookies": [], "headers": headers, "storage_state": None}
        raise ValueError("JSON must be a Playwright storage_state object, cookie list, or header map")

    if detected == "netscape":
        cookies: list[dict[str, Any]] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
                continue
            http_only = False
            if line.startswith("#HttpOnly_"):
                http_only = True
                line = line[len("#HttpOnly_"):]
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, path, secure, expires, name, value = parts[:7]
            cookie: dict[str, Any] = {
                "name": name,
                "value": value,
                "domain": domain,
                "path": path or "/",
                "secure": secure.upper() == "TRUE",
                "httpOnly": http_only,
            }
            try:
                exp = int(expires)
                if exp > 0:
                    cookie["expires"] = exp
            except ValueError:
                pass
            cookies.append(cookie)
        if not cookies:
            raise ValueError("No valid Netscape cookie rows found")
        return {"cookies": cookies, "headers": {}, "storage_state": None}

    # Header / Cookie string format: either "Key: Value" lines or "k1=v1; k2=v2"
    headers: dict[str, str] = {}
    cookies = []
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) == 1 and ":" not in lines[0] and "=" in lines[0]:
        for pair in lines[0].split(";"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                cookie = {"name": k.strip(), "value": v.strip(), "path": "/"}
                if default_domain:
                    cookie["domain"] = default_domain
                cookies.append(cookie)
    else:
        for line in lines:
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            key, val = k.strip(), v.strip()
            if key.lower() == "cookie":
                for pair in val.split(";"):
                    if "=" in pair:
                        ck, cv = pair.split("=", 1)
                        cookie = {"name": ck.strip(), "value": cv.strip(), "path": "/"}
                        if default_domain:
                            cookie["domain"] = default_domain
                        cookies.append(cookie)
            else:
                headers[key] = val
    if not headers and not cookies:
        raise ValueError("Could not parse headers or cookies from input")
    return {"cookies": cookies, "headers": headers, "storage_state": None}


@router.get("/auth-profiles")
async def list_auth_profiles():
    return await storage.list_auth_profiles()


@router.post("/auth-profiles")
async def create_auth_profile(body: AuthProfileIn):
    pid = await storage.create_auth_profile(
        name=body.name.strip(),
        description=body.description,
        domain=body.domain,
        headers=body.headers,
        cookies=body.cookies,
        storage_state=body.storage_state,
    )
    return await storage.get_auth_profile(pid)


@router.get("/auth-profiles/{profile_id}")
async def get_auth_profile(profile_id: int):
    profile = await storage.get_auth_profile(profile_id)
    if profile is None:
        raise HTTPException(404, "Auth profile not found")
    return profile


@router.put("/auth-profiles/{profile_id}")
async def update_auth_profile(profile_id: int, body: AuthProfileIn):
    if await storage.get_auth_profile(profile_id) is None:
        raise HTTPException(404, "Auth profile not found")
    await storage.update_auth_profile(
        profile_id,
        name=body.name.strip(),
        description=body.description,
        domain=body.domain,
        headers=body.headers,
        cookies=body.cookies,
        storage_state=body.storage_state,
    )
    return await storage.get_auth_profile(profile_id)


@router.delete("/auth-profiles/{profile_id}")
async def delete_auth_profile(profile_id: int):
    await storage.delete_auth_profile(profile_id)
    return {"ok": True}


@router.post("/auth-profiles/import")
async def import_auth_data(body: CookieImportRequest):
    try:
        return parse_imported_auth(body.content, body.format, body.default_domain)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
