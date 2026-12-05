"""Special links: ONE permanent link whose content can be changed later.
Create, modify (add / remove messages at the first, last or in-between position), pass code, premium only,
auto expire, protect content, get link and delete. The link itself never changes."""
import asyncio
import re
import secrets
import time
import urllib.parse
from datetime import datetime

from pyrogram import Client, filters
from pyrogram.errors import FloodWait, MessageNotModified

from database import links
from helpers import (ADMIN, IST, Copy, db_channel, decode_payload, encode_payload, fmt_duration, hash_pass, kb,
                     make_link, parse_duration)
from plugins.router import STATE, action, clear_state, set_state

CANCEL_LINE = "\n\n/cancel - cancel this process."
MENU_TEXT = "Do you want to create a new special link, or modify an existing one, or delete it?"
MENU = kb([[("CREATE", "sl:c", "success"), ("MODIFY", "sl:m", "primary")], [("DELETE", "sl:d", "danger"), ("CLOSE", "sl:x", "danger")]])


# ---------------------------------------------------------------- helpers
async def _get(code):
    return await links.find_one({"_id": code, "type": "special"})


def _code_from_text(text):
    """Accepts the bot link, the permanent redirector link or the /go/ link."""
    text = text or ""
    m = re.search(r"(?:start=|[?&]p=|/go/)([A-Za-z0-9_-]{8,128})", text)
    cands = [m.group(1)] if m else re.findall(r"[A-Za-z0-9_-]{20,128}", text)
    for p in cands:
        if p.startswith("l_"):
            return p[2:]
        dec = decode_payload(p)
        if dec and dec[0] == "l":
            return dec[1][0]
    return None


async def _del_msgs(client, chat_id, ids):
    ids = list(dict.fromkeys(ids))
    for i in range(0, len(ids), 100):
        try:
            await client.delete_messages(chat_id, ids[i:i + 100])
        except Exception:
            pass


async def _show(q, text, markup=None):
    try:
        await q.message.edit_text(text, reply_markup=markup)
    except MessageNotModified:
        pass


async def _edit_panel(client, st, text, markup=None):
    try:
        await client.edit_message_text(st["panel"][0], st["panel"][1], text, reply_markup=markup)
    except Exception:
        pass


async def _settle(st):
    """Waits until every message already sent is saved (nothing in progress, nothing new for ~2s)."""
    for _ in range(180):
        await asyncio.sleep(0.7)
        if st["inflight"] == 0 and time.time() - st["last"] > 2:
            return


async def _save(m, st):
    """Copies one admin message to the database channel (one at a time keeps the order)."""
    st["inflight"] += 1
    st["last"] = time.time()
    try:
        for _ in range(3):
            try:
                async with st["lock"]:
                    c = await m.copy(db_channel())
                st["items"].append((m.id, c.id))
                st["trash"].append(m.id)
                return True
            except FloodWait as e:
                await asyncio.sleep(e.value + 1)
        await m.reply("❌ Could not save this message (too many requests). Send it again.")
    except Exception as e:
        await m.reply(f"❌ Could not save this message.\n<code>{e}</code>")
    finally:
        st["inflight"] -= 1
        st["last"] = time.time()
    return False


def _new_session(action_name, q_or_msg_panel, **extra):
    return dict(panel=q_or_msg_panel, items=[], inflight=0, last=0.0, lock=asyncio.Lock(), trash=[], **extra)


# ---------------------------------------------------------------- screens
def _link_msg(code, total):
    url = make_link(encode_payload("l", code))
    share = "https://t.me/share/url?url=" + urllib.parse.quote(url)
    return (f"🔗 <b>Here is your link:</b>\n\n<code>{url}</code>\n\n📦 Total files: <b>{total}</b>",
            kb([[("📋 COPY LINK", Copy(url))], [("✏️ MODIFY LINK", f"sl:o:{code}")], [("♻️ SHARE URL", share)]]))


def _panel(doc):
    c = doc["_id"]
    exp = doc.get("expire_at")
    exp_t = "Never" if not exp else ("Expired" if exp < time.time() else fmt_duration(exp - time.time()) + " left")
    prot = {None: "Default", True: "ON", False: "OFF"}[doc.get("protect")]
    ad = doc.get("autodel")
    ad_t = "Default" if ad is None else ("OFF" if ad == 0 else fmt_duration(ad))
    text = ("Customize this link using the options below.\n\n<blockquote>"
            f"- Total msgs count: {len(doc['ids'])}\n- Created on: {datetime.fromtimestamp(doc['t'], IST).strftime('%Y-%m-%d')}\n"
            f"- Premium only: {'Yes' if doc.get('premium_only') else 'No'}\n"
            f"- Pass code: {'Set' if doc.get('passhash') else 'Not set'}\n- Expires: {exp_t}\n"
            f"- Protect content: {prot}\n- Verification: {'Skipped' if doc.get('verify') == 'off' else 'Default'}\n"
            f"- Auto delete: {ad_t}</blockquote>")
    ok = lambda b: " ✅" if b else ""
    rows = [
        [("EDIT CONTENTS", f"sl:e:{c}", "primary"), (f"PREMIUM{ok(doc.get('premium_only'))}", f"sl:pr:{c}", "success" if doc.get("premium_only") else "primary")],
        [(f"PASS CODE{ok(doc.get('passhash'))}", f"sl:pw:{c}"), (f"AUTO EXPIRE{ok(exp)}", f"sl:ex:{c}")],
        [("GET LINK", f"sl:gl:{c}"), ("DELETE", f"sl:dl:{c}")],
        [(f"PROTECT CONTENT: {prot}", f"sl:pt:{c}")],
        [(f"VERIFICATION: {'SKIP' if doc.get('verify') == 'off' else 'DEFAULT'}", f"sl:vf:{c}"), (f"AUTO DELETE: {ad_t}", f"sl:ad:{c}")],
        [("CLOSE", "sl:x", "danger")],
    ]
    return text, kb(rows)


def _edit_screen(doc, note=""):
    c = doc["_id"]
    return (f"{note}You can add message or remove a message from this link content.\n\nTotal messages: <b>{len(doc['ids'])}</b>",
            kb([[("ADD", f"sl:ea:{c}"), ("REMOVE", f"sl:er:{c}")], [("« BACK", f"sl:o:{c}")]]))


def _pw_screen(doc):
    c, has = doc["_id"], bool(doc.get("passhash"))
    text = f"🔑 <b>Pass code</b>\n\nStatus: {'Set ✅' if has else 'Not set ❌'}\nUsers must send this password to open the link."
    rows = [[("SET / CHANGE", f"sl:pws:{c}")]] + ([[("REMOVE", f"sl:pwr:{c}")]] if has else []) + [[("« BACK", f"sl:o:{c}")]]
    return text, kb(rows)


def _ex_screen(doc):
    c, exp = doc["_id"], doc.get("expire_at")
    cur = "Never" if not exp else ("Expired" if exp < time.time() else fmt_duration(exp - time.time()) + " left")
    rows = [[("SET TIME", f"sl:exs:{c}")]] + ([[("REMOVE", f"sl:exr:{c}")]] if exp else []) + [[("« BACK", f"sl:o:{c}")]]
    return f"⏳ <b>Auto expire</b>\n\nExpires: {cur}\nAfter this time the link stops working.", kb(rows)


# ---------------------------------------------------------------- /special_link
@Client.on_message(filters.command("special_link") & filters.private & ADMIN)
async def cmd(client, m):
    clear_state(m.from_user.id)
    await m.reply(MENU_TEXT, reply_markup=MENU)


@Client.on_callback_query(filters.regex(r"^sl:") & ADMIN)
async def cb(client, q):
    p = q.data.split(":")
    op, code, arg = p[1], (p[2] if len(p) > 2 else None), (p[3] if len(p) > 3 else None)
    try:
        await _dispatch(client, q, q.from_user.id, op, code, arg)
    finally:
        try:
            await q.answer()
        except Exception:
            pass


async def _dispatch(client, q, uid, op, code, arg):
    chat, mid = q.message.chat.id, q.message.id
    st = STATE.get(uid)
    if op == "x":
        return await q.message.delete()

    # ---- menu
    if op == "c":
        if not db_channel():
            return await q.answer("Set the Database Channel first: /settings → Database Channel.", show_alert=True)
        set_state(uid, "sl_create", **_new_session("c", (chat, mid), slock=asyncio.Lock(), paused=False,
                                                    status=None, finishing=False), )
        STATE[uid]["trash"].append(mid)
        return await _show(q, "Send me your message which you want to store" + CANCEL_LINE)
    if op in ("m", "d"):
        set_state(uid, "sl_mod" if op == "m" else "sl_del", panel=(chat, mid), trash=[])
        what = "for modification" if op == "m" else "you want to delete"
        return await _show(q, f"Send me your special link {what}{CANCEL_LINE}")

    # ---- create session buttons
    if op in ("pz", "g", "cb"):
        if not st or st["action"] != "sl_create":
            return await q.answer("Session expired. Start again with /special_link.", show_alert=True)
        st["t"] = time.time()
        if op == "pz":
            st["paused"] = not st["paused"]
            return await _status(client, st, q.message)
        if op == "cb":
            clear_state(uid)
            await _del_msgs(client, chat, st["trash"] + [mid])
            return await client.send_message(chat, "❌ Process cancelled.")
        return await _generate(client, q, uid, st)

    # ---- everything below works on one existing link
    doc = await _get(code)
    if not doc:
        return await q.answer("This link no longer exists.", show_alert=True)
    c = code
    if op == "o":
        return await _show(q, *_panel(doc))
    if op == "gl":
        url = make_link(encode_payload("l", c))
        return await _show(q, f"🔗 <b>Here is your link:</b>\n\n<code>{url}</code>", kb(
            [[("📋 COPY LINK", Copy(url))], [("♻️ SHARE URL", "https://t.me/share/url?url=" + urllib.parse.quote(url))], [("« BACK", f"sl:o:{c}")]]))
    if op == "e":
        return await _show(q, *_edit_screen(doc))
    if op == "ea":
        return await _show(q, "Where you want to add message First, Last or In-between.", kb(
            [[("FIRST", f"sl:ap:{c}:f"), ("LAST", f"sl:ap:{c}:l")], [("IN BETWEEN", f"sl:ap:{c}:b")], [("« BACK", f"sl:e:{c}")]]))
    if op == "ap":
        if arg == "b":
            set_state(uid, "sl_pos", code=c, panel=(chat, mid), trash=[])
            return await _show(q, f"After which message number should the new message be added?\n"
                                  f"Send a number from 1 to {len(doc['ids'])}.{CANCEL_LINE}")
        set_state(uid, "sl_add", **_new_session("a", (chat, mid), code=c, mode=arg, pos=0, started=False))
        return await _show(q, "Send me the message you want to store.." + CANCEL_LINE)
    if op == "er":
        set_state(uid, "sl_rm", code=c, panel=(chat, mid), trash=[])
        return await _show(q, f"This link has <b>{len(doc['ids'])}</b> messages.\nSend the number of the message to remove "
                              f"(example: <code>2</code> or <code>1,3,5</code>).{CANCEL_LINE}")
    if op == "pr":
        await links.update_one({"_id": c}, {"$set": {"premium_only": not doc.get("premium_only")}})
        return await _show(q, *_panel(await _get(c)))
    if op == "pw":
        return await _show(q, *_pw_screen(doc))
    if op == "pws":
        set_state(uid, "sl_pw", code=c, panel=(chat, mid), trash=[])
        return await _show(q, "Send the new password for this link." + CANCEL_LINE)
    if op == "pwr":
        await links.update_one({"_id": c}, {"$set": {"passhash": None}})
        return await _show(q, *_pw_screen(await _get(c)))
    if op == "ex":
        return await _show(q, *_ex_screen(doc))
    if op == "exs":
        set_state(uid, "sl_ex", code=c, panel=(chat, mid), trash=[])
        return await _show(q, "Send the time after which this link should expire (example: <code>1h</code>, "
                              f"<code>2d</code>, <code>1w</code>).{CANCEL_LINE}")
    if op == "exr":
        await links.update_one({"_id": c}, {"$set": {"expire_at": None}})
        return await _show(q, *_ex_screen(await _get(c)))
    if op == "pt":
        await links.update_one({"_id": c}, {"$set": {"protect": {None: True, True: False, False: None}[doc.get("protect")]}})
        return await _show(q, *_panel(await _get(c)))
    if op == "vf":
        await links.update_one({"_id": c}, {"$set": {"verify": None if doc.get("verify") == "off" else "off"}})
        return await _show(q, *_panel(await _get(c)))
    if op == "ad":
        set_state(uid, "sl_ad", code=c, panel=(chat, mid), trash=[])
        return await _show(q, "Send the auto delete time for this link (example: <code>10m</code>, <code>1h</code>), "
                              f"<code>0</code> to turn it off, or <code>default</code>.{CANCEL_LINE}")
    if op == "dl":
        return await _show(q, f"⚠️ <b>Delete this link?</b>\n\nIt has {len(doc['ids'])} messages and will stop working.",
                           kb([[("YES, DELETE", f"sl:dy:{c}", "danger"), ("NO", f"sl:o:{c}", "primary")]]))
    if op == "dy":
        await links.delete_one({"_id": c})
        return await _show(q, "🗑 Link deleted.")


# ---------------------------------------------------------------- create
async def _status(client, st, msg=None):
    text = (f"Stored Message - {len(st['items'])}\n\n" + ("⏸ Paused. Tap Resume to continue." if st["paused"]
            else "Want To Store More ? Just Send It Now."))
    markup = kb([[("RESUME" if st["paused"] else "PAUSE", "sl:pz")], [("GENERATE LINK", "sl:g", "success")], [("CANCEL BATCH", "sl:cb", "danger")]])
    if msg is not None:
        try:
            await msg.edit_text(text, reply_markup=markup)
        except MessageNotModified:
            pass
        return
    try:
        await client.edit_message_text(st["panel"][0], st["status"], text, reply_markup=markup)
    except MessageNotModified:
        pass
    except Exception:
        pass


@action("sl_create")
async def a_create(client, m, st):
    if st["paused"]:
        return
    await _save(m, st)
    async with st["slock"]:  # one status message for all messages that arrive together
        if st["status"] is None:
            r = await m.reply(f"Stored Message - {len(st['items'])}\n\nWant To Store More ? Just Send It Now.")
            st["status"] = r.id
            st["trash"].append(r.id)
            st["panel"] = (m.chat.id, st["panel"][1])
        await _status(client, st)


async def _generate(client, q, uid, st):
    if st["finishing"]:
        return
    if not st["items"] and st["inflight"] == 0:
        return await q.answer("Send at least one message first.", show_alert=True)
    st["finishing"] = True
    await _show(q, "🔗 Generating link..... 🚀")
    await _settle(st)
    ids = [saved for _, saved in sorted(st["items"])]
    code = secrets.token_urlsafe(24)
    try:
        await links.insert_one({"_id": code, "type": "special", "owner": uid, "t": time.time(), "channel": db_channel(),
                                "ids": ids, "premium_only": False, "passhash": None, "expire_at": None,
                                "protect": None, "verify": None, "autodel": None})
    except Exception as e:
        st["finishing"] = False
        return await _show(q, f"❌ Could not create the link.\n<code>{e.__class__.__name__}: {str(e)[:300]}</code>")
    clear_state(uid)
    await _show(q, *_link_msg(code, len(ids)))
    await _del_msgs(client, q.message.chat.id, [i for i in st["trash"] if i != q.message.id])  # only the link stays


# ---------------------------------------------------------------- modify / delete: paste the link
async def _open_from_link(client, m, st, confirm_delete):
    doc = await _get(_code_from_text(m.text or ""))
    if not doc:
        return await m.reply("❌ Invalid special link. Send the link you got when it was created.")
    clear_state(m.from_user.id)
    try:
        await m.delete()
    except Exception:
        pass
    if confirm_delete:
        await _edit_panel(client, st, f"⚠️ <b>Delete this link?</b>\n\nIt has {len(doc['ids'])} messages and will stop working.",
                          kb([[("YES, DELETE", f"sl:dy:{doc['_id']}", "danger"), ("NO", f"sl:o:{doc['_id']}", "primary")]]))
    else:
        await _edit_panel(client, st, *_panel(doc))


@action("sl_mod")
async def a_mod(client, m, st):
    await _open_from_link(client, m, st, False)


@action("sl_del")
async def a_del(client, m, st):
    await _open_from_link(client, m, st, True)


# ---------------------------------------------------------------- edit contents
@action("sl_pos")
async def a_pos(client, m, st):
    doc = await _get(st["code"])
    t = (m.text or "").strip()
    if not doc or not t.isdigit() or not 1 <= int(t) <= len(doc["ids"]):
        return await m.reply(f"❌ Send a number from 1 to {len(doc['ids']) if doc else '?'}.")
    try:
        await m.delete()
    except Exception:
        pass
    set_state(m.from_user.id, "sl_add", **_new_session("a", st["panel"], code=st["code"], mode="b", pos=int(t), started=False))
    await _edit_panel(client, st, "Send me the message you want to store.." + CANCEL_LINE)


@action("sl_add")
async def a_add(client, m, st):
    if not st["started"]:  # first message: show "Adding..." and wait for everything that arrives together
        st["started"] = True
        await _edit_panel(client, st, "➕ Adding new messages....")
        asyncio.create_task(_finish_add(client, m.from_user.id, st))
    await _save(m, st)


async def _finish_add(client, uid, st):
    await asyncio.sleep(0.5)
    await _settle(st)
    clear_state(uid)
    new = [saved for _, saved in sorted(st["items"])]
    doc = await _get(st["code"])
    if not doc:
        return await _edit_panel(client, st, "❌ This link no longer exists.")
    note = "❌ No message was added.\n\n"
    if new:
        ids = doc["ids"]
        ids = new + ids if st["mode"] == "f" else ids + new if st["mode"] == "l" else ids[:st["pos"]] + new + ids[st["pos"]:]
        await links.update_one({"_id": st["code"]}, {"$set": {"ids": ids}})
        doc["ids"] = ids
        note = f"✅ {len(new)} message(s) added.\n\n"
    await _del_msgs(client, st["panel"][0], st["trash"])
    await _edit_panel(client, st, *_edit_screen(doc, note))


@action("sl_rm")
async def a_rm(client, m, st):
    doc = await _get(st["code"])
    if not doc:
        return await m.reply("❌ This link no longer exists.")
    nums = sorted({int(x) for x in re.findall(r"\d+", m.text or "")})
    if not nums or nums[0] < 1 or nums[-1] > len(doc["ids"]):
        return await m.reply(f"❌ Send numbers between 1 and {len(doc['ids'])}.")
    if len(nums) >= len(doc["ids"]):
        return await m.reply("❌ A link needs at least one message. Delete the link instead.")
    ids = [x for i, x in enumerate(doc["ids"], 1) if i not in nums]
    await links.update_one({"_id": st["code"]}, {"$set": {"ids": ids}})
    clear_state(m.from_user.id)
    try:
        await m.delete()
    except Exception:
        pass
    doc["ids"] = ids
    await _edit_panel(client, st, *_edit_screen(doc, f"🗑 {len(nums)} message(s) removed.\n\n"))


# ---------------------------------------------------------------- pass code / expire / auto delete
async def _back_to(client, m, st, screen_fn, key, value):
    await links.update_one({"_id": st["code"]}, {"$set": {key: value}})
    clear_state(m.from_user.id)
    try:
        await m.delete()  # the password / time message does not stay in the chat
    except Exception:
        pass
    await _edit_panel(client, st, *screen_fn(await _get(st["code"])))


@action("sl_pw")
async def a_pw(client, m, st):
    pw = (m.text or "").strip()
    if len(pw) < 3 or len(pw) > 64:
        return await m.reply("❌ The password must be 3 to 64 characters.")
    await _back_to(client, m, st, _pw_screen, "passhash", hash_pass(st["code"], pw))


@action("sl_ex")
async def a_ex(client, m, st):
    d = parse_duration(m.text or "")
    if not d or d < 0:
        return await m.reply("❌ Invalid time. Try 1h, 2d or 1w.")
    await _back_to(client, m, st, _ex_screen, "expire_at", time.time() + d)


@action("sl_ad")
async def a_ad(client, m, st):
    t = (m.text or "").strip().lower()
    val = None if t == "default" else (0 if t in ("0", "off") else parse_duration(t))
    if (t != "default" and val is None) or val == -1:
        return await m.reply("❌ Invalid time. Try 10m, 1h, 0 or default.")
    await _back_to(client, m, st, _panel, "autodel", val)
