"""Song channel upload + deduplication helper.

Flow for every audio/video request:
  1. Check MongoDB served_media — if found AND still exists on Telegram → return cached link
  2. Download via yt-dlp (direct, no proxy, no cookies)
  3. Upload to SONG_CHANNEL_ID using FETCH_BOT_TOKEN (2nd bot)
  4. Store link in MongoDB served_media
  5. Return Telegram message link

The 2nd bot (FETCH_BOT_TOKEN) does the channel upload so the main bot stays clean.
"""

import asyncio
import logging
import os
import re
from typing import Tuple, Dict, Any

import yt_dlp
from pyrogram import Client
from urllib.parse import urlparse

from config import FETCH_BOT_TOKEN, API_ID, API_HASH, SONG_CHANNEL_ID
from utils.mongo_tools import (
    is_served_media,
    add_served_media,
    get_served_media,
    delete_served_media,
)

logger = logging.getLogger("pbx_yt.song_channel")

os.makedirs("downloads", exist_ok=True)

# ── Fetch bot (2nd bot for channel uploads) ────────────────────

_fetch_bot: Client | None = None


def get_fetch_bot() -> Client:
    global _fetch_bot
    if _fetch_bot is None:
        if not FETCH_BOT_TOKEN:
            raise RuntimeError("FETCH_BOT_TOKEN is not set in config/env")
        _fetch_bot = Client(
            "fetch_bot_session",
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=FETCH_BOT_TOKEN,
        )
    return _fetch_bot


async def ensure_fetch_bot():
    bot = get_fetch_bot()
    if not bot.is_connected:
        await bot.start()
    return bot


# ── Media existence check ──────────────────────────────────────

async def check_media_exists(link: str) -> bool:
    """Check if a previously uploaded Telegram message still exists."""
    try:
        bot = await ensure_fetch_bot()
        parts = urlparse(link).path.strip("/").split("/")
        # link format: https://t.me/CHANNEL/MSG_ID  or  https://t.me/c/CHANNEL_NUM/MSG_ID
        if len(parts) >= 2:
            username_or_id = parts[-2] if parts[-2] != "c" else int(parts[-1])
            msg_id = int(parts[-1])
            msg = await bot.get_messages(username_or_id, msg_id)
            return bool(msg and (msg.audio or msg.video or msg.document))
    except Exception as e:
        logger.warning(f"check_media_exists error: {e}")
    return False


# ── Download helper ────────────────────────────────────────────

def _build_ytdlp_opts(video_id: str, is_video: bool, duration_sec: int) -> dict:
    class QuietLogger:
        def debug(self, msg): pass
        def info(self, msg): pass
        def warning(self, msg):
            if any(k in msg for k in [
                "Signature extraction failed",
                "YouTube is forcing SABR streaming",
            ]):
                return
            logger.warning(f"yt-dlp: {msg}")
        def error(self, msg):
            logger.error(f"yt-dlp: {msg}")

    if is_video:
        fmt = "best[height<=480]/best" if duration_sec > 600 else "best[height<=720]/best"
    else:
        fmt = "bestaudio/best"

    preferred_quality = "128" if (not is_video and duration_sec > 1800) else "192"

    opts: dict = {
        "format": fmt,
        "outtmpl": f"downloads/{video_id}.%(ext)s",
        "quiet": True,
        "ignoreerrors": True,
        "logger": QuietLogger(),
        "concurrent_fragments": 4,
        "extractor_args": {"youtube": {"player_js_version": ["actual"]}},
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        },
    }

    if is_video:
        opts["merge_output_format"] = "mp4"
    else:
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": preferred_quality,
        }]

    return opts


async def download_media(
    video_id: str, is_video: bool, duration_sec: int
) -> Tuple[str, Dict[str, Any]]:
    url = f"https://www.youtube.com/watch?v={video_id}"
    loop = asyncio.get_running_loop()

    def _dl() -> Tuple[str, Dict[str, Any]]:
        opts = _build_ytdlp_opts(video_id, is_video, duration_sec)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                raise RuntimeError("Video info fetch failed")
            ydl.download([url])

        ext = "mp4" if is_video else "mp3"
        for fname in os.listdir("downloads"):
            if fname.startswith(video_id) and fname.endswith(f".{ext}"):
                fpath = os.path.join("downloads", fname)
                size_mb = os.path.getsize(fpath) / (1024 ** 2)
                if size_mb > 2000:
                    os.remove(fpath)
                    raise ValueError(f"File too large: {size_mb:.1f} MB (Telegram limit: 2 GB)")
                return fpath, info

        raise FileNotFoundError(f"Downloaded file not found: {video_id}.{ext}")

    return await loop.run_in_executor(None, _dl)


# ── Main entry point ───────────────────────────────────────────

def parse_query(query: str) -> str:
    if m := re.search(
        r'(?:v=|/(?:embed|v|shorts|live)/|youtu\.be/)([A-Za-z0-9_-]{11})', query
    ):
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    return query


def convert_to_seconds(duration: str) -> int:
    parts = list(map(int, duration.split(":")))
    total, multiplier = 0, 1
    for v in reversed(parts):
        total += v * multiplier
        multiplier *= 60
    return total


async def process_download(query: str, is_video: bool) -> dict:
    """Main download + upload pipeline.

    Steps:
      1. Search YouTube (or parse direct URL)
      2. Check MongoDB dedup cache
      3. Verify cached Telegram link still alive
      4. Download via yt-dlp (direct)
      5. Upload to SONG_CHANNEL via 2nd bot (FETCH_BOT_TOKEN)
      6. Store link in MongoDB
      7. Return {"link": "https://t.me/..."}
    """
    if not query:
        return {"error": "Query required"}

    if not SONG_CHANNEL_ID:
        return {"error": "SONG_CHANNEL_ID not configured"}

    search_query = parse_query(query)
    media_type = "video" if is_video else "audio"

    try:
        from DvisSearch import FastYoutubeSearch
        import json as _json
        search = FastYoutubeSearch(search_query, max_results=1)
        result = _json.loads(search.to_json())["videos"]
        if not result:
            return {"error": "No results found"}

        video_info = result[0]
        title = video_info["title"]
        video_id = video_info["id"]
        duration = video_info["duration"]

        if not duration:
            return {"error": "Invalid duration"}

        duration_sec = convert_to_seconds(duration)

    except Exception as e:
        logger.error(f"Search error: {e}")
        return {"error": "Failed to search. Try again with a different query."}

    # ── Dedup check ────────────────────────────────────────────
    if await is_served_media(video_id, media_type):
        cached = await get_served_media(video_id, media_type)
        if cached:
            if await check_media_exists(cached["link"]):
                logger.info(f"[DEDUP HIT] {video_id} ({media_type})")
                return {"link": cached["link"]}
            # stale — remove and re-fetch
            await delete_served_media(video_id, media_type)

    # ── Download ───────────────────────────────────────────────
    filepath = None
    try:
        filepath, info = await download_media(video_id, is_video, duration_sec)

        bot = await ensure_fetch_bot()

        # Upload to song channel
        if is_video:
            sent = await bot.send_document(
                SONG_CHANNEL_ID,
                document=filepath,
                file_name=f"{title[:50]}.mp4",
                caption=f"🎬 {title[:100]}",
            )
        else:
            sent = await bot.send_document(
                SONG_CHANNEL_ID,
                document=filepath,
                file_name=f"{title[:100]}.mp3",
                caption=f"🎵 {title[:100]}",
            )

        media_link = sent.link
        await add_served_media(video_id, media_link, media_type)

        # Cleanup downloaded file async
        if os.path.exists(filepath):
            asyncio.create_task(asyncio.to_thread(os.remove, filepath))

        return {"link": media_link}

    except ValueError as ve:
        logger.error(f"Size error: {ve}")
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        return {"error": str(ve)}
    except Exception as e:
        logger.error(f"{media_type} download/upload error: {e}")
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
        return {"error": f"Failed to process {media_type}. Video might be unavailable or restricted."}
