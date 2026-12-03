"""Ban / unban and anti-spam. Runs before every other handler (group -1)."""
import html
import re
import time
from collections import defaultdict, deque

from pyrogram import Client, filters

from database import S, users
from helpers import ADMIN, is_admin, log, mention

BANNED: set = set()
HITS = defaultdict(deque)
MUTED: dict = {}
NOTICE: dict = {}
_loaded = False


async def ensure():
    global _loaded
    if _loaded:
        return
    _loaded = True
    async for u in users.find({"banned": True}, {"_id": 1}):
        BANNED.add(u["_id"])


async def check(uid):
    """None = ok, 'banned', 'muted' (silent) or 'muted_new' (just got muted)."""
    await ensure()
    if is_admin(uid):
        return None
    if S["maintenance"]["on"]:
        return "maintenance"
    if uid in BANNED:
        return "banned"
    a = S["antispam"]
    if not a["on"]:
        return None
    t = time.time()
    if MUTED.get(uid, 0) > t:
        return "muted"
    dq = HITS[uid]
    dq.append(t)
    while dq and t - dq[0] > a["window"]:
        dq.popleft()
    if len(dq) > a["limit"]:
        MUTED[uid] = t + a["mute"]
        dq.clear()
        return "muted_new"
    return None


def _notice_due(uid, gap=60):
    t = time.time()
    if t - NOTICE.get(uid, 0) > gap:
        NOTICE[uid] = t
        return True
    return False


@Client.on_message(filters.private, group=-1)
async def _guard_msg(client, m):
    if not m.from_user:
        return
    r = await check(m.from_user.id)
    if not r:
        return
    if r == "maintenance":
        if _notice_due(m.from_user.id, 20):
            await m.reply(S["maintenance"]["msg"])
    elif r == "banned" and _notice_due(m.from_user.id):
        await m.reply("🚫 You are banned from using this bot.")
    elif r == "muted_new":
        await m.reply(f"⏳ Too many requests. Please wait {S['antispam']['mute']} seconds.")
    m.stop_propagation()


@Client.on_callback_query(group=-1)
async def _guard_cb(client, q):
    r = await check(q.from_user.id)
    if not r:
        return
    if r == "maintenance":
        await q.answer(re.sub(r"<[^>]+>", "", S["maintenance"]["msg"])[:190], show_alert=True)
    elif r == "banned":
        await q.answer("🚫 You are banned from using this bot.", show_alert=True)
    else:
        await q.answer("⏳ Too many requests. Slow down.", show_alert=(r == "muted_new"))
    q.stop_propagation()


# ---------------------------------------------------------------- maintenance
async def set_maintenance(client, on, user):
    S["maintenance"]["on"] = bool(on)
    await S.save()
    await log(client, f"#MAINTENANCE_{'ON' if on else 'OFF'}\n🛠 Maintenance mode {'enabled' if on else 'disabled'} by "
                      f"{mention(user.id, user.first_name)}")


@Client.on_message(filters.command("maintenance") & filters.private & ADMIN)
async def _maintenance(client, m):
    arg = m.command[1].lower() if len(m.command) > 1 else ""
    if arg not in ("on", "off"):
        return await m.reply(f"🛠 Maintenance is <b>{'ON' if S['maintenance']['on'] else 'OFF'}</b>.\n\n"
                             "Use <code>/maintenance on</code> or <code>/maintenance off</code>.\nAdmins can always use the bot.")
    await set_maintenance(client, arg == "on", m.from_user)
    await m.reply("🛠 Maintenance mode is now <b>ON</b>. Only admins can use the bot." if arg == "on"
                  else "✅ Maintenance mode is now <b>OFF</b>. Everyone can use the bot again.")


# ---------------------------------------------------------------- ban / unban
async def do_ban(client, uid, reason, by_id, by_name):
    if is_admin(uid):
        return "admin"
    await users.update_one({"_id": uid}, {"$set": {"banned": True, "ban_reason": reason, "banned_at": time.time(),
                                                   "banned_by": by_id}}, upsert=True)
    BANNED.add(uid)
    why = f"\nReason: {html.escape(reason)}" if reason else ""
    try:
        await client.send_message(uid, "🚫 You have been banned from using this bot." + why)
    except Exception:
        pass
    await log(client, f"#USER_BANNED\n🚫 <code>{uid}</code> banned by {mention(by_id, by_name)}{why}")
    return "ok"


async def do_unban(client, uid, by_id, by_name):
    r = await users.update_one({"_id": uid}, {"$set": {"banned": False}})
    was = uid in BANNED or bool(r.modified_count)
    BANNED.discard(uid)
    if was:
        try:
            await client.send_message(uid, "✅ You can use the bot again.")
        except Exception:
            pass
        await log(client, f"#USER_UNBANNED\n✅ <code>{uid}</code> unbanned by {mention(by_id, by_name)}")
    return was


async def banned_list(limit=60):
    return [u async for u in users.find({"banned": True}).limit(limit)]


def _uid(m):
    p = m.command[1:] if m.command else []
    return (int(p[0]), " ".join(p[1:])) if p and p[0].lstrip("-").isdigit() else (None, "")


@Client.on_message(filters.command("ban") & filters.private & ADMIN)
async def _ban(client, m):
    uid, reason = _uid(m)
    if not uid:
        return await m.reply("Usage: <code>/ban user_id [reason]</code>")
    r = await do_ban(client, uid, reason, m.from_user.id, m.from_user.first_name)
    await m.reply("❌ Admins cannot be banned." if r == "admin" else f"🚫 <code>{uid}</code> is banned.")


@Client.on_message(filters.command("unban") & filters.private & ADMIN)
async def _unban(client, m):
    uid, _ = _uid(m)
    if not uid:
        return await m.reply("Usage: <code>/unban user_id</code>")
    ok = await do_unban(client, uid, m.from_user.id, m.from_user.first_name)
    await m.reply(f"✅ <code>{uid}</code> is unbanned." if ok else "This user was not banned.")


@Client.on_message(filters.command("banlist") & filters.private & ADMIN)
async def _banlist(client, m):
    rows = await banned_list()
    if not rows:
        return await m.reply("No banned users.")
    lines = [f"<code>{u['_id']}</code>" + (f" - {html.escape(u['ban_reason'])}" if u.get("ban_reason") else "") for u in rows]
    await m.reply("🚫 <b>Banned users</b>\n\n" + "\n".join(lines))
