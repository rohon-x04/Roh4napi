import html
from pyrogram import Client, filters
from pyrogram.types import Message, InputRichMessage

from tools import is_admin, col_tokens, col_requests


@Client.on_message(filters.command("broadcast") & filters.private)
async def broadcast_command(client: Client, message: Message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        await client.send_rich_message(
            chat_id=message.chat.id,
            receiver_user_id=user_id,
            rich_message=InputRichMessage(html="<blockquote>❌ <b>Access Denied:</b> Admin privileges required.</blockquote>")
        )
        return

    if not message.reply_to_message:
        content_html = """<h1>📢 Broadcast Command</h1>
<blockquote>Please reply to the message you want to broadcast to all registered bot users.</blockquote>

<table border="1">
  <tr><th>Option</th><th>Effect</th></tr>
  <tr><td><code>/broadcast</code></td><td>Forward with original author header</td></tr>
  <tr><td><code>/broadcast -f</code></td><td>Copy message content without author header</td></tr>
</table>

<details>
  <summary>Broadcast Instructions</summary>
  <p>1. Send or forward any text, photo, video, or document to this chat.<br/>
  2. Reply to that message with <code>/broadcast</code> or <code>/broadcast -f</code>.<br/>
  3. Real-time progress will stream via draft updates until delivery completes.</p>
</details>"""
        await client.send_rich_message(
            chat_id=message.chat.id,
            rich_message=InputRichMessage(html=content_html)
        )
        return

    try:
        command_parts = message.text.split()
        drop_author = "-f" in command_parts

        # Collect all registered user IDs from MongoDB
        stored_user_ids = []
        async for doc in col_tokens().find({}, {"user_id": 1}):
            try:
                stored_user_ids.append(int(doc["user_id"]))
            except (ValueError, KeyError):
                pass

        total_users = len(stored_user_ids)

        if total_users == 0:
            await client.send_rich_message(
                chat_id=message.chat.id,
                rich_message=InputRichMessage(html="<h1>Broadcast</h1><blockquote>❌ No registered users found in the database.</blockquote>")
            )
            return

        draft_id = client.rnd_id()
        drop_label = "Yes (-f)" if drop_author else "No (Forward)"
        await client.send_rich_message_draft(
            chat_id=message.chat.id,
            draft_id=draft_id,
            rich_message=InputRichMessage(html=f"""<blockquote>📢 <b>Broadcast Initialized</b><br/>
👥 Targets: <b>{total_users:,}</b> registered users<br/>
📝 Drop Author: <b>{drop_label}</b></blockquote>""")
        )

        reply_message = message.reply_to_message
        sent_count = 0
        failed_count = 0
        purge_ids = []

        for user_id_target in stored_user_ids:
            try:
                if drop_author:
                    if reply_message.text:
                        await client.send_message(user_id_target, reply_message.text)
                    elif reply_message.photo:
                        await client.send_photo(
                            user_id_target,
                            reply_message.photo.file_id,
                            caption=reply_message.caption or ""
                        )
                    elif reply_message.video:
                        await client.send_video(
                            user_id_target,
                            reply_message.video.file_id,
                            caption=reply_message.caption or ""
                        )
                    elif reply_message.document:
                        await client.send_document(
                            user_id_target,
                            reply_message.document.file_id,
                            caption=reply_message.caption or ""
                        )
                    else:
                        await client.forward_messages(user_id_target, message.chat.id, reply_message.id)
                else:
                    await client.forward_messages(user_id_target, message.chat.id, reply_message.id)

                sent_count += 1

                if sent_count % 10 == 0 or sent_count == total_users:
                    await client.send_rich_message_draft(
                        chat_id=message.chat.id,
                        draft_id=draft_id,
                        rich_message=InputRichMessage(html=f"""<blockquote>📢 <b>Broadcast Progress</b><br/>
✅ Delivered: <b>{sent_count:,}</b> / {total_users:,}<br/>
❌ Failed: <b>{failed_count:,}</b><br/>
🗑 Queued for removal: <b>{len(purge_ids):,}</b><br/>
⏳ Transmission in progress...</blockquote>""")
                    )

            except Exception as e:
                error_str = str(e).lower()
                if any(kw in error_str for kw in ["user not found", "blocked", "forbidden", "chat not found"]):
                    purge_ids.append(str(user_id_target))
                failed_count += 1

        # Purge unreachable users from MongoDB
        removed_users = 0
        if purge_ids:
            r1 = await col_tokens().delete_many({"user_id": {"$in": purge_ids}})
            await col_requests().delete_many({"user_id": {"$in": purge_ids}})
            removed_users = r1.deleted_count

        success_pct = round((sent_count / total_users) * 100, 1) if total_users else 0.0
        final_html = f"""<h1>📢 Broadcast Completed</h1>
<blockquote>Transmission finished across all registered users.</blockquote>

<table border="1">
  <tr><th>Metric</th><th>Value</th></tr>
  <tr><td><b>Successfully Sent</b></td><td><b>{sent_count:,}</b></td></tr>
  <tr><td><b>Failed Attempts</b></td><td><b>{failed_count:,}</b></td></tr>
  <tr><td><b>Invalid Users Purged</b></td><td><b>{removed_users:,}</b></td></tr>
  <tr><td><b>Total Recipients</b></td><td>{total_users:,}</td></tr>
  <tr><td><b>Success Rate</b></td><td><b>{success_pct}%</b></td></tr>
  <tr><td><b>Delivery Mode</b></td><td>{drop_label}</td></tr>
</table>"""

        await client.send_rich_message(
            chat_id=message.chat.id,
            rich_message=InputRichMessage(html=final_html)
        )

    except Exception as e:
        await client.send_rich_message(
            chat_id=message.chat.id,
            rich_message=InputRichMessage(html=f"<blockquote>❌ <b>Broadcast failed:</b> {html.escape(str(e))}</blockquote>")
        )
