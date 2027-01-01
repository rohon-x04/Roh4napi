"""Backward-compat shim: re-exports everything the old Redis tools.py provided.

All plugins import from `tools`; this file routes those imports to the new
MongoDB-backed helpers in utils/mongo_tools.py so nothing else needs changing.
"""

from utils.mongo_tools import (
    # token helpers
    get_user_token,
    get_user_token_display,
    set_user_token,
    revoke_user_token,
    get_user_by_token,
    # request counting
    get_user_request_count,
    set_user_request_count,
    increment_user_requests,
    # cache
    cache_get_stream,
    cache_set_stream,
    cache_invalidate,
    # served media
    is_served_media,
    add_served_media,
    get_served_media,
    delete_served_media,
    # failed requests
    increment_failed_requests,
    get_failed_request_count,
    get_recent_errors,
    # utils
    generate_token,
    is_admin,
    mask_token,
    is_group_chat,
    # db accessors (for admin.py aggregations)
    col_tokens,
    col_requests,
    col_stream_cache,
    col_served_media,
    col_failed,
    col_failed_log,
    _get_db,
    ensure_indexes,
)
from utils.bot_helpers import send_smart_rich_message

# Legacy stubs so any leftover `redis_client` reference doesn't blow up import.
# They're no-ops; nothing meaningful should call these in the new codebase.
redis_client = None


async def scan_keys(pattern: str) -> list:
    """Legacy stub — not used in new code."""
    return []
