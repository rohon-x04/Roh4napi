"""Pyrogram-specific helper utilities."""

import logging

logger = logging.getLogger("pbx_yt.bot_helpers")


async def send_smart_rich_message(
    client,
    chat_id: int,
    receiver_user_id: int | None = None,
    rich_message=None,
    fallback_rich_message=None,
    reply_markup=None,
):
    """Send a rich message, trying ephemeral first if in a group.

    If receiver_user_id is given, attempts to send an ephemeral message
    (only visible to that user in the group). Falls back to a regular
    rich message if ephemeral fails or receiver_user_id is not given.
    """
    if receiver_user_id and rich_message:
        try:
            await client.send_rich_message(
                chat_id=chat_id,
                receiver_user_id=receiver_user_id,
                rich_message=rich_message,
                reply_markup=reply_markup,
            )
            return
        except Exception as e:
            logger.debug(f"[EPHEMERAL FAIL] {e} — falling back to regular rich message")

    target = fallback_rich_message or rich_message
    if target:
        await client.send_rich_message(
            chat_id=chat_id,
            rich_message=target,
            reply_markup=reply_markup,
        )
