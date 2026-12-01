import time

from pyrogram import Client, filters

import config
from database import S, add_premium, ensure_user, get_user, is_premium, tokens
from helpers import ADMIN, BOT, START, kb, log, mention, send_ui, fmt_duration
from plugins.delivery import process_payload
from datetime import datetime
from helpers import IST


def _home_rows(uid):
    rows = [[("🆘 Help", "help"), ("ℹ️ About", "about")]]
    if S["refer_on"]:
        rows.append([("👥 Refer and Earn Premium", "refer")])
    if uid in config.ADMINS:
        rows.append([("⚙️ Settings", "s:main")])
    return rows


def _welcome(user):
    return (f"Hey {mention(user.id, user.first_name)},\n\n"
            "I am a permanent file store bot and users can access stored messages by using a "
            "shareable link given by me.\n\n<i>To know more click help button.</i>")


async def _register(client, user, arg):
    doc, new = await ensure_user(user)
    if new:
        await log(client, f"👤 <b>New user</b>\n{mention(user.id, user.first_name)} <code>{user.id}</code>")
        if arg.startswith("ref_") and S["refer_on"]:
            try:
                ref = int(arg[4:])
            except ValueError:
                ref = 0
            if ref and ref != user.id and await get_user(ref):
                await add_premium(ref, int(S["refer_days"]) * 86400)
                try:
                    await client.send_message(ref, f"🎉 Someone joined with your link. You got <b>{S['refer_days']} day(s)</b> of premium!")
                except Exception:
                    pass
    return doc


@Client.on_message(filters.command("start") & filters.private)
async def start(client, m):
    user = m.from_user
    arg = m.command[1] if len(m.command) > 1 else ""
    await _register(client, user, arg)
    if arg.startswith("verify_"):
        tok = await tokens.find_one({"_id": arg[7:]})
        if not tok or tok["uid"] != user.id or tok.get("used"):
            return await m.reply("❌ This verification link is invalid or already used.")
        if time.time() - tok["t"] < config.MIN_VERIFY_SECS:
            return await m.reply("❌ Verification failed. Open the verify link and complete all the steps on the page.")
        from plugins.verify import complete
        return await complete(client, tok)
    if arg and not arg.startswith("ref_"):
        return await process_payload(client, user.id, m.chat.id, arg)
    await send_ui(client, m.chat.id, _welcome(user), kb(_home_rows(user.id)))


@Client.on_message(filters.command("ping") & filters.private)
async def _ping(client, m):
    t = time.time()
    r = await m.reply("🏓 Pinging...")
    ms = (time.time() - t) * 1000
    await r.edit_text(f"🏓 <b>Pong!</b>\n\nPing: <b>{ms:.0f} ms</b>\nUptime: <b>{fmt_duration(time.time() - START)}</b>")


@Client.on_message(filters.command("id") & filters.private)
async def _id(client, m):
    await m.reply(f"Your Telegram ID: <code>{m.from_user.id}</code>")


@Client.on_message(filters.command("myplan") & filters.private)
async def _myplan(client, m):
    u = await get_user(m.from_user.id) or {}
    until = u.get("premium_until", 0)
    if until > time.time():
        when = datetime.fromtimestamp(until, IST).strftime("%d %b %Y, %I:%M %p")
        text = f"💎 <b>Premium active</b>\n\nValid till: <b>{when} IST</b>\nTime left: <b>{fmt_duration(until - time.time())}</b>"
        return await m.reply(text)
    rows = [[("💸 Buy Premium", "buy")]] if S["premium_on"] and S["plans"] else []
    await m.reply("You don't have an active premium plan.", reply_markup=kb(rows) if rows else None)


@Client.on_callback_query(filters.regex(r"^help$"))
async def _help(client, q):
    text = ("<b>Commands</b>\n\n/start - check I am alive\n/id - get your Telegram ID\n"
            "/myplan - your premium plan details\n/redeem - redeem a premium code\n/ping - check bot speed\n")
    if q.from_user.id in config.ADMINS:
        text += ("\n<b>Admin</b>\n/link - store a single message or file\n"
                 "/batch - store multiple messages from a channel\n"
                 "/custom_batch - store random messages one by one\n"
                 "/multiple_batch - store multiple random messages at once\n"
                 "/special_link - link with its own settings\n"
                 "/createcode - create premium redeem codes\n/settings - bot settings")
    await q.answer()
    await q.message.reply(text)


@Client.on_callback_query(filters.regex(r"^about$"))
async def _about(client, q):
    await q.answer()
    await q.message.reply(f"🤖 <b>@{BOT['username']}</b>\nA permanent file store bot with shareable links.")


@Client.on_callback_query(filters.regex(r"^refer$"))
async def _refer(client, q):
    if not S["refer_on"]:
        return await q.answer("Referral is disabled.", show_alert=True)
    await q.answer()
    await q.message.reply(
        f"👥 <b>Refer and Earn</b>\n\nShare your link. For every new user who joins with it you get "
        f"<b>{S['refer_days']} day(s)</b> of free premium.\n\n<code>https://t.me/{BOT['username']}?start=ref_{q.from_user.id}</code>")
