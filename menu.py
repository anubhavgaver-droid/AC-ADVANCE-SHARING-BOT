"""Telegram command menu: normal users see normal commands, admins see admin + normal commands."""
from pyrogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from helpers import all_admins

USER_CMDS = [("start", "Check I am alive"), ("id", "Get your Telegram ID"), ("myplan", "Your premium plan details"),
             ("redeem", "Redeem a premium code"), ("ping", "Check bot speed")]
ADMIN_CMDS = [("link", "Store a single message or file"), ("batch", "Store messages from a channel (first and last)"),
              ("custom_batch", "Store random messages one by one"), ("multiple_batch", "Store multiple random messages at once"),
              ("special_link", "Create, modify or delete a special link"), ("mylinks", "Your links and how often they were opened"), ("createcode", "Create premium redeem codes"),
              ("ban", "Ban a user"), ("unban", "Unban a user"), ("banlist", "List banned users"),
              ("broadcast", "Send a message to all users"), ("maintenance", "Turn maintenance mode on or off"), ("settings", "Bot settings"), ("dbinfo", "Database status")]


async def set_admin_menu(app, uid):
    try:  # works once the admin has started the bot
        await app.set_bot_commands([BotCommand(c, d) for c, d in ADMIN_CMDS + USER_CMDS], scope=BotCommandScopeChat(uid))
        return True
    except Exception as e:
        print(f"menu (admin {uid}) failed:", e)
        return False


async def reset_menu(app, uid):
    try:
        await app.delete_bot_commands(scope=BotCommandScopeChat(uid))
    except Exception as e:
        print(f"menu reset ({uid}) failed:", e)


async def set_menu(app):
    try:
        await app.set_bot_commands([BotCommand(c, d) for c, d in USER_CMDS], scope=BotCommandScopeDefault())
    except Exception as e:
        print("menu (users) failed:", e)
    for admin in all_admins():
        await set_admin_menu(app, admin)
