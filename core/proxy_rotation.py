"""Plugin-scoped outbound proxy failover for permitted network resilience.

Failover is attempted only for transport/connectivity errors. HTTP responses,
including 403 and 429, are returned unchanged; this module never rotates to
evade a destination's access controls or rate limits. Configure only proxies
you own or are explicitly authorized to use.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class PluginProxyConfig:
    enabled: bool
    proxies: tuple[str, ...]
    timeout: float = 15.0


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def load_plugin_proxy_config(plugin: str) -> PluginProxyConfig:
    """Read an isolated config namespace, e.g. YOUTUBE_PROXY_URLS."""
    key = "".join(ch if ch.isalnum() else "_" for ch in plugin.upper())
    enabled = _truthy(os.getenv(f"{key}_PROXY_ENABLED", "false"))
    proxies = tuple(
        item.strip() for item in os.getenv(f"{key}_PROXY_URLS", "").split(",")
        if item.strip()
    )
    try:
        timeout = max(1.0, min(120.0, float(os.getenv(f"{key}_PROXY_TIMEOUT", "15"))))
    except ValueError:
        timeout = 15.0
    return PluginProxyConfig(enabled=enabled and bool(proxies), proxies=proxies, timeout=timeout)


async def request_with_failover(
    plugin: str, method: str, url: str, *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json: Any = None, data: Any = None,
    timeout: float | None = None,
) -> httpx.Response:
    """Send a request with plugin-local proxy failover on transport errors only."""
    cfg = load_plugin_proxy_config(plugin)
    attempts: tuple[str | None, ...] = cfg.proxies if cfg.enabled else (None,)
    last_error: httpx.TransportError | None = None
    for proxy in attempts:
        try:
            async with httpx.AsyncClient(
                proxy=proxy, timeout=timeout or cfg.timeout, follow_redirects=False
            ) as client:
                # Do not retry based on status codes. In particular, 403/429 are
                # access/rate-limit decisions and must be respected.
                return await client.request(
                    method, url, headers=headers, params=params,
                    json=json, data=data,
                )
        except httpx.TransportError as exc:
            last_error = exc
    assert last_error is not None
    raise last_error
