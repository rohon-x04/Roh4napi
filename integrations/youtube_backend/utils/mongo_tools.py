"""MongoDB-based helpers replacing Redis.

Covers:
  - API token storage / lookup
  - Per-user request counting (daily reset via TTL documents)
  - Stream URL caching (audio/video)
  - Served-media deduplication (song channel cache)
  - Failed request tracking
"""

import json
import logging
import secrets
import string
import time
from datetime import datetime, timezone, timedelta

from motor.motor_asyncio import AsyncIOMotorClient

from config import MONGO_URI, MONGO_DB_NAME, ADMIN_IDS

logger = logging.getLogger("pbx_yt.mongo")

# ── Event-loop-aware Motor client pool ────────────────────────────────────────
# Motor's AsyncIOMotorClient binds to whichever event loop is running at the
# moment the client is first used. FastAPI (uvicorn) and Pyrogram each run
# their own event loop in separate threads. Sharing one client across loops
# raises "RuntimeError: Task got Future attached to a different loop".
#
# Fix: keep one client *per loop*. On first call inside a given loop we create
# and cache a fresh client; subsequent calls reuse it. Loops that are never
# used just never allocate a client.
import asyncio as _asyncio

_clients: dict = {}  # id(loop) → AsyncIOMotorClient


def _get_db():
    """Return a Motor database bound to the currently running event loop."""
    try:
        loop = _asyncio.get_running_loop()
        loop_id = id(loop)
    except RuntimeError:
        # Sync context — fall back to a single shared client (indexes setup etc.)
        loop_id = 0

    if loop_id not in _clients:
        _clients[loop_id] = AsyncIOMotorClient(MONGO_URI)
    return _clients[loop_id][MONGO_DB_NAME]


# ── Collections ────────────────────────────────────────────────
def col_tokens():
    return _get_db().user_tokens

def col_requests():
    return _get_db().user_requests

def col_stream_cache():
    return _get_db().stream_cache

def col_served_media():
    return _get_db().served_media

def col_failed():
    return _get_db().failed_requests

def col_failed_log():
    return _get_db().failed_log


async def ensure_indexes():
    """Create TTL + unique indexes once at startup."""
    # stream cache: auto-expire docs when `expire_at` passes
    await col_stream_cache().create_index("expire_at", expireAfterSeconds=0)
    await col_stream_cache().create_index("cache_key", unique=True)

    # request counters: auto-expire after 24 h
    await col_requests().create_index("expire_at", expireAfterSeconds=0)
    await col_requests().create_index("user_id", unique=True)

    # tokens
    await col_tokens().create_index("user_id", unique=True)
    await col_tokens().create_index("token", unique=True)

    # served media: video_id + media_type unique
    await col_served_media().create_index(
        [("video_id", 1), ("media_type", 1)], unique=True
    )

    # failed log: keep only last 100 entries (capped collection or manual trim)
    await col_failed().create_index("user_id")
    await col_failed().create_index("expire_at", expireAfterSeconds=0)


# ── Utility ────────────────────────────────────────────────────

def generate_token() -> str:
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))


def mask_token(token: str | None) -> str:
    if not token or token == "YOUR_TOKEN":
        return token or "YOUR_TOKEN"
    if len(token) <= 4:
        return "*" * len(token)
    return token[:4] + "*" * (len(token) - 4)


def is_admin(user_id: int) -> bool:
    return int(user_id) in ADMIN_IDS


# ── Token helpers ──────────────────────────────────────────────

async def get_user_token(user_id) -> str | None:
    doc = await col_tokens().find_one({"user_id": str(user_id)})
    return doc["token"] if doc else None


async def get_user_token_display(user_id, is_grp: bool, default: str = "") -> str:
    token = await get_user_token(user_id)
    if not token:
        return default
    return mask_token(token) if is_grp else token


async def set_user_token(user_id, token) -> None:
    uid = str(user_id)
    # upsert user→token mapping
    await col_tokens().update_one(
        {"user_id": uid},
        {"$set": {"user_id": uid, "token": token}},
        upsert=True,
    )
    # upsert reverse token→user mapping (stored in same doc, queried by token field)
    await col_tokens().update_one(
        {"token": token},
        {"$set": {"user_id": uid, "token": token}},
        upsert=True,
    )


async def revoke_user_token(user_id) -> None:
    uid = str(user_id)
    doc = await col_tokens().find_one({"user_id": uid})
    if doc:
        await col_tokens().delete_many({"$or": [{"user_id": uid}, {"token": doc["token"]}]})


async def get_user_by_token(token) -> int | None:
    doc = await col_tokens().find_one({"token": token})
    return int(doc["user_id"]) if doc else None


# ── Request counting ───────────────────────────────────────────

def _midnight_utc() -> datetime:
    """Next midnight UTC as a datetime (for TTL expiry)."""
    now = datetime.now(timezone.utc)
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


async def get_user_request_count(user_id) -> int:
    doc = await col_requests().find_one({"user_id": str(user_id)})
    return doc["count"] if doc else 0


async def set_user_request_count(user_id, count: int) -> None:
    uid = str(user_id)
    await col_requests().update_one(
        {"user_id": uid},
        {"$set": {"user_id": uid, "count": count, "expire_at": _midnight_utc()}},
        upsert=True,
    )


async def increment_user_requests(user_id) -> int:
    uid = str(user_id)
    doc = await col_requests().find_one_and_update(
        {"user_id": uid},
        {"$inc": {"count": 1}, "$setOnInsert": {"expire_at": _midnight_utc()}},
        upsert=True,
        return_document=True,
    )
    return doc["count"] if doc else 1


# ── Stream cache ───────────────────────────────────────────────

def _cache_key(url: str, prefix: str = "") -> str:
    import hashlib
    return hashlib.md5((prefix + url).encode()).hexdigest()


async def cache_get_stream(url: str, prefix: str = "") -> str | None:
    key = _cache_key(url, prefix)
    doc = await col_stream_cache().find_one({"cache_key": key})
    if doc:
        logger.debug(f"[MONGO CACHE HIT] {prefix}{url[:80]}")
        return doc["stream_url"]
    return None


async def cache_set_stream(url: str, stream_url: str, prefix: str = "", ttl_seconds: int = 3600):
    key = _cache_key(url, prefix)
    expire_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    await col_stream_cache().update_one(
        {"cache_key": key},
        {"$set": {"cache_key": key, "stream_url": stream_url, "expire_at": expire_at,
                  "original_url": url[:200], "prefix": prefix}},
        upsert=True,
    )
    logger.info(f"[MONGO CACHE WRITE] {prefix}{url[:80]} (ttl={ttl_seconds}s)")


async def cache_invalidate(url: str, prefix: str = ""):
    key = _cache_key(url, prefix)
    await col_stream_cache().delete_one({"cache_key": key})
    logger.info(f"[MONGO CACHE INVALIDATE] {prefix}{url[:80]}")


# ── Served media (song channel dedup) ─────────────────────────

async def is_served_media(video_id: str, media_type: str) -> bool:
    doc = await col_served_media().find_one({"video_id": video_id, "media_type": media_type})
    return doc is not None


async def add_served_media(video_id: str, link: str, media_type: str) -> bool:
    try:
        await col_served_media().insert_one({
            "video_id": video_id,
            "media_type": media_type,
            "link": link,
            "created_at": datetime.now(timezone.utc),
        })
        return True
    except Exception:
        return False  # duplicate


async def get_served_media(video_id: str, media_type: str) -> dict | None:
    return await col_served_media().find_one({"video_id": video_id, "media_type": media_type})


async def delete_served_media(video_id: str, media_type: str) -> bool:
    result = await col_served_media().delete_one({"video_id": video_id, "media_type": media_type})
    return result.deleted_count > 0


# ── Failed request tracking ────────────────────────────────────

async def increment_failed_requests(user_id, status_code: int, path: str, error_message: str = "") -> int:
    uid = str(user_id)
    doc = await col_failed().find_one_and_update(
        {"user_id": uid},
        {"$inc": {"count": 1}, "$setOnInsert": {"expire_at": _midnight_utc()}},
        upsert=True,
        return_document=True,
    )
    # Append to log (capped at 100 entries)
    log_entry = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "user": uid,
        "status": status_code,
        "path": path,
        "error": (error_message or "")[:300],
    }
    await col_failed_log().insert_one(log_entry)
    # Trim to last 100
    count = await col_failed_log().count_documents({})
    if count > 100:
        oldest = await col_failed_log().find().sort("_id", 1).limit(count - 100).to_list(length=count - 100)
        ids = [d["_id"] for d in oldest]
        await col_failed_log().delete_many({"_id": {"$in": ids}})
    return doc["count"] if doc else 1


async def get_failed_request_count(user_id) -> int:
    doc = await col_failed().find_one({"user_id": str(user_id)})
    return doc["count"] if doc else 0


async def get_recent_errors(count: int = 20) -> list:
    cursor = col_failed_log().find().sort("_id", -1).limit(count)
    docs = await cursor.to_list(length=count)
    for d in docs:
        d.pop("_id", None)
    return docs


# ── Misc helpers ───────────────────────────────────────────────

def is_group_chat(chat_or_event) -> bool:
    try:
        from pyrogram.enums import ChatType
        chat = getattr(chat_or_event, "chat", None)
        if not chat and hasattr(chat_or_event, "message"):
            chat = getattr(chat_or_event.message, "chat", None)
        if not chat:
            return False
        return chat.type != ChatType.PRIVATE
    except Exception:
        return False
