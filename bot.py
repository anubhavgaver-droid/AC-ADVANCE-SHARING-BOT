import asyncio
import logging

from aiohttp import web
from pyrogram import Client, enums, idle
from pyrogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

import config
import helpers
import server
import database
from database import S, migrate_links
from plugins.delivery import autodelete_loop

logging.basicConfig(level=logging.INFO)

USER_CMDS = [("start", "Check I am alive"), ("id", "Get your Telegram ID"), ("myplan", "Your premium plan details"),
             ("redeem", "Redeem a premium code"), ("ping", "Check bot speed")]
ADMIN_CMDS = [("link", "Store a single message or file"), ("batch", "Store messages from a channel (first and last)"),
              ("custom_batch", "Store random messages one by one"), ("multiple_batch", "Store multiple random messages at once"),
              ("special_link", "Link with its own settings"), ("createcode", "Create premium redeem codes"),
              ("settings", "Bot settings"), ("dbinfo", "Database status")]


async def set_menu(app):
    """Normal users see the normal commands, admins see admin + normal commands."""
    try:
        await app.set_bot_commands([BotCommand(c, d) for c, d in USER_CMDS], scope=BotCommandScopeDefault())
    except Exception as e:
        print("menu (users) failed:", e)
    for admin in config.ADMINS:
        try:  # works once the admin has started the bot
            await app.set_bot_commands([BotCommand(c, d) for c, d in ADMIN_CMDS + USER_CMDS],
                                       scope=BotCommandScopeChat(admin))
        except Exception as e:
            print(f"menu (admin {admin}) failed:", e)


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
    await set_menu(app)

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
