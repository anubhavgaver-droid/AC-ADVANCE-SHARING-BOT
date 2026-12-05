import io
import secrets
import time
import urllib.parse
from datetime import datetime

import qrcode
from pyrogram import Client, filters

import config
from database import S, add_premium, codes, get_user
from helpers import ADMIN, IST, Copy, all_admins, fmt_duration, kb, log, mention, send_ui
from plugins.router import action, clear_state, set_state


def days_label(d):
    return f"{d} Day{'s' if d != 1 else ''}"


def _qr(upi, name, amount):
    uri = (f"upi://pay?pa={urllib.parse.quote(upi, safe='@')}&pn={urllib.parse.quote(name or 'Premium')}"
           f"&am={amount}&cu=INR&tn=Premium")
    bio = io.BytesIO()
    bio.name = "upi.png"
    qrcode.make(uri).save(bio, "PNG")
    bio.seek(0)
    return bio


@Client.on_callback_query(filters.regex(r"^buy$"))
async def buy(client, q):
    if not S["premium_on"] or not S["plans"]:
        return await q.answer("Premium is not available right now.", show_alert=True)
    lines = "\n".join(f"• {days_label(p['days'])} — ₹{p['price']}" for p in S["plans"])
    rows = [[(f"{days_label(p['days'])} - ₹{p['price']}", f"plan:{i}")] for i, p in enumerate(S["plans"])]
    await q.answer()
    head = (S["premium_msg"] + "\n\n") if S["premium_msg"] else ""
    await send_ui(client, q.message.chat.id, f"{head}💎 <b>Choose your plan</b>\n\n{lines}", kb(rows), "premium")


@Client.on_callback_query(filters.regex(r"^plan:(\d+)$"))
async def plan(client, q):
    i = int(q.matches[0].group(1))
    if i >= len(S["plans"]) or not S["upi_id"]:
        return await q.answer("Payment is not set up yet. Please contact the admin.", show_alert=True)
    p = S["plans"][i]
    set_state(q.from_user.id, "pay_ss", plan=i)
    await q.answer()
    await client.send_photo(
        q.message.chat.id, _qr(S["upi_id"], S["upi_name"], p["price"]),
        caption=(f"💳 <b>{days_label(p['days'])} — ₹{p['price']}</b>\n\nUPI ID: <code>{S['upi_id']}</code>\n"
                 "Scan the QR or pay to the UPI ID, then send your payment screenshot here.\n\n/cancel - cancel this process."),
        reply_markup=kb([[("📋 Copy UPI ID", Copy(S["upi_id"]))]]))


@action("pay_ss")
async def a_pay(client, m, st):
    if not (m.photo or (m.document and (m.document.mime_type or "").startswith("image/"))):
        return await m.reply("Please send your payment screenshot as an image.")
    clear_state(m.from_user.id)
    if st["plan"] >= len(S["plans"]):
        return await m.reply("This plan is no longer available.")
    p, u = S["plans"][st["plan"]], m.from_user
    cap = (f"#PAYMENT_REQUEST\n💳 <b>Payment request</b>\n\nUser: {mention(u.id, u.first_name)}\nID: <code>{u.id}</code>\n"
           f"Plan: {days_label(p['days'])} — ₹{p['price']}")
    markup = kb([[("✅ Approve", f"pok:{u.id}:{p['days']}", "success"), ("❌ Reject", f"pno:{u.id}", "danger")]])
    dest = S["log_channel"] or config.LOG_CHANNEL
    for t in ([dest] if dest else all_admins()):
        try:
            await m.copy(t, caption=cap, reply_markup=markup)
        except Exception:
            pass
    await m.reply("✅ Screenshot received. You will get premium as soon as the admin approves it.")


async def _close(q, note):
    base = q.message.caption.html if q.message.caption else ""
    try:
        await q.message.edit_caption(f"{base}\n\n{note}", reply_markup=None)
    except Exception:
        pass


@Client.on_callback_query(filters.regex(r"^pok:(\d+):(\d+)$") & ADMIN)
async def pay_ok(client, q):
    uid, days = int(q.matches[0].group(1)), int(q.matches[0].group(2))
    until = await add_premium(uid, days * 86400)
    when = datetime.fromtimestamp(until, IST).strftime("%d %b %Y, %I:%M %p")
    try:
        await client.send_message(uid, f"🎉 <b>Premium activated!</b>\nValid till: <b>{when} IST</b>")
    except Exception:
        pass
    await _close(q, f"✅ Approved by {q.from_user.first_name}")
    await q.answer("Approved")


@Client.on_callback_query(filters.regex(r"^pno:(\d+)$") & ADMIN)
async def pay_no(client, q):
    try:
        await client.send_message(int(q.matches[0].group(1)), "❌ Your payment could not be verified. Contact the admin if this is a mistake.")
    except Exception:
        pass
    await _close(q, f"❌ Rejected by {q.from_user.first_name}")
    await q.answer("Rejected")


# ---------------------------------------------------------------- redeem codes
@Client.on_message(filters.command("createcode") & filters.private & ADMIN)
async def create_code(client, m):
    try:
        days = int(m.command[1])
        n = int(m.command[2]) if len(m.command) > 2 else 1
    except (IndexError, ValueError):
        return await m.reply("Usage: <code>/createcode days [count]</code>\nExample: <code>/createcode 30 5</code>")
    out = []
    for _ in range(min(n, 50)):
        c = secrets.token_hex(4).upper()
        await codes.insert_one({"_id": c, "days": days, "used": False})
        out.append(f"<code>{c}</code>")
    await m.reply(f"✅ {len(out)} code(s) for {days_label(days)}:\n\n" + "\n".join(out))


@Client.on_message(filters.command("redeem") & filters.private)
async def redeem(client, m):
    if len(m.command) < 2:
        return await m.reply("Usage: <code>/redeem CODE</code>")
    r = await codes.find_one_and_update({"_id": m.command[1].strip().upper(), "used": False}, {"$set": {"used": True, "by": m.from_user.id}})
    if not r:
        return await m.reply("❌ Invalid or already used code.")
    until = await add_premium(m.from_user.id, r["days"] * 86400)
    await log(client, f"#REDEEM\n🎟 Code <code>{r['_id']}</code> ({r['days']} days) redeemed by {mention(m.from_user.id, m.from_user.first_name)} <code>{m.from_user.id}</code>")
    when = datetime.fromtimestamp(until, IST).strftime("%d %b %Y, %I:%M %p")
    await m.reply(f"🎉 <b>Premium activated!</b>\nValid till: <b>{when} IST</b>")
