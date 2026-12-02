import asyncio
import logging
import os
from datetime import datetime

from aiohttp import web
from pyrogram import Client, enums, idle

import config
import helpers
import menu
import server
import database
from database import S, migrate_links
from plugins.delivery import autodelete_loop

logging.basicConfig(level=logging.INFO)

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
    await S.load()
    moved = await migrate_links()
    saved = await database.cfg.find_one({"_id": "main"}) is not None
    print(f"MongoDB database '{database.db.name}' | settings stored: {saved} | links: "
          f"{await database.links.count_documents({})} (migrated {moved}) | users: {await database.users.count_documents({})}")
    werr = await database.write_test()
    print("MongoDB WRITE TEST:", "OK" if not werr else f"FAILED -> {werr}")
    app = Client(
        "filestore", api_id=config.API_ID, api_hash=config.API_HASH, bot_token=config.BOT_TOKEN,
        plugins=dict(root="plugins"), workers=50, parse_mode=enums.ParseMode.HTML, sleep_threshold=10,
    )
    await app.start()
    me = await app.get_me()
    helpers.BOT.update(username=me.username, id=me.id)
    server.bot = app

    runner = web.AppRunner(server.make_app())
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.PORT).start()
    asyncio.create_task(autodelete_loop(app))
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

    print(f"@{me.username} is running on port {config.PORT}")
    await idle()
    await app.stop()


if __name__ == "__main__":
    asyncio.run(main())
