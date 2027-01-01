"""Stream URL cache manager — backed by MongoDB (no Redis).

Flow:
  1. Check MongoDB stream cache
  2. Innertube fast path (~0.15s, anonymous)
  3. yt-dlp -g as fallback (no proxy, no cookies)
  4. Write result back to MongoDB cache
"""

import logging
import time
from urllib.parse import urlparse, parse_qs

from utils.innertube import resolve as innertube_resolve
from utils.ytdlp_runner import resolve_g
from utils.mongo_tools import cache_get_stream, cache_set_stream, cache_invalidate as _mongo_invalidate

__all__ = ["get_stream", "get_video_stream", "invalidate", "resolve_target_url"]

logger = logging.getLogger("pbx_yt.stream")


def _extract_ttl(stream_url: str) -> int:
    """Extract remaining TTL in seconds from YouTube stream URL's `expire` param."""
    try:
        q = parse_qs(urlparse(stream_url).query)
        expire = int(q.get("expire", [0])[0])
        remaining = expire - int(time.time())
        return max(remaining - 30, 60)  # 30s safety buffer, min 60s
    except Exception:
        return 3600  # default 1h


async def invalidate(url: str, prefix: str = "") -> None:
    """Invalidate a cached stream URL."""
    await _mongo_invalidate(url, prefix)


async def _resolve(url: str, kind: str, format_selector: str):
    """Innertube fast path first, yt-dlp as fallback."""
    stream_url = await innertube_resolve(url, kind)
    if stream_url:
        logger.info(f"[INNERTUBE] ✅ {kind} {url[:80]}")
        return stream_url
    return await resolve_g(url, format_selector, tag="YT-DLP")


async def resolve_target_url(url: str) -> tuple[str, bool]:
    """Resolve input URL / search query to a target URL.

    Returns (resolved_url, is_direct_stream).
    """
    try:
        from utils.platform_resolvers import detect_provider, resolve_to_playable_stream
        provider = detect_provider(url)
        if provider in ("apple_music", "amazon_music", "jiosaavn", "soundcloud", "spotify"):
            res = await resolve_to_playable_stream(url)
            if res.get("stream_url") and provider == "jiosaavn":
                return res["stream_url"], True
            if provider == "soundcloud":
                return url, False
            if res.get("stream_url") and (
                "youtube.com" in res["stream_url"] or "youtu.be" in res["stream_url"]
            ):
                return res["stream_url"], False
            search_query = res.get("search_query")
            if search_query:
                from utils.search_service import fetch_results
                search_res = await fetch_results(search_query, limit=1)
                results = search_res.get("main_results", [])
                if results and results[0].get("url"):
                    return results[0]["url"], False
                elif results and results[0].get("video_id"):
                    return f"https://www.youtube.com/watch?v={results[0]['video_id']}", False
                return f"ytsearch:{search_query}", False
    except Exception as e:
        logger.warning(f"[PLATFORM RESOLVE ERROR] {url[:80]}: {e}")
    return url, False


async def get_stream(url: str) -> str | None:
    """Get audio stream URL — from cache or freshly resolved."""
    prefix = "audio:"

    cached = await cache_get_stream(url, prefix)
    if cached:
        return cached

    target_url, is_direct = await resolve_target_url(url)
    stream_url = target_url if is_direct else await _resolve(
        target_url, "audio", "251/250/bestaudio[ext=m4a]/bestaudio"
    )

    if stream_url:
        ttl = _extract_ttl(stream_url)
        await cache_set_stream(url, stream_url, prefix, ttl_seconds=ttl)

    return stream_url


async def get_video_stream(url: str) -> str | None:
    """Get video stream URL — from cache or freshly resolved."""
    prefix = "video:"

    cached = await cache_get_stream(url, prefix)
    if cached:
        return cached

    target_url, is_direct = await resolve_target_url(url)
    stream_url = target_url if is_direct else await _resolve(
        target_url, "muxed", "22/18/best[ext=mp4]"
    )

    if stream_url:
        ttl = _extract_ttl(stream_url)
        await cache_set_stream(url, stream_url, prefix, ttl_seconds=ttl)

    return stream_url
