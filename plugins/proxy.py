"""Roh4nAPI proxy-list plugin.

Serves the bundled public proxy snapshots. These proxies are untrusted and may
be offline or malicious. Country metadata is not present in the source lists.
"""
from __future__ import annotations

import asyncio
import ipaddress
import random
import re
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/proxy", tags=["Proxy API"])
DATA_DIR = Path(__file__).resolve().parent / "data"
KINDS = ("http", "socks4", "socks5")
LINE_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}:\d{1,5}$")


def _load(kind: str) -> list[str]:
    path = DATA_DIR / f"{kind}.txt"
    if not path.is_file():
        return []
    result: list[str] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        value = raw.strip()
        if not LINE_RE.fullmatch(value):
            continue
        host, port_text = value.rsplit(":", 1)
        try:
            ip = ipaddress.ip_address(host)
            port = int(port_text)
        except ValueError:
            continue
        if not ip.is_global or not 1 <= port <= 65535 or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _all() -> dict[str, list[str]]:
    return {kind: _load(kind) for kind in KINDS}


@router.get("/", summary="Proxy API information")
def proxy_info():
    data = _all()
    return {
        "service": "Roh4nAPI Proxy API",
        "types": {kind: len(items) for kind, items in data.items()},
        "endpoints": ["/proxy/list/{type}", "/proxy/random/{type}", "/proxy/stats", "/proxy/check/{type}/{proxy}"],
        "country_filter": "unavailable: source lists contain no country metadata",
        "warning": "Public proxies are untrusted; do not use them for sensitive traffic.",
    }


@router.get("/stats", summary="Proxy list counts")
def proxy_stats():
    data = _all()
    return {"counts": {kind: len(items) for kind, items in data.items()}, "total": sum(map(len, data.values()))}


@router.get("/list/{kind}", summary="Get a paginated proxy list")
def proxy_list(
    kind: Literal["http", "socks4", "socks5"],
    page: int = Query(1, ge=1),
    limit: int = Query(100, ge=1, le=500),
):
    items = _load(kind)
    start = (page - 1) * limit
    return {"type": kind, "page": page, "limit": limit, "total": len(items), "proxies": items[start:start + limit]}


@router.get("/random/{kind}", summary="Get a random proxy")
def random_proxy(kind: Literal["http", "socks4", "socks5"]):
    items = _load(kind)
    if not items:
        raise HTTPException(404, "No proxies available for this type")
    return {"type": kind, "proxy": random.choice(items)}


@router.get("/check/{kind}/{proxy:path}", summary="Check one bundled proxy")
async def check_proxy(
    kind: Literal["http", "socks4", "socks5"],
    proxy: str,
):
    """Check only an exact entry from our bundled lists (no arbitrary host scan)."""
    if proxy not in set(_load(kind)):
        raise HTTPException(404, "Proxy is not in the bundled list")
    host = proxy.rsplit(":", 1)[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise HTTPException(400, "Invalid proxy address")
    if not ip.is_global:
        raise HTTPException(400, "Non-public proxy addresses are not allowed")

    scheme = {"http": "http", "socks4": "socks4", "socks5": "socks5"}[kind]
    proxy_url = f"{scheme}://{proxy}"
    try:
        async with httpx.AsyncClient(proxy=proxy_url, timeout=3.0, follow_redirects=False) as client:
            response = await client.get("https://api.ipify.org")
        return {"type": kind, "proxy": proxy, "working": response.status_code == 200, "status_code": response.status_code, "exit_ip": response.text.strip()[:64] if response.status_code == 200 else None}
    except (httpx.HTTPError, ValueError) as exc:
        return {"type": kind, "proxy": proxy, "working": False, "error": type(exc).__name__}
