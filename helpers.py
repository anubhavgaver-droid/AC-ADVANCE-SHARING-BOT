import base64
import hashlib
import hmac
import html
import json
import os
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import aiohttp
from pyrogram import filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as B
from pyrogram.types import InlineKeyboardMarkup as M
from pyrogram.types import InputMediaPhoto, WebAppInfo

import config
from database import S

BOT = {"username": "", "id": 0}
START = time.time()
IST = timezone(timedelta(hours=5, minutes=30))  # Asia/Kolkata

DEAD_USER = ("UserIsBlocked", "InputUserDeactivated", "UserDeactivated", "UserDeactivatedBan", "PeerIdInvalid", "ChatWriteForbidden")


def is_dead_user(e):
    """True for errors that only mean "this user blocked the bot / deleted the account"."""
    return e.__class__.__name__ in DEAD_USER


def is_admin(uid):
    return uid in config.ADMINS or uid in S["admins"]


def is_owner(uid):
    return uid in config.ADMINS


def all_admins():
    return list(dict.fromkeys(list(config.ADMINS) + list(S["admins"])))


ADMIN = filters.create(lambda _, __, u: bool(getattr(u, "from_user", None)) and is_admin(u.from_user.id))

HASHTAGS = (
    "📋 <b>Log hashtags</b>\n\n#BOT_STARTED - bot started (server restart or deploy)\n#BOT_RESTARTED - restarted by an admin\n"
    "#NEW_USER - a new user started the bot\n#VERIFIED - a user completed a verification\n"
    "#PAYMENT_REQUEST - premium payment screenshot\n#REDEEM - a premium code was redeemed\n"
    "#ADMIN_ADDED / #ADMIN_REMOVED - admin changes\n#ERROR - something went wrong")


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
try:  # "copy text" buttons (Kurigram / recent Pyrofork)
    from pyrogram.types import CopyTextButton
except Exception:
    CopyTextButton = None


class Copy:
    """Use as a button value: ("📋 Copy Link", Copy(url)). Tapping the button copies the text."""

    def __init__(self, text):
        self.text = str(text)[:256]  # Telegram limit


try:  # Kurigram / recent Pyrofork: coloured buttons
    from pyrogram.enums import ButtonStyle as BS
except Exception:
    BS = None

_DANGER = re.compile(r"\b(delete|remove|cancel|close|reject|clear|stop|restart|disable|disabled|off)\b")
_SUCCESS = re.compile(r"\b(approve|generate|get file|get link|watch|verify|enable|add|set|create|save|resume|yes|buy|"
                      r"try again|open link|join|confirm|continue)\b")
_PRIMARY = re.compile(r"\b(about|help|features|settings|modify|edit|premium|refer|pause|tutorial|how to|share|copy|mode|time|"
                      r"plan|plans|account|channel|caption|thumbnail|button|permanent|protect|force|free|token|steps|"
                      r"redirector|expire|pass code|verification|upi|message|users|list|links?|steps|blur|monetag|adsgram)\b")


def _style(text, explicit=None):
    """Red = destructive / off, green = positive / on, blue = normal action, none = neutral (e.g. Back)."""
    if BS is None:
        return None
    if explicit:
        return getattr(BS, explicit.upper(), None)
    t = re.sub(r"[^\w\s/,:.-]", " ", text.lower()).strip()
    if re.search(r"\bback\b", t):
        return BS.PRIMARY
    if "✅" in text:
        return BS.SUCCESS
    if "❌" in text:
        return BS.DANGER
    if t.startswith("on "):
        return BS.SUCCESS
    if t.startswith("off "):
        return BS.DANGER
    if "auto delete" in t or "auto expire" in t:
        return BS.PRIMARY
    for rx, style in ((_DANGER, BS.DANGER), (_SUCCESS, BS.SUCCESS), (_PRIMARY, BS.PRIMARY)):
        if rx.search(t):
            return style
    return None


def kb(rows):
    """rows of (text, value) or (text, value, "primary" | "success" | "danger" | "default").
    value: callback data, a URL, WebAppInfo or Copy(text)."""
    out = []
    for r in rows:
        row = []
        for item in r:
            t, v = item[0], item[1]
            style = _style(t, item[2] if len(item) > 2 else None)
            if isinstance(v, Copy):
                if CopyTextButton is None:
                    continue  # library without copy buttons: leave the button out
                kw = {"copy_text": CopyTextButton(text=v.text)}
            elif isinstance(v, WebAppInfo):
                kw = {"web_app": v}
            else:
                kw = {"url": v} if v.startswith(("http://", "https://", "tg://")) else {"callback_data": v}
            try:
                row.append(B(t, style=style, **kw) if style else B(t, **kw))
            except TypeError:  # library without button styles
                try:
                    row.append(B(t, **kw))
                except TypeError:
                    continue
        if row:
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


# ---------------------------------------------------------------- link payloads (long base64, signed)
def _secret():
    return (os.environ.get("LINK_SECRET") or config.MONGO_URI or "filestore").encode()


def _b64e(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def _b64d(s):
    try:
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode()
    except Exception:
        return None


def hash_pass(code, password):
    return hashlib.sha256(f"{code}:{password}".encode()).hexdigest()


def _sig(data):
    return hmac.new(_secret(), data.encode(), hashlib.sha256).hexdigest()[:10]


def encode_payload(kind, *parts):
    """s = single message, b = channel range, l = saved list (database code). All base64, s/b are signed."""
    data = "-".join([kind, *map(str, parts)])
    return _b64e(data + "." + _sig(data)) if kind in ("s", "b") else _b64e(data)


def decode_payload(payload):
    """Returns (kind, [parts]) or None for an invalid / forged payload."""
    d = _b64d(payload or "")
    if not d:
        return None
    kind, _, rest = d.partition("-")
    if kind in ("s", "b"):
        data, _, sig = d.rpartition(".")
        if not hmac.compare_digest(_sig(data), sig):
            return None
        rest = data.partition("-")[2]
        return kind, rest.split("-")
    return (kind, [rest]) if kind == "l" else None


def link_key(payload):
    """Short id used to list / count self-contained (/link, /batch) links."""
    return "x" + hashlib.sha1(payload.encode()).hexdigest()[:14]


def make_link(payload):
    tg = f"https://t.me/{BOT['username']}?start={payload}"
    if S["perm_on"]:
        base = S["perm_base"]
        if base:  # your Vercel redirector: https://your-redirector.vercel.app/<payload>
            return f"{base.rstrip('/')}/?p={payload}"
        if config.BASE_URL:  # built-in: always points to the current bot
            return f"{config.BASE_URL}/go/{payload}"
    return tg


def buttons_markup():
    rows = [[(b["text"], b["url"]) for b in row] for row in S["buttons"]]
    return kb(rows) if rows else None


def thumb_for(key):
    return (S["thumbs"].get(key) if key else None) or S["thumb"]


async def send_ui(client, chat_id, text, markup=None, key=None):
    """Sends a user screen with its own thumbnail (or the default one, if any)."""
    thumb = thumb_for(key)
    if thumb:
        for spoiler in ([True, False] if S["thumb_blur"] else [False]):  # blur first, plain photo as a fallback
            try:
                extra = {"has_spoiler": True} if spoiler else {}
                return await client.send_photo(chat_id, thumb, caption=text, reply_markup=markup, **extra)
            except Exception as e:
                print("photo send failed:", e.__class__.__name__, e)
    return await client.send_message(chat_id, text, reply_markup=markup)


async def _edit_photo(client, msg, thumb, text, markup):
    """Edits a photo message IN PLACE and sets the blur (spoiler) flag explicitly, so blur stays on every screen."""
    blur = bool(S["thumb_blur"])
    try:
        from pyrogram import raw, utils
        from pyrogram.file_id import FileType

        media = utils.get_input_media_from_file_id(thumb, FileType.PHOTO)
        media.spoiler = blur
        parsed = await utils.parse_text_entities(client, text, client.parse_mode, None)
        await client.invoke(raw.functions.messages.EditMessage(
            peer=await client.resolve_peer(msg.chat.id), id=msg.id, media=media,
            reply_markup=await markup.write(client) if markup else None,
            message=parsed["message"], entities=parsed["entities"]))
        return
    except MessageNotModified:
        raise
    except Exception as e:
        print("raw photo edit failed, using library edit:", e.__class__.__name__, e)
    try:
        media = InputMediaPhoto(thumb, caption=text, has_spoiler=blur)
    except TypeError:
        media = InputMediaPhoto(thumb, caption=text)
    await msg.edit_media(media, reply_markup=markup)


async def show(client, msg, key, text, markup=None):
    """Shows a screen by EDITING the current message (blur stays). Only resends if photo <-> text changes."""
    thumb, has_photo = thumb_for(key), bool(msg.photo)
    try:
        if thumb and has_photo:
            await _edit_photo(client, msg, thumb, text, markup)
            return
        if not thumb and not has_photo:
            await msg.edit_text(text, reply_markup=markup)
            return
    except MessageNotModified:
        return
    except Exception as e:
        print("edit failed, resending:", e.__class__.__name__, e)
    new = await send_ui(client, msg.chat.id, text, markup, key)
    if new:
        try:
            await msg.delete()
        except Exception:
            pass


async def edit_ui(msg, text, markup=None):
    """Admin panels: edit in place (caption if the message has a photo)."""
    try:
        if msg.photo or msg.video or msg.document:
            await msg.edit_caption(text, reply_markup=markup)
        else:
            await msg.edit_text(text, reply_markup=markup)
    except MessageNotModified:
        pass
    except Exception as e:
        print("panel edit failed:", e.__class__.__name__, e)
        try:  # e.g. the text is too long for a caption: show it as a normal message instead
            await msg.delete()
            await msg._client.send_message(msg.chat.id, text, reply_markup=markup)
        except Exception:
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


_session = None


def http():
    """One shared aiohttp session for every outgoing request (connection pool, DNS cache). Created inside the running loop."""
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=60, ttl_dns_cache=300),
                                         timeout=aiohttp.ClientTimeout(total=20))
    return _session


async def close_http():
    if _session is not None and not _session.closed:
        await _session.close()


async def shorten(api_url, api_key, url):
    api_url = (api_url or "").strip().rstrip("/")
    if not api_url or not api_key:
        return None
    if not api_url.startswith("http"):
        api_url = "https://" + api_url
    try:
        async with http().get(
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
