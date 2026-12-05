"""/mylinks: every link you created, with how often it was opened. Open one to share, modify or delete it."""
import urllib.parse
from datetime import datetime

from pyrogram import Client, filters

from database import links
from helpers import ADMIN, IST, Copy, encode_payload, is_owner, kb, make_link

PER = 8
ICONS = {"single": "🔗", "batch": "📦", "custom": "🧩", "multiple": "🗂", "special": "⭐"}
NAMES = {"single": "Single link", "batch": "Batch (first-last)", "custom": "Custom batch", "multiple": "Multiple batch",
         "special": "Special link"}


def _payload(doc):
    return doc.get("payload") or encode_payload("l", doc["_id"])


def _files(doc):
    if doc.get("ids"):
        return str(len(doc["ids"]))
    if doc["type"] == "single":
        return "1"
    if doc.get("from_id") and doc.get("to_id"):
        return f"~{doc['to_id'] - doc['from_id'] + 1}"
    return "?"


def _date(ts, fmt="%d %b %Y"):
    return datetime.fromtimestamp(ts, IST).strftime(fmt)


async def _list(uid, page):
    q = {"owner": uid}
    total = await links.count_documents(q)
    pages = max(1, -(-total // PER))
    page = min(max(page, 0), pages - 1)
    docs = [d async for d in links.find(q).sort("t", -1).skip(page * PER).limit(PER)]
    if not docs:
        return "📂 <b>My links</b>\n\nYou have no links yet. Create one with /link, /batch, /custom_batch, /multiple_batch or /special_link.", \
            kb([[("CLOSE", "ml:x", "danger")]])
    lines = [f"{page * PER + i}. {ICONS.get(d['type'], '🔗')} {NAMES.get(d['type'], d['type'])} · {_files(d)} files · "
             f"👁 {d.get('opens', 0)} · {_date(d['t'], '%d %b')}" for i, d in enumerate(docs, 1)]
    text = f"📂 <b>My links</b> ({total})\n\n" + "\n".join(lines) + "\n\n👁 = times opened. Tap a number to open the link."
    rows = [[(f"{page * PER + i}. {ICONS.get(d['type'], '🔗')} {NAMES.get(d['type'], d['type'])}", f"ml:v:{d['_id']}:{page}")]
            for i, d in enumerate(docs, 1)]
    if pages > 1:
        rows.append([("◀ Prev", f"ml:p:{page - 1}"), (f"{page + 1}/{pages}", "ml:n"), ("Next ▶", f"ml:p:{page + 1}")])
    rows.append([("CLOSE", "ml:x", "danger")])
    return text, kb(rows)


def _detail(doc, page):
    url = make_link(_payload(doc))
    last = _date(doc["last_open"], "%d %b %Y, %I:%M %p") if doc.get("last_open") else "never"
    lines = [f"{ICONS.get(doc['type'], '🔗')} <b>{NAMES.get(doc['type'], doc['type'])}</b>", "",
             f"Created: {_date(doc['t'])}", f"Files: {_files(doc)}", f"Opened: <b>{doc.get('opens', 0)}</b> times by "
             f"<b>{doc.get('uniq', 0)}</b> users", f"Last opened: {last}"]
    if doc["type"] == "special":
        lines += [f"Premium only: {'yes' if doc.get('premium_only') else 'no'}", f"Pass code: {'set' if doc.get('passhash') else 'not set'}"]
    lines += ["", f"<code>{url}</code>"]
    share = "https://t.me/share/url?url=" + urllib.parse.quote(url)
    rows = [[("📋 COPY LINK", Copy(url))], [("♻️ SHARE URL", share)]]
    if doc["type"] == "special":
        rows.append([("✏️ MODIFY LINK", f"sl:o:{doc['_id']}")])
    rows.append([("🗑 REMOVE FROM LIST" if doc.get("selfcontained") else "🗑 DELETE", f"ml:dc:{doc['_id']}:{page}", "danger")])
    rows.append([("« BACK", f"ml:p:{page}")])
    return "\n".join(lines), kb(rows)


@Client.on_message(filters.command("mylinks") & filters.private & ADMIN)
async def _cmd(client, m):
    text, markup = await _list(m.from_user.id, 0)
    await m.reply(text, reply_markup=markup)


@Client.on_callback_query(filters.regex(r"^ml:") & ADMIN)
async def _cb(client, q):
    p = q.data.split(":")
    uid, op = q.from_user.id, p[1]
    try:
        if op == "n":
            return
        if op == "x":
            return await q.message.delete()
        if op == "p":
            text, markup = await _list(uid, int(p[2]))
            return await q.message.edit_text(text, reply_markup=markup)
        doc = await links.find_one({"_id": p[2]})
        page = int(p[3]) if len(p) > 3 else 0
        if not doc or (doc.get("owner") != uid and not is_owner(uid)):
            return await q.answer("This link no longer exists.", show_alert=True)
        if op == "v":
            text, markup = _detail(doc, page)
            return await q.message.edit_text(text, reply_markup=markup)
        if op == "dc":
            note = ("It only disappears from this list. The link itself keeps working." if doc.get("selfcontained")
                    else "The link will stop working.")
            return await q.message.edit_text(f"⚠️ <b>Are you sure?</b>\n\n{note}", reply_markup=kb(
                [[("YES", f"ml:dy:{doc['_id']}:{page}", "danger"), ("NO", f"ml:v:{doc['_id']}:{page}", "primary")]]))
        if op == "dy":
            await links.delete_one({"_id": doc["_id"]})
            text, markup = await _list(uid, page)
            return await q.message.edit_text(text, reply_markup=markup)
    finally:
        try:
            await q.answer()
        except Exception:
            pass
