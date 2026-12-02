"""/broadcast: send any message to all, premium or free users. Blocked users are flagged and skipped next time."""
import asyncio
import time

from pyrogram import Client, filters
from pyrogram.errors import FloodWait

from database import users
from helpers import ADMIN, fmt_duration, kb, log, mention
from plugins.router import action, clear_state, set_state

BC = {"running": False, "stop": False, "pending": {}}
DEAD = ("UserIsBlocked", "InputUserDeactivated", "UserDeactivated", "UserDeactivatedBan", "PeerIdInvalid", "ChatWriteForbidden")


def _filter(aud):
    f = {"blocked": {"$ne": True}, "banned": {"$ne": True}}
    if aud == "premium":
        f["premium_until"] = {"$gt": time.time()}
    elif aud == "free":
        f["$or"] = [{"premium_until": {"$lte": time.time()}}, {"premium_until": {"$exists": False}}]
    return f


@Client.on_message(filters.command("broadcast") & filters.private & ADMIN)
async def _cmd(client, m):
    if BC["running"]:
        return await m.reply("⚠️ A broadcast is already running.")
    set_state(m.from_user.id, "bc_msg")
    await m.reply("📢 Send the message you want to broadcast (text, photo, video, file...).\n\n/cancel - cancel this process.")


@action("bc_msg")
async def _a_msg(client, m, st):
    clear_state(m.from_user.id)
    BC["pending"][m.from_user.id] = (m.chat.id, m.id)
    n = {a: await users.count_documents(_filter(a)) for a in ("all", "premium", "free")}
    await m.reply(
        f"Who should receive this message?\n\n👥 All: <b>{n['all']}</b>\n💎 Premium: <b>{n['premium']}</b>\n🆓 Free: <b>{n['free']}</b>",
        quote=True, reply_markup=kb([[("👥 All Users", "bc:go:all", "success")], [("💎 Premium Only", "bc:go:premium", "primary")],
                                     [("🆓 Free Users Only", "bc:go:free", "primary")], [("❌ Cancel", "bc:no", "danger")]]))


@Client.on_callback_query(filters.regex(r"^bc:") & ADMIN)
async def _cb(client, q):
    p = q.data.split(":")
    uid = q.from_user.id
    if p[1] == "stop":
        BC["stop"] = True
        return await q.answer("Stopping...")
    if p[1] == "no":
        BC["pending"].pop(uid, None)
        await q.answer()
        return await q.message.edit_text("❌ Broadcast cancelled.")
    src = BC["pending"].pop(uid, None)
    if not src:
        return await q.answer("Expired. Send /broadcast again.", show_alert=True)
    if BC["running"]:
        return await q.answer("A broadcast is already running.", show_alert=True)
    await q.answer()
    BC.update(running=True, stop=False)
    asyncio.create_task(_run(client, q.message, src, p[2], uid, q.from_user.first_name))


async def _send(client, uid, src):
    for _ in range(3):
        try:
            await client.copy_message(uid, src[0], src[1])
            return "ok"
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
        except Exception as e:
            if e.__class__.__name__ in DEAD:
                await users.update_one({"_id": uid}, {"$set": {"blocked": True}})
                return "blocked"
            return "failed"
    return "failed"


async def _run(client, status, src, aud, by_id, by_name):
    stop_btn = kb([[("⛔ Stop", "bc:stop", "danger")]])
    t0, last, sent, blocked, failed = time.time(), 0.0, 0, 0, 0
    try:
        total = await users.count_documents(_filter(aud))
        async for u in users.find(_filter(aud), {"_id": 1}):
            if BC["stop"]:
                break
            r = await _send(client, u["_id"], src)
            sent += r == "ok"
            blocked += r == "blocked"
            failed += r == "failed"
            if time.time() - last > 4:
                last = time.time()
                try:
                    await status.edit_text(f"📢 <b>Broadcasting...</b>\n\n✅ Sent: {sent}\n🚫 Blocked: {blocked}\n❌ Failed: {failed}\n"
                                           f"📊 {sent + blocked + failed} / {total}", reply_markup=stop_btn)
                except Exception:
                    pass
            await asyncio.sleep(0.05)  # about 20 messages per second, safe for Telegram limits
        took = fmt_duration(time.time() - t0)
        head = "⛔ <b>Broadcast stopped</b>" if BC["stop"] else "✅ <b>Broadcast finished</b>"
        text = f"{head}\n\n✅ Sent: {sent}\n🚫 Blocked (skipped next time): {blocked}\n❌ Failed: {failed}\n⏱ Time: {took}"
        try:
            await status.edit_text(text)
        except Exception:
            await client.send_message(status.chat.id, text)
        await log(client, f"#BROADCAST\n📢 By {mention(by_id, by_name)} | audience: {aud}\n✅ {sent} | 🚫 {blocked} | ❌ {failed} | ⏱ {took}")
    finally:
        BC.update(running=False, stop=False)
