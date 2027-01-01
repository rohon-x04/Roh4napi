"""Byte-proxy for googlevideo URLs — the only way an off-box client can play them.

googlevideo signs the extracting host's IP into the URL (`ip` sits inside the signed
`sparams`), so a link resolved on this server plays ONLY from this server. Any other
network — a browser at home, a phone, another datacenter — gets HTTP 403. That is true
of every extraction path (Innertube and `yt-dlp -g` produce the same lock), so it can't
be fixed by changing extractor: the bytes have to leave from the IP that fetched them.

Redirecting stays the right call for same-box consumers (the Telegram bot), which pay
no bandwidth for it. This module is for everyone else.

`Range` is forwarded in both directions so players can seek and browsers can start
mid-file instead of pulling the whole thing.

This is the single proxy implementation — `main.py` routes delegate here. It used to
have a near-duplicate copy inline, which is how the two drifted apart (one had a
per-request client, the other a shared one; one decompressed while forwarding the
compressed length).
"""
import asyncio
import logging
import re
import time
from urllib.parse import parse_qs, urlparse
from typing import AsyncIterator, Optional

import httpx
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.responses import Response

from utils import metrics

logger = logging.getLogger("ytube_api.proxy")

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Only headers a media player actually needs; hop-by-hop ones must not be copied.
# `content-encoding` is included because we forward the body verbatim (aiter_raw) —
# dropping it while keeping the compressed bytes would corrupt the stream.
_PASS_THROUGH = (
    "content-type",
    "content-length",
    "content-range",
    "content-encoding",
    "accept-ranges",
    "content-disposition",
    "cache-control",
)

_CHUNK = 128 * 1024

# Read timeout is generous but finite: googlevideo throttles long transfers and a slow
# chunk is normal, but `read=None` (the old inline copy) meant a silently dead socket
# hung the player forever instead of erroring. Connect stays short so a dead CDN node
# fails fast.
_TIMEOUT = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=30.0)

# Media transfers are long-lived, so the pool needs room for concurrent viewers.
# Keepalive is small: per-session CDN hosts are rarely reused.
_LIMITS = httpx.Limits(max_connections=200, max_keepalive_connections=20, keepalive_expiry=30.0)

_client: Optional[httpx.AsyncClient] = None


def get_client() -> httpx.AsyncClient:
    """Lazily created shared client (built inside the running loop, not at import)."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=_TIMEOUT,
            follow_redirects=True,
            limits=_LIMITS,
            # HTTP/1.1 on purpose: googlevideo media is a single large body per
            # connection, so h2 multiplexing buys nothing and adds flow-control
            # stalls on big transfers.
            http2=False,
        )
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def _upstream_headers(range_header: Optional[str], user_agent: Optional[str]) -> dict:
    headers = {
        "user-agent": user_agent or _DEFAULT_UA,
        # We forward bytes verbatim and forward `content-length` verbatim with them,
        # so never let httpx negotiate a transfer encoding it would transparently
        # decode — the length would then describe the compressed body and the client
        # would see a truncated or hanging stream.
        "accept-encoding": "identity",
    }
    if range_header:
        headers["range"] = range_header
    return headers


# ── chunked fetch for googlevideo ────────────────────────────────────────────
# googlevideo answers 403 to an UNBOUNDED request ("GET" with no Range, or `bytes=N-`)
# on the Android/VR style URLs, exactly the shape a browser or <audio> tag sends first.
# yt-dlp (10 MB http_chunk_size) and the reference app (1 MiB ranges) both avoid it by
# asking for bounded byte ranges, so we do the same and stitch them into one response.
_GV_CHUNK = 1024 * 1024   # same as the reference app's RANGE_BYTES
_RANGE_RE = re.compile(r"^\s*bytes=(\d*)-(\d*)\s*$")
_CR_RE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)")


def _is_googlevideo(url: str) -> bool:
    try:
        host = urlparse(url).hostname or ""
    except Exception:
        return False
    return host.endswith(".googlevideo.com") or host == "googlevideo.com"


def _clen(url: str) -> Optional[int]:
    """Exact file length googlevideo embeds in the URL (`clen=`), if present."""
    try:
        return int(parse_qs(urlparse(url).query).get("clen", [""])[0])
    except Exception:
        return None


def _parse_client_range(header: Optional[str]) -> tuple[int, Optional[int], bool]:
    """(start, end_inclusive_or_None, client_sent_a_range). Suffix ranges (`bytes=-N`)
    are not supported upstream-side and are treated as 'whole file'."""
    if header:
        m = _RANGE_RE.match(header)
        if m and m.group(1) != "":
            return int(m.group(1)), (int(m.group(2)) if m.group(2) != "" else None), True
    return 0, None, False


async def _gv_get(http: httpx.AsyncClient, url: str, headers: dict, start: int, end: int) -> httpx.Response:
    h = {**headers, "range": f"bytes={start}-{end}"}
    return await http.send(http.build_request("GET", url, headers=h), stream=True)


async def _proxy_googlevideo_chunked(
    http: httpx.AsyncClient, target_url: str, range_header: Optional[str],
    user_agent: Optional[str], started: float,
) -> Optional[Response]:
    """Chunked path. Returns None when upstream does not honour ranges (caller then
    falls back to the plain single-request path)."""
    from utils.innertube import ua_for_url
    base = _upstream_headers(None, ua_for_url(target_url) or user_agent)
    start, req_end, has_range = _parse_client_range(range_header)

    clen = _clen(target_url)
    first_end = start + _GV_CHUNK - 1 if req_end is None else min(req_end, start + _GV_CHUNK - 1)
    if clen:  # never ask past EOF — googlevideo can refuse a range that overruns the file
        first_end = min(first_end, clen - 1)
    t0 = time.monotonic()
    try:
        first = await _gv_get(http, target_url, base, start, first_end)
    except Exception as e:
        metrics.record_upstream_connect(time.monotonic() - t0)
        metrics.record_stream_error("connect")
        logger.error(f"[STREAM_PROXY] Upstream connection error: {e}")
        return JSONResponse(status_code=502, content={
            "error": "Bad Gateway", "message": f"Failed to connect to stream source: {e}"})
    metrics.record_upstream_connect(time.monotonic() - t0)

    if first.status_code >= 400:
        status = first.status_code
        metrics.record_stream_error(status)
        logger.error(f"[STREAM_PROXY] upstream {status} on chunked fetch bytes={start}-{first_end} "
                     f"ua={base['user-agent'][:48]!r} (expired or IP-locked URL)")
        await _release(first)
        return JSONResponse(status_code=status, content={"error": f"Upstream returned HTTP {status}"})

    cr = _CR_RE.match(first.headers.get("content-range", ""))
    if first.status_code != 206 or not cr or cr.group(3) == "*":
        await _release(first)   # range not honoured -> plain path
        return None

    total = int(cr.group(3))
    if start >= total:
        await _release(first)
        return Response(status_code=416, headers={"content-range": f"bytes */{total}"})
    last = total - 1 if req_end is None else min(req_end, total - 1)
    length = last - start + 1

    headers = {"accept-ranges": "bytes", "content-length": str(length)}
    for h in ("content-type", "cache-control", "content-disposition"):
        if first.headers.get(h) is not None:
            headers[h] = first.headers[h]
    if has_range:
        headers["content-range"] = f"bytes {start}-{last}/{total}"
        status_code = 206
    else:
        status_code = 200

    async def body() -> AsyncIterator[bytes]:
        metrics.stream_started()
        resp, pos, ttfb = first, start, True
        try:
            while True:
                try:
                    async for chunk in resp.aiter_raw(_CHUNK):
                        if ttfb:
                            metrics.record_stream_ttfb(time.monotonic() - started)
                            ttfb = False
                        metrics.record_stream_bytes(len(chunk))
                        pos += len(chunk)
                        yield chunk
                finally:
                    await _release(resp)
                if pos > last:
                    return
                resp = await _gv_get(http, target_url, base, pos, min(last, pos + _GV_CHUNK - 1, (clen or last + 1) - 1))
                if resp.status_code != 206:
                    logger.error(f"[STREAM_PROXY] chunk bytes={pos}- got HTTP {resp.status_code}; truncating")
                    await _release(resp)
                    return
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception as err:
            metrics.record_stream_error("transfer")
            logger.debug(f"[STREAM_PROXY] Stream disconnected: {err}")
        finally:
            metrics.stream_finished()

    return StreamingResponse(body(), status_code=status_code, headers=headers,
                             background=BackgroundTask(_release, first))


async def proxy_stream(
    target_url: str,
    *,
    range_header: Optional[str] = None,
    user_agent: Optional[str] = None,
    client: Optional[httpx.AsyncClient] = None,
    started: Optional[float] = None,
) -> Response:
    """Stream `target_url` through this host.

    Always returns a `Response`, and its `status_code` mirrors the upstream one for
    error cases (403/404/410/...) so callers can react — `main.py` uses that to detect a
    revoked URL and re-extract. Connect failures become 502.

    `client` is injectable so tests can supply an `httpx.MockTransport` client.
    """
    started = time.monotonic() if started is None else started
    http = client or get_client()
    if _is_googlevideo(target_url):
        chunked = await _proxy_googlevideo_chunked(http, target_url, range_header, user_agent, started)
        if chunked is not None:
            return chunked
    # The URL is bound to the client that minted it; fetch with that client's UA.
    from utils.innertube import ua_for_url
    req_headers = _upstream_headers(range_header, ua_for_url(target_url) or user_agent)

    connect_started = time.monotonic()
    try:
        upstream_req = http.build_request("GET", target_url, headers=req_headers)
        upstream = await http.send(upstream_req, stream=True)
    except Exception as e:
        metrics.record_upstream_connect(time.monotonic() - connect_started)
        metrics.record_stream_error("connect")
        logger.error(f"[STREAM_PROXY] Upstream connection error: {e}")
        return JSONResponse(
            status_code=502,
            content={"error": "Bad Gateway", "message": f"Failed to connect to stream source: {e}"},
        )
    metrics.record_upstream_connect(time.monotonic() - connect_started)

    if upstream.status_code >= 400:
        status = upstream.status_code
        metrics.record_stream_error(status)
        logger.error(f"[STREAM_PROXY] upstream {status} (expired or IP-locked URL)")
        await _release(upstream)
        return JSONResponse(
            status_code=status,
            content={"error": f"Upstream returned HTTP {status}"},
        )

    resp_headers = {
        h: upstream.headers[h] for h in _PASS_THROUGH if upstream.headers.get(h) is not None
    }
    resp_headers.setdefault("accept-ranges", "bytes")

    released = False

    async def release_once() -> None:
        # Idempotent: called from the generator's `finally` on the normal path and from
        # the response's background task if the body is never iterated (client hangs up
        # between headers and first chunk). Without the second path that connection
        # would sit in the pool until GC finalized the generator.
        nonlocal released
        if released:
            return
        released = True
        await _release(upstream)

    async def body() -> AsyncIterator[bytes]:
        metrics.stream_started()
        first = True
        try:
            # aiter_raw, not aiter_bytes: bytes must match the `content-length` /
            # `content-range` we forwarded above.
            async for chunk in upstream.aiter_raw(_CHUNK):
                if first:
                    metrics.record_stream_ttfb(time.monotonic() - started)
                    first = False
                metrics.record_stream_bytes(len(chunk))
                yield chunk
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception as err:
            metrics.record_stream_error("transfer")
            logger.debug(f"[STREAM_PROXY] Stream disconnected: {err}")
        finally:
            metrics.stream_finished()
            await release_once()

    return StreamingResponse(
        body(),
        status_code=upstream.status_code,
        headers=resp_headers,
        background=BackgroundTask(release_once),
    )


async def _release(upstream: httpx.Response) -> None:
    try:
        await upstream.aclose()
    except Exception:
        pass
