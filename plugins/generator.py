import asyncio
import secrets
import time
import urllib.parse

from pyrogram import Client, filters
from pyrogram.errors import FloodWait
from pyrogram.enums import ChatMemberStatus
from pyrogram.types import KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove

from database import links
from helpers import (ADMIN, db_channel, edit_ui, encode_payload, fmt_duration, fwd_info, kb, make_link,
                     parse_duration, parse_post_link)
from plugins.router import action, clear_state, set_state

CANCEL_LINE = "\n\n/cancel - cancel this process."
KEYS = ReplyKeyboardMarkup([[KeyboardButton("❌"), KeyboardButton("✅")]], resize_keyboard=True)


async def _say(m, st, text, **kw):
    """Replies and remembers the message, so the chat can be cleaned up when the link is ready."""
    r = await m.reply(text, **kw)
    st.setdefault("trash", []).append(r.id)
    return r


async def _cleanup(client, chat_id, st):
    """Deletes the prompts, the files the admin sent and the helper replies. Only the link message stays."""
    ids = list(dict.fromkeys(st.get("trash", [])))
    for i in range(0, len(ids), 100):
        try:
            await client.delete_messages(chat_id, ids[i:i + 100])
        except Exception:
            pass


async def _need_db(m):
    if db_channel():
        return True
    await m.reply("⚠️ Set the Database Channel first: /settings → Database Channel.")
    return False


def _link_view(payload, code=None, total=None):
    url = make_link(payload)
    rows = [[("🔗 Open Link", url), ("♻️ Share URL", "https://t.me/share/url?url=" + urllib.parse.quote(url))]]
    if code:
        rows.append([("⚙️ Link Settings", f"sp:o:{code}")])
    count = f"\n\n📦 Total files: <b>{total}</b>" if total else ""
    return f"🔗 <b>Here is your link:</b>\n\n<code>{url}</code>{count}", kb(rows)


async def _finish(msg, uid, kind, payload=None, **data):
    """single / batch links carry everything inside the (signed) payload, lists are saved in the database."""
    try:
        code = None
        if payload is None:
            code = secrets.token_urlsafe(24)
            await links.insert_one({"_id": code, "type": kind, "owner": uid, "t": time.time(), **data})
            payload = encode_payload("l", code)
        total = len(data["ids"]) if "ids" in data else (1 if kind == "single" else None)
        text, markup = _link_view(payload, code if kind == "special" else None, total)
        await msg.reply(text, reply_markup=markup)
        try:
            await msg.delete()
        except Exception:
            pass
        return True
    except Exception as e:
        import traceback
        traceback.print_exc()
        err = f"❌ Could not create the link.\n<code>{e.__class__.__name__}: {str(e)[:300]}</code>"
        try:
            await msg.edit_text(err)
        except Exception:
            await msg.reply(err)
        return False


# ---------------------------------------------------------------- /link
@Client.on_message(filters.command("link") & filters.private & ADMIN)
async def c_link(client, m):
    if await _need_db(m):
        st = {"trash": []}
        set_state(m.from_user.id, "link", trash=st["trash"])
        await _say(m, st, "Send me your message which you want to store" + CANCEL_LINE)


@action("link")
async def a_link(client, m, st):
    clear_state(m.from_user.id)
    wait = await m.reply("🔄 Processing...")
    try:
        c = await m.copy(db_channel())
    except Exception as e:
        return await wait.edit_text(f"❌ Could not save to the database channel.\n<code>{e}</code>")
    st["trash"].append(m.id)
    if await _finish(wait, m.from_user.id, "single", payload=encode_payload("s", abs(db_channel()), c.id)):
        await _cleanup(client, m.chat.id, st)


# ---------------------------------------------------------------- /batch (first + last message of a channel)
@Client.on_message(filters.command("batch") & filters.private & ADMIN)
async def c_batch(client, m):
    st = {"trash": []}
    set_state(m.from_user.id, "batch", step=1, trash=st["trash"])
    await _say(m, st, "Forward the <b>first</b> message from your channel (with forward tag) or send its post link." + CANCEL_LINE)


async def _end(client, m):
    chat, mid = fwd_info(m)
    if chat and mid:
        return chat.id, mid
    p = parse_post_link(m.text or m.caption)
    if p:
        try:
            return (await client.get_chat(p[0])).id, p[1]
        except Exception:
            return None
    return None


@action("batch")
async def a_batch(client, m, st):
    st["trash"].append(m.id)
    r = await _end(client, m)
    if not r:
        return await _say(m, st, "❌ Invalid link. Forward a message from the channel or send a valid post link.")
    ch, mid = r
    try:
        me = await client.get_chat_member(ch, "me")
        is_admin = me.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        is_admin = False
    if not is_admin:
        return await _say(m, st, "❌ Make me an admin in that channel first, then try again.")
    uid = m.from_user.id
    if st["step"] == 1:
        st.update(step=2, ch=ch, first=mid)
        return await _say(m, st, "Now forward the <b>last</b> message from the same channel (or send its post link)." + CANCEL_LINE)
    if ch != st["ch"]:
        return await _say(m, st, "❌ Both messages must be from the same channel.")
    clear_state(uid)
    a, b = sorted((st["first"], mid))
    wait = await m.reply("🔄 Processing...")
    if await _finish(wait, uid, "batch", payload=encode_payload("b", abs(ch), a, b)):
        await _cleanup(client, m.chat.id, st)


# ---------------------------------------------------------------- custom / multiple batch + special link
@Client.on_message(filters.command(["custom_batch", "multiple_batch", "special_link"]) & filters.private & ADMIN)
async def c_collect(client, m):
    if not await _need_db(m):
        return
    kind = {"custom_batch": "custom", "multiple_batch": "multiple", "special_link": "special"}[m.command[0].lower()]
    st = {"trash": []}
    set_state(m.from_user.id, "collect", kind=kind, items=[], inflight=0, last=0.0,
              lock=asyncio.Lock(), finishing=False, trash=st["trash"])
    await _say(m, st,
        "Send me your messages which you want to store...\n"
        + ("You can send multiple messages at once.\n\n" if kind != "custom" else "Send them one by one.\n\n")
        + "Send ✅ to finish.\nSend ❌ to cancel.\n\n⏱ Auto-cancel after ten minutes of inactivity.",
        reply_markup=KEYS)


async def _settle(st):
    """Waits until every message already sent has been saved (nothing in progress, nothing new for ~2s)."""
    for _ in range(180):
        await asyncio.sleep(0.7)
        if st["inflight"] == 0 and time.time() - st["last"] > 2:
            return


@action("collect")
async def a_collect(client, m, st):
    uid, txt = m.from_user.id, (m.text or "").strip()
    if txt == "❌":
        clear_state(uid)
        st["trash"].append(m.id)
        await _cleanup(client, m.chat.id, st)
        return await m.reply("❌ Process cancelled.", reply_markup=ReplyKeyboardRemove())
    if txt == "✅":
        st["trash"].append(m.id)
        if st["finishing"]:
            return
        if not st["items"] and st["inflight"] == 0:
            return await m.reply("Send at least one message first.")
        st["finishing"] = True
        wait = await m.reply("🔄 Counting your files...", reply_markup=ReplyKeyboardRemove())
        await _settle(st)
        clear_state(uid)
        ids = [saved for _, saved in sorted(st["items"])]  # original send order
        if not ids:
            return await wait.edit_text("❌ No file could be saved. Try again.")
        if await _finish(wait, uid, st["kind"], channel=db_channel(), ids=ids):
            await _cleanup(client, m.chat.id, st)
        return
    st["inflight"] += 1
    st["last"] = time.time()
    try:
        for _ in range(3):
            try:
                async with st["lock"]:  # one copy at a time keeps order and avoids flood limits
                    c = await m.copy(db_channel())
                st["items"].append((m.id, c.id))
                st["trash"].append(m.id)
                break
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
        else:
            await m.reply("❌ Could not save this message (too many requests). Send it again.")
    except Exception as e:
        await m.reply(f"❌ Could not save this message.\n<code>{e}</code>")
    finally:
        st["inflight"] -= 1
        st["last"] = time.time()
    if st["kind"] == "custom":
        await _say(m, st, f"✅ Saved ({len(st['items'])})", quote=True)


# ---------------------------------------------------------------- special link settings
def _sp_panel(doc):
    code = doc["_id"]
    v = "Skip" if doc.get("verify") == "off" else "Default"
    p = {None: "Default", True: "ON", False: "OFF"}[doc.get("protect")]
    a = "Default" if doc.get("autodel") is None else ("OFF" if doc["autodel"] == 0 else fmt_duration(doc["autodel"]))
    text = (f"⚙️ <b>Special Link Settings</b>\n\n<code>{make_link(encode_payload('l', code))}</code>\n\n"
            "These settings work only for this link. “Default” follows the main settings.")
    rows = [[(f"🔐 Verification: {v}", f"sp:v:{code}")], [(f"🔒 Protect Content: {p}", f"sp:p:{code}")],
            [(f"♻️ Auto Delete: {a}", f"sp:a:{code}")], [("🗑 Delete Link", f"sp:x:{code}")],
            [("« Back", f"sp:b:{code}")]]
    return text, kb(rows)


@Client.on_callback_query(filters.regex(r"^sp:(\w):(.+)$") & ADMIN)
async def sp_cb(client, q):
    op, code = q.matches[0].group(1), q.matches[0].group(2)
    doc = await links.find_one({"_id": code})
    if not doc:
        return await q.answer("Link not found.", show_alert=True)
    if op == "b":
        text, markup = _link_view(encode_payload("l", code), code, len(doc.get("ids", [])))
        await q.answer()
        return await edit_ui(q.message, text, markup)
    if op == "x":
        await links.delete_one({"_id": code})
        await q.answer()
        return await q.message.edit_text("🗑 Link deleted.")
    if op == "a":
        set_state(q.from_user.id, "sp_ad", code=code, panel=(q.message.chat.id, q.message.id))
        await q.answer()
        return await q.message.reply("Send the auto delete time for this link (e.g. 10m, 1h), <code>0</code> to turn it off, "
                                      "or <code>default</code>." + CANCEL_LINE)
    if op == "v":
        doc["verify"] = None if doc.get("verify") == "off" else "off"
        await links.update_one({"_id": code}, {"$set": {"verify": doc["verify"]}})
    elif op == "p":
        doc["protect"] = {None: True, True: False, False: None}[doc.get("protect")]
        await links.update_one({"_id": code}, {"$set": {"protect": doc["protect"]}})
    elif op == "o":
        pass
    text, markup = _sp_panel(doc)
    await edit_ui(q.message, text, markup)
    await q.answer()


@action("sp_ad")
async def a_sp_ad(client, m, st):
    t = (m.text or "").strip().lower()
    val = None if t == "default" else (0 if t in ("0", "off") else parse_duration(t))
    if t != "default" and val is None:
        return await m.reply("❌ Invalid time. Try 10m, 1h, 1d.")
    if val == -1:
        return await m.reply("❌ Use a duration like 30m or 2h.")
    clear_state(m.from_user.id)
    await links.update_one({"_id": st["code"]}, {"$set": {"autodel": val}})
    doc = await links.find_one({"_id": st["code"]})
    text, markup = _sp_panel(doc)
    try:
        await client.edit_message_text(st["panel"][0], st["panel"][1], text, reply_markup=markup)
    except Exception:
        pass
    await m.reply("✅ Saved.")
