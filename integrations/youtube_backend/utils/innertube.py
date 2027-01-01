"""Cookie-less Innertube resolver — the primary stream resolver; yt-dlp is the fallback.

No cookies, no login, no account. Everything here is anonymous.

How it works (ported from the way the reference Android app resolves streams):

  * CLIENT LADDER — a data table of anonymous Innertube clients, tried in order.
    The first ones (ANDROID_VR, VISIONOS, WEB_EMBEDDED) return plain, UNciphered
    googlevideo URLs and need neither a PO token nor a JS runtime. The classic
    ANDROID client is demoted to the very end: YouTube now answers it with
    "Sign in to confirm you're not a bot" from datacenter IPs.
  * VISITOR DATA — one anonymous visitor id is bootstrapped from
    https://www.youtube.com/sw.js_data and sent on every request (context +
    X-Goog-Visitor-Id), exactly like a real first-run app. Without it a datacenter
    IP is far more likely to be bot-flagged.
  * PER-CLIENT IDENTITY — every client sends its OWN User-Agent / X-YouTube-Client-*
    headers (the old code sent the Android UA for every client).
  * STREAM PROBE — a picked URL is verified with a 2-byte ranged GET using the
    client's own UA. A 403 means "this client is blocked from this IP": the next
    client is tried instead of handing a dead URL to the caller.
  * CLIENT HEALTH — clients that keep failing (HTTP errors, bot wall, 403 media)
    are put on an exponential cool-down so a blocked client costs nothing for a while.
    If *every* client is cooling down they are all tried anyway — never a dead end.

Deliberately NOT handled here, left to the yt-dlp fallback:
  * age-gated / members-only videos — need a logged-in session
  * ciphered or SABR-only responses — need a JS runtime

Anything this module cannot resolve returns None and the caller falls back, so a
YouTube-side change degrades to the old path instead of breaking the endpoint.

Tunables (env): INNERTUBE_VERIFY=0 disables the stream probe;
INNERTUBE_CLIENTS=android_vr,visionos,... overrides the ladder order.
"""
import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse
from typing import AsyncIterator

import httpx
import orjson

logger = logging.getLogger("ytube_api.innertube")

# Public, non-secret Innertube key (shipped in youtube.com's own JS).
_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
_URL = f"https://youtubei.googleapis.com/youtubei/v1/player?key={_KEY}"
_VISITOR_URL = "https://www.youtube.com/sw.js_data"

_ID_RE = re.compile(r"(?:v=|/shorts/|youtu\.be/|/embed/|/v/|/live/)([A-Za-z0-9_-]{11})")
_BARE_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")

# One shared client for the lifetime of the process (matches search_service).
_client = httpx.AsyncClient(http2=True, timeout=8)

_WEB_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
_EMBED_REFERER = "https://www.reddit.com/"  # embedder the reference app uses for embedded clients
_VERIFY = os.environ.get("INNERTUBE_VERIFY", "1").strip().lower() not in ("0", "false", "no")


@dataclass(frozen=True)
class _Client:
    """One anonymous Innertube client identity."""
    key: str
    name: str            # context.client.clientName
    version: str         # context.client.clientVersion
    client_id: str       # X-YouTube-Client-Name
    ua: str              # HTTP User-Agent (player call AND the media fetch)
    os_name: str | None = None
    os_version: str | None = None
    make: str | None = None
    model: str | None = None
    sdk: int | None = None
    platform: str | None = None
    web_origin: str | None = None  # set for browser-like clients: Origin/Referer
    embedded: bool = False         # needs context.thirdParty.embedUrl

    def context(self, visitor: str | None) -> dict:
        c = {"clientName": self.name, "clientVersion": self.version,
             "hl": "en", "gl": "US"}
        for k, v in (("osName", self.os_name), ("osVersion", self.os_version),
                     ("deviceMake", self.make), ("deviceModel", self.model),
                     ("androidSdkVersion", self.sdk), ("platform", self.platform),
                     ("visitorData", visitor)):
            if v is not None:
                c[k] = v
        return {"client": c, **({"thirdParty": {"embedUrl": _EMBED_REFERER}} if self.embedded else {})}

    def headers(self, visitor: str | None) -> dict:
        h = {"Content-Type": "application/json", "User-Agent": self.ua,
             "X-Goog-Api-Format-Version": "1",
             "X-YouTube-Client-Name": self.client_id,
             "X-YouTube-Client-Version": self.version}
        origin = self.web_origin
        if origin:
            h["Origin"] = origin
            h["X-Origin"] = origin
            h["Referer"] = _EMBED_REFERER if self.embedded else origin + "/"
        if visitor:
            h["X-Goog-Visitor-Id"] = visitor
        return h

    def media_headers(self) -> dict:
        """Headers a media fetch of this client's URLs should carry (UA must match)."""
        h = {"User-Agent": self.ua}
        if self.web_origin:
            h["Origin"] = self.web_origin
            h["Referer"] = self.web_origin + "/"
        return h


_VR_QUEST3_UA = ("com.google.android.apps.youtube.vr.oculus/{v} (Linux; U; Android 12; en_US; "
                 "Quest 3; Build/SQ3A.220605.009.A1; Cronet/{c})")

# Ordered. Values are copied from the reference app's client catalog. A stale
# clientVersion is the #1 silent breaker — refresh them if every client starts failing.
_CATALOG: dict[str, _Client] = {c.key: c for c in (
    _Client("android_vr", "ANDROID_VR", "1.65.10", "28",
            "com.google.android.apps.youtube.vr.oculus/1.65.10 "
            "(Linux; U; Android 12L; eureka-user Build/SQ3A.220605.009.A1) gzip",
            os_name="Android", os_version="12L", make="Oculus", model="Quest 3", sdk=32),
    _Client("visionos", "VISIONOS", "0.1", "101",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.5 Safari/605.1.15",
            os_name="VISION_OS", os_version="1.3", make="Apple",
            model="RealityDevice14,1", platform="MOBILE"),
    _Client("web_embedded", "WEB_EMBEDDED_PLAYER", "2.20260708.00.00", "56", _WEB_UA,
            web_origin="https://www.youtube.com", embedded=True),
    _Client("android_vr_161", "ANDROID_VR", "1.61.48", "28",
            _VR_QUEST3_UA.format(v="1.61.48", c="132.0.6808.3"),
            os_name="Android", os_version="12", make="Oculus", model="Quest 3", sdk=32),
    _Client("android_vr_143", "ANDROID_VR", "1.43.32", "28",
            _VR_QUEST3_UA.format(v="1.43.32", c="107.0.5284.2"),
            os_name="Android", os_version="12", make="Oculus", model="Quest 3", sdk=32),
    # Legacy. Marked BROKEN in the reference app; kept only as a last resort.
    _Client("android", "ANDROID", "20.10.38", "3",
            "com.google.android.youtube/20.10.38 (Linux; U; Android 11) gzip",
            os_name="Android", os_version="11", sdk=30),
)}
_DEFAULT_ORDER = ("android_vr", "visionos", "web_embedded", "android_vr_161", "android_vr_143", "android")


def _ladder() -> list[_Client]:
    raw = os.environ.get("INNERTUBE_CLIENTS", "")
    keys = [k.strip() for k in raw.split(",") if k.strip() in _CATALOG] or list(_DEFAULT_ORDER)
    return [_CATALOG[k] for k in keys]


def ua_for_url(url: str) -> str | None:
    """User-Agent the googlevideo URL was minted for, derived from its own `c=`/`cver=`
    query params (stateless — survives restarts and the Mongo URL cache). The media
    fetch MUST use this UA: googlevideo answers 403 to a mismatching one."""
    try:
        q = parse_qs(urlparse(url).query)
        name = (q.get("c") or [""])[0].upper()
        cver = (q.get("cver") or [""])[0]
    except Exception:
        return None
    cands = [c for c in _CATALOG.values() if c.name == name]
    if not cands:
        return None
    for c in cands:
        if c.version == cver:
            return c.ua
    return cands[0].ua


# ── client health (circuit breaker) ──────────────────────────────────────────
_health: dict[str, tuple[int, float]] = {}   # key -> (consecutive failures, cooldown-until)
_MAX_COOLDOWN = 1800.0


def _usable(c: _Client) -> bool:
    return _health.get(c.key, (0, 0.0))[1] <= time.monotonic()


def _fail(c: _Client, why: str) -> None:
    n = _health.get(c.key, (0, 0.0))[0] + 1
    # first failure is free (could be a one-off); then 60s, 120s, 240s ... capped
    until = time.monotonic() + min(60.0 * 2 ** (n - 2), _MAX_COOLDOWN) if n >= 2 else 0.0
    _health[c.key] = (n, until)
    logger.warning(f"[INNERTUBE] client {c.key} failed ({why}); streak={n}")


def _ok(c: _Client) -> None:
    _health.pop(c.key, None)


def health_snapshot() -> dict:
    """For /status style endpoints: client -> {failures, cooldown_s}."""
    now = time.monotonic()
    return {k: {"failures": n, "cooldown_s": max(0, round(u - now))} for k, (n, u) in _health.items()}


# ── anonymous visitor id ─────────────────────────────────────────────────────
_VISITOR_RE = re.compile(r'"(?:VISITOR_DATA|visitorData)"\s*:\s*"([^"]+)"')
_VISITOR_TOKEN_RE = re.compile(r'"(Cg[A-Za-z0-9_%-]{10,}(?:%3D|=){0,2})"')
_VISITOR_TTL = 6 * 3600
_visitor: tuple[str, float] | None = None
_visitor_lock: asyncio.Lock | None = None


async def _get_visitor() -> str | None:
    """Anonymous visitorData, bootstrapped once and cached. Never raises."""
    global _visitor, _visitor_lock
    if _visitor and time.monotonic() - _visitor[1] < _VISITOR_TTL:
        return _visitor[0]
    if _visitor_lock is None:
        _visitor_lock = asyncio.Lock()
    async with _visitor_lock:
        if _visitor and time.monotonic() - _visitor[1] < _VISITOR_TTL:
            return _visitor[0]
        try:
            r = await _client.get(_VISITOR_URL, headers={"User-Agent": _WEB_UA}, timeout=6)
            r.raise_for_status()
            m = _VISITOR_RE.search(r.text) or _VISITOR_TOKEN_RE.search(r.text)
            if m:
                _visitor = (m.group(1), time.monotonic())
                return _visitor[0]
        except Exception as e:
            logger.info(f"[INNERTUBE] visitor bootstrap failed ({e}); continuing without")
        return _visitor[0] if _visitor else None


def _remember_visitor(value: str | None) -> None:
    """Adopt visitorData that YouTube itself returned, if we have none."""
    global _visitor
    if value and not _visitor:
        _visitor = (value, time.monotonic())


# ── helpers ──────────────────────────────────────────────────────────────────
def extract_id(value: str) -> str | None:
    """11-char video id from any watch/share/shorts/embed URL, or a bare id."""
    m = _ID_RE.search(value)
    if m:
        return m.group(1)
    value = value.strip()
    return value if _BARE_ID_RE.fullmatch(value) else None


_BOT_WALL = ("sign in", "not a bot", "confirm you")


async def _post(vid: str, c: _Client, visitor: str | None) -> dict:
    body = orjson.dumps({
        "videoId": vid, "context": c.context(visitor),
        "contentCheckOk": True, "racyCheckOk": True,
    })
    r = await _client.post(_URL, content=body, headers=c.headers(visitor))
    r.raise_for_status()
    return orjson.loads(r.content)


async def _responses(url_or_id: str) -> AsyncIterator[tuple[_Client, dict]]:
    """Yield (client, playerResponse) for each client reporting a playable video, in
    ladder order. Healthy clients first; cooling-down ones only after those."""
    vid = extract_id(url_or_id)
    if not vid:
        return
    visitor = await _get_visitor()
    ladder = _ladder()
    ordered = [c for c in ladder if _usable(c)] + [c for c in ladder if not _usable(c)]
    last_reason = "not playable"
    for c in ordered:
        try:
            data = await _post(vid, c, visitor)
        except Exception as e:  # dead client version / HTTP error / timeout -> next
            _fail(c, f"request: {e}")
            continue
        _remember_visitor((data.get("responseContext") or {}).get("visitorData"))
        ps = data.get("playabilityStatus") or {}
        if ps.get("status") == "OK" and data.get("streamingData"):
            yield c, data
            continue
        reason = ps.get("reason") or ps.get("status") or "not playable"
        last_reason = reason
        # A bot wall is the CLIENT being blocked; "private"/"unavailable" is the VIDEO.
        if ps.get("status") == "LOGIN_REQUIRED" and any(s in reason.lower() for s in _BOT_WALL):
            _fail(c, "bot wall")
    logger.info(f"[INNERTUBE] {vid} unavailable anonymously ({last_reason}) — falling back")


async def _playable(c: _Client, url: str) -> bool:
    """True if `url` serves bytes to this client's UA. Only an explicit refusal
    counts as a failure — a network blip must not blacklist a healthy client."""
    if not _VERIFY:
        return True
    try:
        r = await _client.get(url, headers={**c.media_headers(), "Range": "bytes=0-1"}, timeout=5)
    except Exception:
        return True
    if r.status_code in (200, 206):
        return True
    if r.status_code in (403, 404, 410):
        _fail(c, f"media HTTP {r.status_code}")
        return False
    return True


async def _player_data(url_or_id: str) -> dict | None:
    """First playable player response (for metadata()), else None."""
    async for _c, data in _responses(url_or_id):
        return data
    return None


def _by_itag(fmts: list, itag: int) -> str | None:
    for f in fmts:
        if f.get("itag") == itag and f.get("url"):
            return f["url"]
    return None


def _pick_audio(sd: dict) -> str | None:
    """Mirrors `-f 251/250/bestaudio[ext=m4a]/bestaudio`."""
    adaptive = [f for f in sd.get("adaptiveFormats") or [] if f.get("url")]
    for itag in (251, 250):
        url = _by_itag(adaptive, itag)
        if url:
            return url
    audio = [f for f in adaptive if (f.get("mimeType") or "").startswith("audio/")]
    if not audio:
        return None
    m4a = [f for f in audio if "mp4" in (f.get("mimeType") or "")]
    return max(m4a or audio, key=lambda f: f.get("bitrate") or 0)["url"]


def _pick_muxed(sd: dict) -> str | None:
    """Mirrors `-f 22/18/best[ext=mp4]` — single-file audio+video."""
    formats = [f for f in sd.get("formats") or [] if f.get("url")]
    for itag in (22, 18):
        url = _by_itag(formats, itag)
        if url:
            return url
    if not formats:
        return None
    mp4 = [f for f in formats if "mp4" in (f.get("mimeType") or "")]
    return max(mp4 or formats, key=lambda f: f.get("height") or 0)["url"]


_PICKERS = {"audio": _pick_audio, "muxed": _pick_muxed}


async def resolve(url_or_id: str, kind: str) -> str | None:
    """One verified stream URL, or None to tell the caller to fall back. kind: audio|muxed."""
    pick = _PICKERS[kind]
    async for c, data in _responses(url_or_id):
        url = pick(data["streamingData"])
        if not url:
            continue
        if await _playable(c, url):
            _ok(c)
            logger.info(f"[INNERTUBE] {kind} via {c.key}")
            return url
    return None


async def resolve_both(url_or_id: str) -> tuple[str | None, str | None]:
    """(muxed, audio). One player call normally; a second/third client is only asked
    when the first lacks one of the two (VR clients return no muxed formats)."""
    muxed = audio = None
    seen = 0
    async for c, data in _responses(url_or_id):
        seen += 1
        sd = data["streamingData"]
        m = None if muxed else _pick_muxed(sd)
        a = None if audio else _pick_audio(sd)
        probes = await asyncio.gather(*[_playable(c, u) for u in (m, a) if u])
        got = [u for u in (m, a) if u]
        good = dict(zip(got, probes))
        if m and good.get(m):
            muxed = m
        if a and good.get(a):
            audio = a
        if any(good.values()):
            _ok(c)
        if (muxed and audio) or seen >= 3:
            break
    return muxed, audio


async def metadata(url_or_id: str) -> dict | None:
    """Video metadata shaped like utils.youtube_api.GetVideoById, or None to fall back.

    Same player call the stream picks come from, so the no-API-key path costs one
    HTTP request instead of a `yt-dlp -j` subprocess.
    """
    data = await _player_data(url_or_id)
    if not data:
        return None
    d = data.get("videoDetails") or {}
    vid = d.get("videoId")
    if not vid or not d.get("title"):
        return None

    from .formatters import extract_artist
    from .helpers import format_ind

    secs = int(d.get("lengthSeconds") or 0)
    h, m, s = secs // 3600, (secs % 3600) // 60, secs % 60
    channel = d.get("author") or ""
    thumbs = (d.get("thumbnail") or {}).get("thumbnails") or []

    return {
        "title": d.get("title", ""),
        "url": f"https://www.youtube.com/watch?v={vid}",
        "artist_name": extract_artist(d.get("title", "")) or channel,
        "channel_name": channel,
        "views": format_ind(int(d.get("viewCount") or 0)),
        "duration": f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}",
        "thumbnail": thumbs[-1].get("url", "") if thumbs else "",
        "video_id": vid,
    }


_NEXT_URL = f"https://youtubei.googleapis.com/youtubei/v1/next?key={_KEY}"


async def related(url_or_id: str, limit: int = 5) -> list[dict]:
    """Fetch official YouTube recommended/related suggestions for a video."""
    vid = extract_id(url_or_id)
    if not vid:
        return []

    body = orjson.dumps({
        "videoId": vid,
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20240101.00.00",
                "hl": "en",
                "gl": "US"
            }
        }
    })
    try:
        r = await _client.post(_NEXT_URL, content=body, headers={"Content-Type": "application/json"})
        if r.status_code != 200:
            return []
        data = orjson.loads(r.content)
    except Exception as e:
        logger.warning(f"[INNERTUBE] next endpoint failed for {vid}: {e}")
        return []

    secondary = data.get("contents", {}).get("twoColumnWatchNextResults", {}).get("secondaryResults", {}).get("secondaryResults", {}).get("results", [])
    items = []
    for s in secondary:
        lvm = s.get("lockupViewModel")
        if lvm:
            cand_id = lvm.get("contentId")
            if not cand_id or cand_id == vid:
                continue
            title = lvm.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title", {}).get("content", "")
            metadata_rows = lvm.get("metadata", {}).get("lockupMetadataViewModel", {}).get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", [])
            channel = ""
            views = ""
            duration = ""
            if len(metadata_rows) > 0:
                channel_parts = metadata_rows[0].get("metadataParts", [])
                if channel_parts:
                    channel = channel_parts[0].get("text", {}).get("content", "")
            if len(metadata_rows) > 1:
                views_parts = metadata_rows[1].get("metadataParts", [])
                if views_parts:
                    views = views_parts[0].get("text", {}).get("content", "")

            overlays = lvm.get("contentImage", {}).get("thumbnailViewModel", {}).get("overlays", [])
            for o in overlays:
                for b in o.get("thumbnailBottomOverlayViewModel", {}).get("badges", []):
                    badge = b.get("thumbnailBadgeViewModel", {})
                    if badge.get("text"):
                        duration = badge.get("text")
                time_txt = o.get("thumbnailOverlayTimeStatusRenderer", {}).get("text", {}).get("runs", [{}])[0].get("text")
                if time_txt:
                    duration = time_txt

            items.append({
                "title": title,
                "video_id": cand_id,
                "url": f"https://www.youtube.com/watch?v={cand_id}",
                "time": duration,
                "duration": duration,
                "channel": channel,
                "views": views,
                "thumbnail": f"https://i.ytimg.com/vi/{cand_id}/hqdefault.jpg"
            })
        elif "compactVideoRenderer" in s:
            cvr = s["compactVideoRenderer"]
            cand_id = cvr.get("videoId")
            if not cand_id or cand_id == vid:
                continue
            title = cvr.get("title", {}).get("simpleText") or cvr.get("title", {}).get("runs", [{}])[0].get("text", "")
            duration = cvr.get("lengthText", {}).get("simpleText", "")
            channel = cvr.get("longBylineText", {}).get("runs", [{}])[0].get("text", "")
            views = cvr.get("viewCountText", {}).get("simpleText", "")
            items.append({
                "title": title,
                "video_id": cand_id,
                "url": f"https://www.youtube.com/watch?v={cand_id}",
                "time": duration,
                "duration": duration,
                "channel": channel,
                "views": views,
                "thumbnail": f"https://i.ytimg.com/vi/{cand_id}/hqdefault.jpg"
            })
        if len(items) >= limit:
            break
    return items


async def close_client() -> None:
    await _client.aclose()

