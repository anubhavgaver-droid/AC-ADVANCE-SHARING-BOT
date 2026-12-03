"""Small web server (Render needs an open port) + Monetag mini app API."""
import os
import time

from aiohttp import web

import config
import html
import re

import helpers
from database import S, links, tokens
from helpers import check_init_data
from plugins import verify

bot = None  # set by bot.py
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
    return web.json_response({"ok": True, "provider": tok["kind"], "zone": ident})


@routes.post("/api/ad/start")
async def ad_start(req):
    tok = await _auth(req)
    if not tok or tok.get("used"):
        return _err("This link has expired. Open it again from the bot.")
    await tokens.update_one({"_id": tok["_id"]}, {"$set": {"started": time.time()}})
    return web.json_response({"ok": True})


@routes.post("/api/ad/done")
async def ad_done(req):
    tok = await _auth(req)
    if not tok:
        return _err("This link has expired. Open it again from the bot.")
    if not tok.get("started") or time.time() - tok["started"] < config.MIN_AD_SECS:
        return _err("The ad was not completed. Tap the button and watch it again.")
    await verify.complete(bot, tok)
    return web.json_response({"ok": True})


def make_app():
    app = web.Application()
    app.add_routes(routes)
    return app
