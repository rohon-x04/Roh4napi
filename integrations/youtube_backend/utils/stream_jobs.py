"""MongoDB-backed stream job store — replaces Redis stream_job:{id} keys.

Used by main.py's /stream/redirect + /stream/resolver endpoints.
Same interface as the original Redis-based helpers.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone, timedelta

from utils.mongo_tools import _get_db

logger = logging.getLogger("pbx_yt.stream_jobs")

_STREAM_TTL = 14400  # 4 hours


def col_jobs():
    return _get_db().stream_jobs


async def ensure_stream_job_indexes():
    await col_jobs().create_index("stream_id", unique=True)
    await col_jobs().create_index("expire_at", expireAfterSeconds=0)


def _expire_at(seconds: int = _STREAM_TTL) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


async def job_get(stream_id: str) -> dict | None:
    doc = await col_jobs().find_one({"stream_id": stream_id})
    if not doc:
        return None
    return {
        "url": doc["url"],
        "mode": doc["mode"],
        "extracted_url": doc.get("extracted_url"),
        "extracted_time": doc.get("extracted_time"),
    }


async def job_set_nx(stream_id: str, url: str, mode: str) -> bool:
    """Create job only if it doesn't exist (NX). Returns True if created."""
    try:
        await col_jobs().insert_one({
            "stream_id": stream_id,
            "url": url,
            "mode": mode,
            "extracted_url": None,
            "extracted_time": None,
            "expire_at": _expire_at(),
        })
        return True
    except Exception:
        return False  # already exists (duplicate key)


async def job_update(stream_id: str, job: dict, only_if_exists: bool = False) -> bool:
    """Update an existing job. If only_if_exists and not found, returns False."""
    update = {
        "$set": {
            "extracted_url": job.get("extracted_url"),
            "extracted_time": job.get("extracted_time"),
            "expire_at": _expire_at(),
        }
    }
    if only_if_exists:
        result = await col_jobs().update_one({"stream_id": stream_id}, update)
        return result.matched_count > 0
    await col_jobs().update_one({"stream_id": stream_id}, update, upsert=True)
    return True


async def job_delete(stream_id: str):
    await col_jobs().delete_one({"stream_id": stream_id})
