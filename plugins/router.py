"""Tiny conversation state: lets the bot ask something and handle the next message."""
import time

from pyrogram import Client, filters
from pyrogram.types import ReplyKeyboardRemove

STATE: dict = {}
ACTIONS: dict = {}
TTL = 600  # auto-cancel after ten minutes of inactivity


def action(name):
    def deco(fn):
        ACTIONS[name] = fn
        return fn

    return deco


def set_state(uid, name, **ctx):
    STATE[uid] = {"action": name, "t": time.time(), **ctx}


def clear_state(uid):
    return STATE.pop(uid, None)


def _has_state(_, __, m):
    uid = m.from_user.id if m.from_user else 0
    st = STATE.get(uid)
    if not st:
        return False
    if time.time() - st["t"] > TTL:
        STATE.pop(uid, None)
        return False
    return not (m.text and m.text.startswith("/"))


HAS_STATE = filters.create(_has_state)


@Client.on_message(filters.private & HAS_STATE, group=1)
async def _router(client, m):
    st = STATE.get(m.from_user.id)
    if not st:
        return
    st["t"] = time.time()
    fn = ACTIONS.get(st["action"])
    if fn:
        await fn(client, m, st)


@Client.on_message(filters.command("cancel") & filters.private)
async def _cancel(client, m):
    if clear_state(m.from_user.id):
        await m.reply("❌ Process cancelled.", reply_markup=ReplyKeyboardRemove())
    else:
        await m.reply("Nothing to cancel.")
