import asyncio
import time

import config

from pyrogram import Client, filters
from pyrogram.errors import FloodWait

import helpers
import plugins.fsub as fsub
import plugins.verify as verify
from database import S, deletes, is_premium, links, seen, tokens, users
from helpers import BOT, buttons_markup, fmt_duration, hash_pass, is_admin, kb, send_ui
from plugins.router import action, clear_state, set_state

CANCEL = set()


async def resolve_payload(payload):
    if payload.startswith("l_"):  # old short links
        return await links.find_one({"_id": payload[2:]})
    dec = helpers.decode_payload(payload)
    if not dec:
        return None
    kind, p = dec
    try:
        if kind == "l":
            doc = await links.find_one({"_id": p[0]})
            return doc if doc and doc.get("type") in ("custom", "multiple", "special") else None
        if kind == "s":
            return {"channel": -int(p[0]), "ids": [int(p[1])], "_key": helpers.link_key(payload)}
        if kind == "b":
            return {"channel": -int(p[0]), "from_id": int(p[1]), "to_id": int(p[2]), "_key": helpers.link_key(payload)}
    except (ValueError, IndexError):
        pass
    return None


UNLOCKED = {}  # (user, link code) -> time the password was entered (valid for 1 hour)


def _unlocked(uid, code):
    return time.time() - UNLOCKED.get((uid, code), 0) < 3600


@action("sl_unlock")
async def _a_unlock(client, m, st):
    link = await links.find_one({"_id": st["code"]})
    uid = m.from_user.id
    if not link:
        clear_state(uid)
        return await m.reply("❌ This link is invalid or has been removed.")
    if hash_pass(st["code"], (m.text or "").strip()) == link.get("passhash"):
        UNLOCKED[(uid, st["code"])] = time.time()
        clear_state(uid)
        try:
            await m.delete()  # the password does not stay in the chat
        except Exception:
            pass
        return await process_payload(client, uid, m.chat.id, st["payload"])
    st["tries"] = st.get("tries", 0) + 1
    if st["tries"] >= 5:
        clear_state(uid)
        return await m.reply("❌ Too many wrong attempts. Open the link again to retry.")
    await m.reply(f"❌ Wrong password. Try again ({5 - st['tries']} left).\n\n/cancel - cancel this process.")


async def process_payload(client, uid, chat_id, payload, bypass=False):
    link = await resolve_payload(payload)
    if not link:
        return await client.send_message(chat_id, "❌ This link is invalid or has been removed.")
    code = link.get("_id")
    if link.get("expire_at") and time.time() > link["expire_at"]:
        return await client.send_message(chat_id, "⌛ This link has expired.")
    if link.get("premium_only") and not is_admin(uid) and not await is_premium(uid):
        rows = [[("💸 Buy Premium", "buy")]] if S["premium_on"] and S["plans"] else []
        return await client.send_message(chat_id, "💎 <b>This link is for premium users only.</b>",
                                         reply_markup=kb(rows) if rows else None)
    if link.get("passhash") and not _unlocked(uid, code):
        set_state(uid, "sl_unlock", code=code, payload=payload, tries=0)
        return await client.send_message(chat_id, "🔒 <b>This link is password protected.</b>\n\nSend the password to continue."
                                                  "\n\n/cancel - cancel this process.")
    missing = await fsub.not_joined(client, uid)
    if missing:
        rows = [[(f"📢 Join {c['title']}", c["link"])] for c in missing if c.get("link")]
        rows.append([("🔄 Try Again", f"https://t.me/{BOT['username']}?start={payload}")])
        return await send_ui(client, chat_id, S["fsub_msg"], kb(rows), "fsub")
    try:
        if not bypass:
            g = await verify.gate(uid, link)
            if g:
                return await verify.send_prompt(client, chat_id, uid, g, payload)
        await deliver(client, uid, chat_id, link, payload)
    except Exception as e:
        if helpers.is_dead_user(e):  # the user blocked the bot: normal, just remember it (broadcasts skip them)
            await users.update_one({"_id": uid}, {"$set": {"blocked": True}})
            return
        import traceback
        traceback.print_exc()
        await helpers.log(client, f"#ERROR\n⚠️ Error for user <code>{uid}</code>: <code>{e.__class__.__name__}: {e}</code>")
        try:
            await client.send_message(chat_id, "⚠️ Something went wrong. Please try again in a moment.")
        except Exception:
            pass


async def _fetch(client, link):
    ids = link.get("ids") or list(range(link["from_id"], link["to_id"] + 1))
    out = []
    for i in range(0, len(ids), 100):
        got = await client.get_messages(link["channel"], ids[i:i + 100])
        got = got if isinstance(got, list) else [got]
        out += [g for g in got if g and not g.empty and not g.service]
    return out


async def _count_open(uid, link):
    """Opens and unique users per link, shown in /mylinks."""
    key = link.get("_id") or link.get("_key")
    if not key:
        return
    try:
        await links.update_one({"_id": key}, {"$inc": {"opens": 1}, "$set": {"last_open": time.time()}})
        await seen.insert_one({"_id": f"{key}:{uid}"})  # raises if this user already opened it
        await links.update_one({"_id": key}, {"$inc": {"uniq": 1}})
    except Exception:
        pass


async def deliver(client, uid, chat_id, link, payload):
    prog = await client.send_message(chat_id, "⏳ Please wait...", reply_markup=kb([[("❌ Cancel", "cx", "danger")]]))
    key = (chat_id, prog.id)
    try:
        msgs = await _fetch(client, link)
    except Exception:
        return await prog.edit_text("❌ Could not fetch the files. Please try again later.")
    total = len(msgs)
    protect = S["protect"] if link.get("protect") is None else link["protect"]
    markup, tmpl, sent = buttons_markup(), S["caption"], []
    for i, m in enumerate(msgs, 1):
        if key in CANCEL:
            break
        cap = None
        if tmpl and m.media:
            cap = tmpl.replace("{caption}", m.caption.html if m.caption else "")
        for _ in range(2):
            try:
                c = await m.copy(chat_id, caption=cap, reply_markup=markup, protect_content=protect)
                sent.append(c.id)
                break
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
            except Exception:
                break
        if i % 3 == 0 and i < total:
            try:
                await prog.edit_text(f"⏳ Please wait... {i}/{total}", reply_markup=kb([[("❌ Cancel", "cx")]]))
            except Exception:
                pass
        await asyncio.sleep(0.3)
    CANCEL.discard(key)
    try:
        await prog.delete()
    except Exception:
        pass
    await users.update_one({"_id": uid}, {"$inc": {"open_count": 1, "fu_used": len(sent)}})
    if sent:
        await _count_open(uid, link)

    # auto delete keeps running even if the user cancelled half way
    secs = link.get("autodel")
    if secs is None:
        secs = S["autodel_time"] if S["autodel_on"] else 0
    if sent and secs:
        note = await send_ui(client, chat_id, S["autodel_msg"].replace("{time}", fmt_duration(secs)), None, "autodel")
        await deletes.insert_one({"chat": chat_id, "ids": sent, "note": note.id,
                                  "at": time.time() + secs, "payload": payload})


async def autodelete_loop(client):
    while True:
        try:
            async for d in deletes.find({"at": {"$lte": time.time()}}).limit(50):
                for i in range(0, len(d["ids"]), 100):
                    try:
                        await client.delete_messages(d["chat"], d["ids"][i:i + 100])
                    except Exception:
                        pass
                try:
                    markup = None
                    if S["getagain"]:
                        markup = kb([[("🔁 Get File Again", f"https://t.me/{BOT['username']}?start={d['payload']}", "success")]])
                    try:
                        await client.edit_message_text(d["chat"], d["note"], "🗑 Your files were deleted.", reply_markup=markup)
                    except Exception:  # the notice has a photo: edit its caption instead
                        await client.edit_message_caption(d["chat"], d["note"], "🗑 Your files were deleted.", reply_markup=markup)
                except Exception:
                    pass
                await deletes.delete_one({"_id": d["_id"]})
        except Exception as e:
            print("autodelete error:", e)
        await asyncio.sleep(10)


@Client.on_callback_query(filters.regex(r"^cx$"))
async def _cancel(client, q):
    CANCEL.add((q.message.chat.id, q.message.id))
    await q.answer("Cancelled")


@Client.on_callback_query(filters.regex(r"^gf:"))
async def _get_file(client, q):
    tok = await tokens.find_one({"_id": q.data[3:]})
    if not tok or tok["uid"] != q.from_user.id:
        return await q.answer("This button has expired.", show_alert=True)
    await q.answer()
    try:
        await q.message.edit_reply_markup(None)  # one ad / verification = one use
    except Exception:
        pass
    await process_payload(client, q.from_user.id, q.message.chat.id, tok["payload"], bypass=True)
