import asyncio
import logging
import os
import platform
import random
import time
from datetime import datetime

import aiohttp
from aiohttp import web
from pyrogram import Client, enums, idle

import config
import database
import helpers
import menu
import server
from database import S, migrate_links
from plugins.delivery import autodelete_loop

try:  # faster event loop (Linux). Safe to skip if it is not installed.
    import uvloop
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
except Exception:
    pass

logging.basicConfig(level=logging.INFO)
# quiet logs: no line for every ping, no library deprecation notices
logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
logging.getLogger("pyrogram.types").setLevel(logging.ERROR)
logging.getLogger("pyrogram.methods").setLevel(logging.ERROR)


async def supervise(name, make):
    """Runs a background loop forever. If it ever crashes the error is printed and it starts again."""
    while True:
        try:
            await make()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[{name}] crashed: {e.__class__.__name__}: {e} - restarting in 5s")
            await asyncio.sleep(5)


async def keepalive():
    """Calls our own public /health every ~4 minutes (Render spins a free service down after 15 minutes without traffic).
    It uses the shared HTTP session and always reads and closes the response."""
    url = f"{config.BASE_URL}/health"
    fails = 0
    while True:
        await asyncio.sleep(240 + random.randint(0, 30))
        try:
            async with helpers.http().get(url, timeout=aiohttp.ClientTimeout(total=25)) as resp:
                await resp.read()
            fails = 0
        except Exception as e:
            fails += 1
            print(f"keepalive ping failed ({fails}): {e.__class__.__name__}: {e}")


async def watchdog(app):
    """If the Telegram connection stays down for 5 minutes, exit so the host starts a fresh process."""
    down_since = None
    while True:
        await asyncio.sleep(60)
        if app.is_connected:
            down_since = None
            continue
        down_since = down_since or time.time()
        if time.time() - down_since > 300:
            print("watchdog: Telegram connection lost for 5 minutes, restarting the process")
            os._exit(1)


async def announce_start(app):
    """Log channel: #BOT_STARTED / #BOT_RESTARTED with version, time and reason."""
    r = S["restart"]
    if r:
        tag, reason = "#BOT_RESTARTED", f"Manual restart by {helpers.mention(r.get('by', 0), r.get('name', 'admin'))}"
    else:
        tag = "#BOT_STARTED"
        reason = "Render server restart or deploy (automatic)" if os.environ.get("RENDER") else "Server start (automatic)"
    now = datetime.now(helpers.IST).strftime("%d %b %Y, %I:%M:%S %p IST")
    await helpers.log(app, f"{tag}\n\n🤖 @{helpers.BOT['username']}\n🏷 Version: <b>{config.VERSION}</b>\n"
                           f"🕒 Time: <b>{now}</b>\n📌 Reason: <b>{reason}</b>")


async def main():
    # 1) the web server first: /health answers within milliseconds even while the rest is still starting (cold start friendly)
    runner = web.AppRunner(server.make_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.PORT, backlog=256).start()
    print(f"web server listening on port {config.PORT} | Python {platform.python_version()} | aiohttp {aiohttp.__version__}")
    app = None
    try:
        # 2) database and settings
        await S.load()
        moved = await migrate_links()
        saved = await database.cfg.find_one({"_id": "main"}) is not None
        print(f"MongoDB database '{database.db.name}' | settings stored: {saved} | links: "
              f"{await database.links.count_documents({})} (migrated {moved}) | users: {await database.users.count_documents({})}")
        werr = await database.write_test()
        print("MongoDB WRITE TEST:", "OK" if not werr else f"FAILED -> {werr}")

        # 3) Telegram
        app = Client(
            "filestore", api_id=config.API_ID, api_hash=config.API_HASH, bot_token=config.BOT_TOKEN,
            plugins=dict(root="plugins"), workers=50, parse_mode=enums.ParseMode.HTML, sleep_threshold=10,
        )
        await app.start()
        me = await app.get_me()
        helpers.BOT.update(username=me.username, id=me.id)
        server.bot = app
        server.READY = True

        asyncio.create_task(supervise("autodelete", lambda: autodelete_loop(app)))
        asyncio.create_task(supervise("watchdog", lambda: watchdog(app)))
        if config.BASE_URL and os.environ.get("KEEPALIVE", "1") != "0":
            asyncio.create_task(keepalive())
        await menu.set_menu(app)
        await announce_start(app)
        r = S["restart"]
        if r:  # bot was restarted from the settings panel
            try:
                await app.edit_message_text(r["chat"], r["id"], "✅ Bot restarted successfully.")
            except Exception:
                pass
            S["restart"] = None
            await S.save()

        print(f"@{me.username} is running")
        await idle()
    finally:  # clean shutdown on SIGTERM (redeploy / Render restart)
        server.READY = False
        if app is not None:
            try:
                await app.stop()
            except Exception:
                pass
        await helpers.close_http()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
