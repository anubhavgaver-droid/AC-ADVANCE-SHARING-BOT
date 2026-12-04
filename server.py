"""Web server (Render needs an open port): health checks, Monetag / AdsGram mini app API, verify page, permanent link."""
import asyncio
import collections
import hmac
import html
import os
import re
import time

from aiohttp import web

import config
import database
import helpers
from database import S, links, rewards, tokens
from helpers import check_init_data
from plugins import verify

bot = None  # set by bot.py
READY = False  # set by bot.py once the database and Telegram are up; /health answers before that
START = time.time()
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")
routes = web.RouteTableDef()


def _err(msg):
    return web.json_response({"ok": False, "error": msg})


async def _auth(req):
    try:
        body = await req.json()
    except Exception:
        return None
    user = check_init_data(str(body.get("initData", "")), config.BOT_TOKEN)
    tok = await tokens.find_one({"_id": str(body.get("t", ""))})
    if not user or not tok or user.get("id") != tok["uid"] or tok.get("kind") not in ("monetag", "adsgram"):
        return None
    return tok


@routes.get("/health")
async def health(req):
    """Plain "ok" answers instantly (use this for pingers). /health?deep=1 also checks the database and Telegram."""
    if not req.query.get("deep"):
        return web.Response(text="ok")
    t = time.time()
    try:
        await asyncio.wait_for(database.db.command("ping"), 2)
        db_ok = True
    except Exception:
        db_ok = False
    tg_ok = bool(bot and getattr(bot, "is_connected", False))
    good = READY and db_ok and tg_ok
    return web.json_response({"status": "ok" if good else "degraded", "ready": READY, "db": db_ok,
                              "db_ms": round((time.time() - t) * 1000), "telegram": tg_ok,
                              "uptime_s": int(time.time() - START), "version": config.VERSION},
                             status=200 if good else 503, headers={"Cache-Control": "no-store"})


@routes.get("/")
async def home(_):
    return web.Response(text="Bot is running.")


GO_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="1;url=__URL__"><title>Opening Telegram</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px system-ui,sans-serif;background:#14161a;color:#eef0f3;text-align:center}
a{display:inline-block;margin-top:20px;padding:14px 28px;border-radius:14px;background:#2f7cf6;color:#fff;text-decoration:none;font-weight:600}
p{color:#9aa1ab;margin:6px 0 0}</style></head><body><main><h1>Opening Telegram…</h1>
<p>If nothing happens, tap the button.</p><a href="__URL__">Open in Telegram</a></main>
<script>setTimeout(function(){location.replace("__URL__")},600)</script></body></html>"""


@routes.get("/go/{code}")
async def go_link(req):
    code = req.match_info["code"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code):
        return web.Response(text="This link is invalid.", status=404)
    url = html.escape(f"https://t.me/{helpers.BOT['username']}?start={code}", quote=True)
    return web.Response(text=GO_PAGE.replace("__URL__", url), content_type="text/html")


CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*", "Cache-Control": "no-store"}


@routes.get("/bot.json")
async def bot_json(_):
    """The permanent redirector asks this for the CURRENT bot username."""
    return web.json_response({"username": helpers.BOT["username"]}, headers=CORS)


@routes.options("/bot.json")
async def bot_json_options(_):
    return web.Response(status=204, headers=CORS)


VERIFY_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "verify.html")
HEAD = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


async def _vtok(req):
    try:
        body = await req.json()
    except Exception:
        return None
    tok = await tokens.find_one({"_id": str(body.get("t", ""))})
    if not tok or tok.get("kind") != "shortener" or tok.get("used") or time.time() - tok["t"] > 3600:
        return None
    return tok


@routes.get("/verify/{token}")
async def verify_page(_):
    return web.FileResponse(VERIFY_PAGE, headers=HEAD)


@routes.post("/api/v/info")
async def v_info(req):
    tok = await _vtok(req)
    if not tok:
        return web.json_response({"ok": False, "error": "This link has expired. Open it again from the bot."}, headers=HEAD)
    return web.json_response({"ok": True, "pos": tok["pos"], "total": tok["total"], "wait": config.MIN_PAGE_SECS}, headers=HEAD)


@routes.post("/api/v/start")
async def v_start(req):
    tok = await _vtok(req)
    if not tok:
        return web.json_response({"ok": False, "error": "This link has expired. Open it again from the bot."}, headers=HEAD)
    await tokens.update_one({"_id": tok["_id"]}, {"$set": {"started": time.time()}})
    return web.json_response({"ok": True, "wait": config.MIN_PAGE_SECS}, headers=HEAD)


@routes.post("/api/v/go")
async def v_go(req):
    """Only after the wait: creates the shortener link (it is never shown before) and hands it to the page."""
    tok = await _vtok(req)
    if not tok:
        return web.json_response({"ok": False, "error": "This link has expired. Open it again from the bot."}, headers=HEAD)
    if not tok.get("started") or time.time() - tok["started"] < config.MIN_PAGE_SECS - 0.5:
        return web.json_response({"ok": False, "error": "Please wait for the timer to finish."}, headers=HEAD)
    short = tok.get("short")
    if not short:
        cfg = S["vsteps"][str(tok["idx"])]
        short = await helpers.shorten(cfg["api_url"], cfg["api_key"], f"https://t.me/{helpers.BOT['username']}?start=verify_{tok['_id']}")
        if not short:
            await helpers.log(bot, f"#ERROR\n⚠️ Shortener of verification step {tok['idx']} failed or is not set.")
            return web.json_response({"ok": False, "error": "Verification is not available right now. Try again later."}, headers=HEAD)
    await tokens.update_one({"_id": tok["_id"]}, {"$set": {"short": short, "went": time.time()}})
    return web.json_response({"ok": True, "url": short}, headers=HEAD)


def _can_fallback(tok):
    """Shortener as a second way, only if it is switched on and set up for this step."""
    if not S["ad_fallback"]:
        return False
    cfg = S["vsteps"].get(str(tok.get("idx")), {})
    return bool(cfg.get("api_url") and cfg.get("api_key") and config.BASE_URL)


@routes.post("/api/ad/fallback")
async def ad_fallback(req):
    """Ads cannot load for this user (network block / no ad): send a shortener verification in the bot chat instead."""
    tok = await _auth(req)
    if not tok or tok.get("used") or not _can_fallback(tok):
        return _err("This option is not available right now. Please try again later.")
    r = await tokens.update_one({"_id": tok["_id"], "used": False}, {"$set": {"used": True, "fallback": True}})
    if not r.modified_count:
        return _err("Already requested. Check the bot chat.")
    g = {"mode": tok["mode"], "idx": tok["idx"], "pos": tok["pos"], "total": tok["total"]}
    await verify.send_prompt(bot, tok["uid"], tok["uid"], g, tok["payload"], force="shortener")
    return web.json_response({"ok": True})


_SDK = {"t": 0.0, "body": b""}


@routes.get("/sdk/monetag.js")
async def sdk_proxy(_):
    """Some networks block the ad provider's script domain. Serving the same script from our own domain is a second try."""
    if not _SDK["body"] or time.time() - _SDK["t"] > 600:
        try:
            async with helpers.http().get("https://libtl.com/sdk.js") as r:
                body = await r.read()
                if r.status == 200 and body:
                    _SDK.update(body=body, t=time.time())
        except Exception:
            pass
    if not _SDK["body"]:
        return web.Response(status=502, text="unavailable")
    return web.Response(body=_SDK["body"], content_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=300", "Access-Control-Allow-Origin": "*"})


@routes.get("/ad")
async def ad_page(_):
    return web.FileResponse(WEB, headers={"Cache-Control": "no-store"})


@routes.post("/api/ad/init")
async def ad_init(req):
    tok = await _auth(req)
    if not tok or tok.get("used") or time.time() - tok["t"] > 3600:
        return _err("This link has expired. Open it again from the bot.")
    ident = S["monetag"]["zone"] if tok["kind"] == "monetag" else S["adsgram"]["block"]
    if not ident:
        return _err("Ads are not set up yet.")
    return web.json_response({"ok": True, "provider": tok["kind"], "zone": ident, "fallback": _can_fallback(tok)})


@routes.post("/api/ad/start")
async def ad_start(req):
    tok = await _auth(req)
    if not tok or tok.get("used"):
        return _err("This link has expired. Open it again from the bot.")
    await tokens.update_one({"_id": tok["_id"]}, {"$set": {"started": time.time()}})
    return web.json_response({"ok": True})


@routes.get("/reward/adsgram")
async def adsgram_reward(req):
    """AdsGram calls this (GET) from its server when a user finishes a rewarded ad: ?userid=[userId]&key=<secret>"""
    key = req.query.get("key", "")
    secret = S["adsgram"].get("secret", "")
    uid = req.query.get("userid", "")
    if not secret or not hmac.compare_digest(key, secret) or not uid.isdigit():
        return web.Response(status=403, text="forbidden")
    await rewards.insert_one({"uid": int(uid), "t": time.time(), "used": False})
    return web.Response(text="ok")


async def _reward_seen(tok):
    """Waits a few seconds for AdsGram's server callback that belongs to this ad view."""
    for _ in range(14):
        r = await rewards.find_one_and_update(
            {"uid": tok["uid"], "used": False, "t": {"$gte": (tok.get("started") or 0) - 5}}, {"$set": {"used": True}})
        if r:
            return True
        await asyncio.sleep(0.7)
    return False


@routes.post("/api/ad/done")
async def ad_done(req):
    tok = await _auth(req)
    if not tok:
        return _err("This link has expired. Open it again from the bot.")
    if not tok.get("started") or time.time() - tok["started"] < config.MIN_AD_SECS:
        return _err("The ad was not completed. Tap the button and watch it again.")
    if tok["kind"] == "adsgram" and S["adsgram"].get("reward_check") and not await _reward_seen(tok):
        return _err("The ad is not confirmed yet. Wait a few seconds and tap Verify & Continue again.")
    await verify.complete(bot, tok)
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- middleware
OPEN_PATHS = {"/health", "/"}
_HITS = {}
LIMIT, WINDOW = 90, 60  # API calls per IP per minute (a normal user needs about 5)


def _ip(req):
    return (req.headers.get("X-Forwarded-For", "").split(",")[0].strip() or req.remote or "?")


def _limited(ip, now=None):
    now = now or time.time()
    dq = _HITS.setdefault(ip, collections.deque())
    dq.append(now)
    while dq and now - dq[0] > WINDOW:
        dq.popleft()
    if len(_HITS) > 5000:  # keep memory small
        for k in [k for k, v in _HITS.items() if not v or now - v[-1] > WINDOW]:
            _HITS.pop(k, None)
    return len(dq) > LIMIT


def _fail(req, status, msg, retry):
    h = {"Retry-After": str(retry), "Cache-Control": "no-store"}
    if req.path.startswith("/api/"):
        return web.json_response({"ok": False, "error": msg}, status=status, headers=h)
    return web.Response(status=status, text=msg, headers=h)


@web.middleware
async def guard_mw(req, handler):
    if not READY and req.path not in OPEN_PATHS:
        return _fail(req, 503, "Starting up. Please try again in a few seconds.", 5)
    if req.path.startswith("/api/") and _limited(_ip(req)):
        return _fail(req, 429, "Too many requests. Please slow down.", 10)
    try:
        resp = await handler(req)
    except web.HTTPException:
        raise
    except asyncio.CancelledError:
        raise
    except Exception as e:  # one broken request must never take the server down
        import traceback
        traceback.print_exc()
        return _fail(req, 500, f"Server error ({e.__class__.__name__}). Please try again.", 3)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    return resp


def make_app():
    app = web.Application(middlewares=[guard_mw], client_max_size=64 * 1024)
    app.add_routes(routes)
    return app
