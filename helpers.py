import hashlib
import hmac
import html
import json
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import aiohttp
from pyrogram import filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as B
from pyrogram.types import InlineKeyboardMarkup as M
from pyrogram.types import WebAppInfo

import config
from database import S

BOT = {"username": "", "id": 0}
IST = timezone(timedelta(hours=5, minutes=30))  # Asia/Kolkata

ADMIN = filters.create(
    lambda _, __, u: bool(getattr(u, "from_user", None)) and u.from_user.id in config.ADMINS
)


# ---------------------------------------------------------------- time
def ist_date(ts=None):
    return datetime.fromtimestamp(ts or time.time(), IST).strftime("%Y-%m-%d")


def midnight_after(ts):
    d = datetime.fromtimestamp(ts, IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return (d + timedelta(days=1)).timestamp()


def valid_until(ts, dur):
    """dur = seconds, or -1 for 'till midnight IST'."""
    return midnight_after(ts) if dur == -1 else ts + dur


def parse_duration(text):
    t = (text or "").strip().lower()
    if t in ("midnight", "mid", "till midnight", "tillmidnight"):
        return -1
    toks = re.findall(r"(\d+)\s*([a-z]*)", t)
    if not toks or re.sub(r"(\d+)\s*([a-z]*)|[\s,]", "", t):
        return None
    total = 0
    for n, u in toks:
        if u == "":
            mult = 60  # bare number = minutes
        elif u.startswith("mo"):
            mult = 2592000
        elif u[0] in "smhdw":
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[u[0]]
        else:
            return None
        total += int(n) * mult
    return total or None


def fmt_duration(s):
    if s == -1:
        return "Till midnight (IST)"
    s = int(s)
    if s <= 0:
        return "0s"
    out = []
    for n, u in ((86400, "d"), (3600, "h"), (60, "m"), (1, "s")):
        if s >= n:
            out.append(f"{s // n}{u}")
            s %= n
    return " ".join(out)


# ---------------------------------------------------------------- telegram helpers
def kb(rows):
    out = []
    for r in rows:
        row = []
        for t, v in r:
            if isinstance(v, WebAppInfo):
                row.append(B(t, web_app=v))
            elif v.startswith(("http://", "https://", "tg://")):
                row.append(B(t, url=v))
            else:
                row.append(B(t, callback_data=v))
        out.append(row)
    return M(out)


def mention(uid, name):
    return f'<a href="tg://user?id={uid}">{html.escape(name or str(uid))}</a>'


def db_channel():
    return S["db_channel"] or config.DB_CHANNEL


def fwd_info(m):
    chat = getattr(m, "forward_from_chat", None)
    mid = getattr(m, "forward_from_message_id", None)
    if not chat:
        fo = getattr(m, "forward_origin", None)
        chat, mid = getattr(fo, "chat", None), getattr(fo, "message_id", None)
    return chat, mid


_POST = re.compile(r"(?:https?://)?t\.me/(?:c/(\d+)|([A-Za-z0-9_]{4,}))/(\d+)")


def parse_post_link(text):
    m = _POST.search(text or "")
    if not m:
        return None
    return (int("-100" + m.group(1)) if m.group(1) else m.group(2)), int(m.group(3))


def make_link(code):
    tg = f"https://t.me/{BOT['username']}?start=l_{code}"
    if S["perm_on"]:
        base = S["perm_base"]
        if base:  # your own redirector page
            sep = "&" if "?" in base else "?"
            return f"{base}{sep}{S['perm_param'] or 'url'}={urllib.parse.quote(tg, safe='')}"
        if config.BASE_URL:  # built-in: always points to the current bot
            return f"{config.BASE_URL}/go/{code}"
    return tg


def buttons_markup():
    rows = [[(b["text"], b["url"]) for b in row] for row in S["buttons"]]
    return kb(rows) if rows else None


async def send_ui(client, chat_id, text, markup=None):
    """Sends with the custom thumbnail (if set) so every user screen looks the same."""
    if S["thumb"]:
        try:
            return await client.send_photo(chat_id, S["thumb"], caption=text, reply_markup=markup)
        except Exception:
            pass
    return await client.send_message(chat_id, text, reply_markup=markup)


async def edit_ui(msg, text, markup=None):
    try:
        if msg.photo or msg.video or msg.document:
            await msg.edit_caption(text, reply_markup=markup)
        else:
            await msg.edit_text(text, reply_markup=markup)
    except MessageNotModified:
        pass


async def log(client, text, key="log_channel"):
    import config as c

    ch = S[key] or (c.LOG_CHANNEL if key == "log_channel" else 0)
    if not ch:
        return
    try:
        await client.send_message(ch, text)
    except Exception:
        pass


async def shorten(api_url, api_key, url):
    api_url = (api_url or "").strip().rstrip("/")
    if not api_url or not api_key:
        return None
    if not api_url.startswith("http"):
        api_url = "https://" + api_url
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"{api_url}/api",
                params={"api": api_key, "url": url, "format": "json"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
                data = await r.json(content_type=None)
        return data.get("shortenedUrl") or data.get("shortened_url")
    except Exception:
        return None


def check_init_data(init_data, bot_token):
    """Validates Telegram Mini App initData, returns the user dict or None."""
    try:
        data = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        h = data.pop("hash", None)
        if not h:
            return None
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), h):
            return None
        if time.time() - int(data.get("auth_date", 0)) > 86400:
            return None
        return json.loads(data["user"])
    except Exception:
        return None
