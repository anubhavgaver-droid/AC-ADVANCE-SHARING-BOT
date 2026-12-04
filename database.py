import copy
import time

from motor.motor_asyncio import AsyncIOMotorClient

import config

_cli = AsyncIOMotorClient(config.MONGO_URI)
db = _cli[config.DB_NAME]
# own collection names, so data of any older bot in the same MongoDB never collides
users, links, tokens, deletes = db.fs_users, db.fs_links, db.fs_tokens, db.fs_deletes
codes, joinreqs, stats, cfg = db.fs_codes, db.fs_joinreqs, db.fs_stats, db.fs_settings
rewards = db.fs_rewards  # AdsGram "reward" callbacks (server side proof that an ad was watched)
seen = db.fs_seen  # one document per (link, user): counts unique viewers

DEFAULTS = {
    # verification
    "ad_fallback": True,  # ads cannot load / no ad -> offer the shortener instead (if one is set up)
    "provider": "off",  # off | shortener | monetag | adsgram  (only one at a time)
    "steps": 3,  # 1, 2 or 3  (1/1, 1/2, 1/3)
    "vsteps": {
        str(i): {"on": True, "api_url": "", "api_key": "", "tutorial": "", "time": 3600}
        for i in (1, 2, 3)
    },
    "free_dur": 86400,  # free time after the LAST step (-1 = till midnight IST)
    "verify_log": 0,
    "monetag": {"zone": "", "mode": "by_time", "some_n": 3, "tutorial": ""},
    "adsgram": {"block": "", "mode": "by_time", "some_n": 3, "tutorial": "", "reward_check": False, "secret": ""},
    # premium
    "premium_on": True,
    "premium_msg": "💎 Premium gives you ad-free access, faster downloads and no verification.",
    "plans": [{"days": 7, "price": 15}, {"days": 30, "price": 45}, {"days": 60, "price": 100}],
    "upi_id": "",
    "upi_name": "",
    "free_limit": {"count": 0, "period": 0},
    "refer_on": False,
    "refer_days": 1,
    # force subscribe
    "fsub_on": False,
    "fsub_channels": [],
    "fsub_msg": "📢 <b>Join our channel(s) first</b>\n\nJoin the channel(s) below, then tap Try Again.",
    # message look
    "caption": "",
    "thumb": "",  # default photo for every screen that has no own photo
    "thumb_blur": False,  # one switch: blur (Telegram spoiler) on every thumbnail
    "thumbs": {},  # own photo per screen: start, help, about, features, verify, monetag, done, fsub, premium, autodel
    "buttons": [],
    "autodel_on": False,
    "autodel_time": 1800,
    "autodel_msg": "⚠️ <b>Your files will be deleted in {time}</b> to avoid copyright issues. Save them elsewhere before that.",
    "getagain": True,
    "perm_on": False,
    "perm_base": "",
    "perm_param": "url",
    "protect": False,
    "db_channel": 0,
    "log_channel": 0,
    "restart": None,
    "start_sticker": {"on": False, "file_id": "", "secs": 2},  # sent before the welcome message, deleted after `secs`
    "maintenance": {"on": False, "msg": "🛠 <b>The bot is under maintenance.</b>\n\nPlease try again in a little while."},
    "antispam": {"on": True, "limit": 8, "window": 10, "mute": 30},  # more than `limit` requests in `window` s -> muted for `mute` s
    "admins": [],  # extra admins added from the bot (owners come from the ADMINS env variable)
    "admin_info": {},
}


def _same_type(a, b):
    if a is None or b is None:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return True
    return type(a) is type(b)


def _merge(base, over):
    for k, v in over.items():
        if k not in base:
            base[k] = v
        elif isinstance(v, dict) and isinstance(base[k], dict):
            _merge(base[k], v)
        elif _same_type(base[k], v):  # a value of the wrong type is ignored, the default stays
            base[k] = v
    return base


class _Settings:
    d: dict = {}

    async def load(self):
        doc = await cfg.find_one({"_id": "main"})
        migrated = False
        if doc is None:  # one-time: settings saved by the previous build (collection "settings")
            old = await db.settings.find_one({"_id": "main"})
            if old and "provider" in old:
                doc, migrated = old, True
        doc = dict(doc or {})
        doc.pop("_id", None)
        self.d = _merge(copy.deepcopy(DEFAULTS), doc)
        if migrated:
            await self.save()

    async def save(self):
        await cfg.replace_one({"_id": "main"}, {"_id": "main", **self.d}, upsert=True)

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        self.d[k] = v


S = _Settings()


async def write_test():
    """Returns None if MongoDB accepts writes, otherwise the error text."""
    try:
        await cfg.update_one({"_id": "_ping"}, {"$set": {"t": time.time()}}, upsert=True)
        return None
    except Exception as e:
        return f"{e.__class__.__name__}: {str(e)[:300]}"


async def migrate_links():
    """One-time: copy links created by the previous build (collection "links")."""
    n = 0
    if await links.find_one({}) is None:
        async for d in db.links.find({"type": {"$exists": True}, "channel": {"$exists": True}}):
            try:
                await links.insert_one(d)
                n += 1
            except Exception:
                pass
    return n


async def get_user(uid):
    return await users.find_one({"_id": uid})


async def ensure_user(u):
    doc = await users.find_one({"_id": u.id})
    if doc:
        return doc, False
    doc = {"_id": u.id, "name": u.first_name or "", "joined": time.time(), "premium_until": 0}
    try:
        await users.insert_one(doc)
    except Exception:
        return doc, False
    return doc, True


async def is_premium(uid):
    u = await users.find_one({"_id": uid})
    return bool(u and u.get("premium_until", 0) > time.time())


async def add_premium(uid, secs):
    u = await users.find_one({"_id": uid}) or {}
    until = max(time.time(), u.get("premium_until", 0)) + secs
    await users.update_one({"_id": uid}, {"$set": {"premium_until": until}}, upsert=True)
    return until
