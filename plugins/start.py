import asyncio
import time
import urllib.parse

from pyrogram import Client, filters

import config
from database import S, add_premium, ensure_user, get_user, is_premium, tokens
from helpers import ADMIN, BOT, Copy, START, fmt_duration, is_admin, kb, log, mention, send_ui, show
from plugins.delivery import process_payload
from datetime import datetime
from helpers import IST


def _home_rows(uid):
    rows = [[("🆘 Help", "help"), ("ℹ️ About", "about")], [("✨ Features", "features")]]
    if S["refer_on"]:
        rows.append([("👥 Refer and Earn Premium", "refer")])
    if is_admin(uid):
        rows.append([("⚙️ Settings", "s:main")])
    return rows


def _welcome(user):
    return (f"Hey {mention(user.id, user.first_name)},\n\n"
            "I am a permanent file store bot and users can access stored messages by using a "
            "shareable link given by me.\n\n<i>To know more click help button.</i>")


async def start_sticker(client, chat_id):
    """Sticker first, deleted after the time you set, then the welcome message appears."""
    ss = S["start_sticker"]
    if not (ss["on"] and ss["file_id"]):
        return
    try:
        sticker = await client.send_sticker(chat_id, ss["file_id"])
        await asyncio.sleep(float(ss["secs"]))
        await sticker.delete()
    except Exception as e:
        print("start sticker failed:", e.__class__.__name__, e)


async def _register(client, user, arg):
    doc, new = await ensure_user(user)
    if doc.get("blocked"):
        from database import users as _users
        await _users.update_one({"_id": user.id}, {"$set": {"blocked": False}})
    if new:
        await log(client, f"#NEW_USER\n👤 <b>New user</b>\n{mention(user.id, user.first_name)} <code>{user.id}</code>")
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
        ref = tok.get("went") or (tok["t"] if tok.get("direct") else None)
        if not ref:
            return await m.reply("❌ Verification failed. Tap the Verify button and complete the steps on the page.")
        if time.time() - ref < config.MIN_VERIFY_SECS:
            return await m.reply("❌ Verification failed. Please complete the steps on the page first.")
        from plugins.verify import complete
        return await complete(client, tok)
    if arg and not arg.startswith("ref_"):
        return await process_payload(client, user.id, m.chat.id, arg)
    await start_sticker(client, m.chat.id)
    await send_ui(client, m.chat.id, _welcome(user), kb(_home_rows(user.id)), "start")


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


def _help_text(uid):
    text = ("🆘 <b>Help</b>\n\n/start - check I am alive\n/id - get your Telegram ID\n/myplan - your premium plan details\n"
            "/redeem - redeem a premium code\n/ping - check bot speed\n")
    if is_admin(uid):
        text += ("\n<b>Admin</b>\n/link - store a single message or file\n/batch - store messages from a channel (first and last)\n"
                 "/custom_batch - store random messages one by one\n/multiple_batch - store multiple random messages at once\n"
                 "/special_link - create, modify or delete a special link\n/mylinks - your links and their stats\n"
                 "/maintenance - maintenance mode on or off\n/createcode - create premium redeem codes\n"
                 "/ban, /unban, /banlist - manage banned users\n/broadcast - send a message to users\n"
                 "/settings - bot settings\n/dbinfo - database status")
    return text


FEATURES = (
    "✨ <b>Features</b>\n\n<b>How links are stored</b>\n"
    "• /link and /batch: the link itself holds the channel and message IDs as signed base64. Nothing is saved in the database.\n"
    "• /custom_batch, /multiple_batch, /special_link: the file list is saved in MongoDB and the link holds a long random code.\n"
    "• Files stay in your Database Channel and the bot copies them to users.\n\n"
    "<b>Access</b>\n• Token verification by shortener or Monetag ads, 1/1, 1/2 or 1/3 steps, free time after the last step, "
    "progress resets at midnight (IST).\n• Premium plans with UPI QR and screenshot approval, redeem codes, refer and earn, free usage limit.\n"
    "• Force subscribe: direct join or join request, many channels.\n\n"
    "<b>Delivery</b>\n• Auto delete with Get File Again, protect content, custom caption and buttons, cancel while sending.\n"
    "• Permanent links through your redirector.\n• Thumbnail for every screen, log channel, admin settings panel.\n"
    "• Broadcast, ban / unban and anti-spam.")


async def _about_text():
    import importlib.metadata as md
    import platform

    import database
    fw = None
    for pkg, label in (("kurigram", "Kurigram"), ("pyrofork", "Pyrofork"), ("pyrogram", "Pyrogram")):
        try:
            fw = f"{label} {md.version(pkg)}"
            break
        except Exception:
            continue
    if not fw:
        import pyrogram
        fw = f"Pyrogram {pyrogram.__version__}"
    try:
        mongo = f"MongoDB {(await database.db.command('buildInfo')).get('version', '')}".strip()
    except Exception:
        mongo = "MongoDB"
    try:
        driver = f" (Motor {md.version('motor')})"
    except Exception:
        driver = ""
    return (f"ℹ️ <b>About</b>\n\nBot: @{BOT['username']}\nVersion: <b>{config.VERSION}</b>\n"
            f"Database: <b>{mongo}</b>{driver}\nPython: <b>{platform.python_version()}</b>\n"
            f"Framework: <b>{fw}</b>\nUptime: <b>{fmt_duration(time.time() - START)}</b>")


@Client.on_callback_query(filters.regex(r"^(home|help|about|features)$"))
async def _nav(client, q):
    key, uid = q.data, q.from_user.id
    if key == "home":
        text, markup = _welcome(q.from_user), kb(_home_rows(uid))
        key = "start"
    else:
        text = {"help": _help_text(uid), "features": FEATURES}.get(key) or await _about_text()
        markup = kb([[("« Back", "home")]])
    await q.answer()
    await show(client, q.message, key, text, markup)


@Client.on_callback_query(filters.regex(r"^refer$"))
async def _refer(client, q):
    if not S["refer_on"]:
        return await q.answer("Referral is disabled.", show_alert=True)
    await q.answer()
    link = f"https://t.me/{BOT['username']}?start=ref_{q.from_user.id}"
    await q.message.reply(
        f"👥 <b>Refer and Earn</b>\n\nShare your link. For every new user who joins with it you get "
        f"<b>{S['refer_days']} day(s)</b> of free premium.\n\n<code>{link}</code>",
        reply_markup=kb([[("📋 Copy Referral Link", Copy(link))],
                         [("♻️ Share Link", "https://t.me/share/url?url=" + urllib.parse.quote(link))]]))
