import time

from pyrogram import Client
from pyrogram.enums import ChatMemberStatus

from database import S, joinreqs

GONE = (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)


async def _joined(client, ch, uid):
    """True if the user may pass this channel. Handles both Direct Join and Join Request channels."""
    key = {"chat": ch["id"], "uid": uid}
    request_mode = ch.get("mode") == "request"
    try:
        m = await client.get_chat_member(ch["id"], uid)
        if m.status not in GONE:
            if request_mode:  # remember "was a real member", so a later leave is noticed
                await joinreqs.update_one(key, {"$set": {"member": True}}, upsert=True)
            return True
    except Exception as e:
        if e.__class__.__name__ != "UserNotParticipant":
            print(f"force-subscribe check failed for {ch['id']}: {e.__class__.__name__}: {e}")
            return True  # bot lost access / other error: never block users for it
    # the user is NOT a member right now
    if request_mode:
        rec = await joinreqs.find_one(key)
        if rec and not rec.get("member"):
            return True  # request is still pending, let the user in
        if rec:  # was approved earlier and then left: ask for a new request
            await joinreqs.delete_one(key)
    return False


async def not_joined(client, uid):
    if not S["fsub_on"]:
        return []
    return [ch for ch in S["fsub_channels"] if not await _joined(client, ch, uid)]


@Client.on_chat_join_request()
async def _on_request(client, req):
    if any(c["id"] == req.chat.id for c in S["fsub_channels"]):
        await joinreqs.update_one(
            {"chat": req.chat.id, "uid": req.from_user.id},
            {"$set": {"t": time.time(), "member": False}},  # a fresh request, not a member yet
            upsert=True,
        )


@Client.on_chat_member_updated()
async def _on_member(client, upd):
    """When someone leaves or is removed, forget the old join request so the join message is shown again."""
    if not any(c["id"] == upd.chat.id for c in S["fsub_channels"]):
        return
    new, old = upd.new_chat_member, upd.old_chat_member
    who = new or old
    if who and who.user and (new is None or new.status in GONE):
        await joinreqs.delete_one({"chat": upd.chat.id, "uid": who.user.id})
