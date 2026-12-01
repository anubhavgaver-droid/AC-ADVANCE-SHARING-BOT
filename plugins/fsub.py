import time

from pyrogram import Client
from pyrogram.enums import ChatMemberStatus

from database import S, joinreqs


async def _joined(client, ch, uid):
    try:
        m = await client.get_chat_member(ch["id"], uid)
        return m.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
    except Exception as e:
        if e.__class__.__name__ == "UserNotParticipant":
            # join-request channels: a pending request counts as joined
            if ch.get("mode") == "request":
                return bool(await joinreqs.find_one({"chat": ch["id"], "uid": uid}))
            return False
        return True  # bot lost access / other error: never block users for it


async def not_joined(client, uid):
    if not S["fsub_on"]:
        return []
    return [ch for ch in S["fsub_channels"] if not await _joined(client, ch, uid)]


@Client.on_chat_join_request()
async def _on_request(client, req):
    if any(c["id"] == req.chat.id for c in S["fsub_channels"]):
        await joinreqs.update_one(
            {"chat": req.chat.id, "uid": req.from_user.id},
            {"$set": {"t": time.time()}},
            upsert=True,
        )
