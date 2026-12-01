"""Small web server (Render needs an open port) + Monetag mini app API."""
import os
import time

from aiohttp import web

import config
from database import S, tokens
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
    if not user or not tok or user.get("id") != tok["uid"] or tok.get("kind") != "monetag":
        return None
    return tok


@routes.get("/")
async def home(_):
    return web.Response(text="Bot is running.")


@routes.get("/ad")
async def ad_page(_):
    return web.FileResponse(WEB, headers={"Cache-Control": "no-store"})


@routes.post("/api/ad/init")
async def ad_init(req):
    tok = await _auth(req)
    if not tok or tok.get("used") or time.time() - tok["t"] > 3600:
        return _err("This link has expired. Open it again from the bot.")
    if not S["monetag"]["zone"]:
        return _err("Ads are not set up yet.")
    return web.json_response({"ok": True, "zone": S["monetag"]["zone"]})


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
