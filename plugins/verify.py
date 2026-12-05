"""Verification logic (shortener or Monetag), 1/1 - 1/2 - 1/3 steps, free time, midnight reset."""
import secrets
import time

from pyrogram.types import WebAppInfo

import config
from database import S, get_user, is_premium, stats, tokens, users
from helpers import (BOT, fmt_duration, is_dead_user, ist_date, kb, log, mention, send_ui, shorten,
                     valid_until)


AD_PROVIDERS = ("monetag", "adsgram")


def ad_id(prov):
    """Monetag zone ID or AdsGram block ID."""
    return S[prov]["zone"] if prov == "monetag" else S[prov]["block"]


def eff_steps():
    return [i for i in range(1, int(S["steps"]) + 1) if S["vsteps"][str(i)]["on"]]


async def gate(uid, link):
    """None = user may get the file now. Otherwise a dict describing the verification needed."""
    prov = S["provider"]
    if prov == "off" or link.get("verify") == "off":
        return None
    if S["premium_on"] and await is_premium(uid):
        return None
    u = await get_user(uid) or {}
    t = time.time()

    # free usage limit: N files per period without verification
    fl = S["free_limit"]
    if fl["count"] > 0 and fl["period"] != 0:
        if t >= u.get("fu_reset", 0):
            u["fu_used"] = 0
            await users.update_one(
                {"_id": uid}, {"$set": {"fu_used": 0, "fu_reset": valid_until(t, fl["period"])}}
            )
        if u.get("fu_used", 0) < fl["count"]:
            return None

    # Monetag simple modes: one ad per opened link
    if prov in AD_PROVIDERS and S[prov]["mode"] != "by_time":
        mode, c = S[prov]["mode"], u.get("open_count", 0)
        n = max(1, int(S[prov]["some_n"]))
        ask = mode == "every" or (mode == "alternate" and c % 2 == 0) or (mode == "some" and c % n == 0)
        return {"mode": "once", "idx": 1, "pos": 1, "total": 1} if ask else None

    # by-time steps
    eff = eff_steps()
    m = len(eff)
    if m == 0:
        return None
    vstep, vtime = u.get("vstep", 0), u.get("vtime", 0)
    if vstep >= m:
        if t < u.get("free_until", 0):
            return None
        vstep = 0
    elif vstep > 0:
        dur = S["vsteps"][str(eff[vstep - 1])]["time"]
        # unfinished progress resets after midnight IST (not when the step itself runs "till midnight")
        if dur != -1 and u.get("vdate") != ist_date(t):
            vstep = 0
        elif t < valid_until(vtime, dur):
            return None
    if vstep != u.get("vstep", 0):
        await users.update_one({"_id": uid}, {"$set": {"vstep": vstep}})
    return {"mode": "step", "idx": eff[vstep], "pos": vstep + 1, "total": m}


async def send_prompt(client, chat_id, uid, g, payload, force=None):
    prov = force or S["provider"]
    direct = False
    token = secrets.token_urlsafe(12)
    rows = []
    if prov in AD_PROVIDERS:
        if not ad_id(prov) or not config.BASE_URL:
            await log(client, f"#ERROR\n⚠️ {prov.capitalize()} ID or BASE_URL is not set, users cannot verify.")
            return await client.send_message(chat_id, "⚠️ Verification is not available right now. Try again later.")
        rows.append([("🎬 Watch Ads 🎬", WebAppInfo(url=f"{config.BASE_URL}/ad?t={token}"), "success")])
        tut, tut_text = S[prov]["tutorial"], "🧊 How To Watch Ads 🧊"
    else:
        cfg = S["vsteps"][str(g["idx"])]
        if config.BASE_URL:
            # the user never sees the shortener link: the button opens our page, the page redirects after a few seconds
            verify_url = f"{config.BASE_URL}/verify/{token}"
        else:  # no BASE_URL set: old behaviour, direct shortener link
            direct = True
            verify_url = await shorten(cfg["api_url"], cfg["api_key"], f"https://t.me/{BOT['username']}?start=verify_{token}")
            if not verify_url:
                await log(client, f"#ERROR\n⚠️ Shortener of verification step {g['idx']} failed or is not set.")
                return await client.send_message(chat_id, "⚠️ Verification is not available right now. Try again later.")
        rows.append([("✅ Verify", verify_url, "success")])
        tut, tut_text = cfg["tutorial"], "📖 How To Verify"
    await tokens.insert_one({
        "_id": token, "uid": uid, "kind": prov, "mode": g["mode"], "idx": g["idx"], "pos": g["pos"],
        "total": g["total"], "payload": payload, "t": time.time(), "used": False, "direct": direct,
    })
    if tut:
        rows.append([(tut_text, tut, "primary")])
    if S["refer_on"]:
        rows.append([("👥 Refer and Earn Premium", "refer", "primary")])
    if S["premium_on"] and S["plans"]:
        rows.append([("💸 Buy Premium - No Need To Verify", "buy", "default")])

    if prov in AD_PROVIDERS:
        text = ("<blockquote>To open this link please click on Watch Ads button, watch a short ad and then press Open Link.\n\n"
                "If you do not know how to watch ads then click on How To Watch Ads button and watch the video.\n\n"
                "This is an ads-based access pass for this link.</blockquote>")
    else:
        text = ("<blockquote>To open this link please click on Verify button, complete the verification and then press Get File.\n\n"
                "If you do not know how to verify then click on How To Verify button and watch the video.\n\n"
                "This is a verification-based access pass for this link.</blockquote>")
    label = "ADS VERIFICATION" if prov in AD_PROVIDERS else "TOKEN VERIFICATION"
    if g["mode"] == "step":
        dur = S["free_dur"] if g["pos"] == g["total"] else S["vsteps"][str(g["idx"])]["time"]
        text += f"\n\n#{label.replace(' ', '_')}:- <b>{g['pos']}/{g['total']}</b>\n⏳ Valid for: <b>{fmt_duration(dur)}</b>"
    if S["premium_on"] and S["plans"]:
        text += ("\n\nIf you want direct files without any verifications then buy bot subscription ☺️\n\n"
                 "💵 Click on Buy Premium button to buy subscription")
    await send_ui(client, chat_id, text, kb(rows), prov if prov in AD_PROVIDERS else "verify")


async def complete(client, tok):
    """Marks a token verified, saves progress and tells the user. Safe to call twice."""
    r = await tokens.update_one({"_id": tok["_id"], "used": False}, {"$set": {"used": True}})
    if not r.modified_count:
        return False
    uid, t = tok["uid"], time.time()
    msg = "✅ <b>Your verification successfully completed.</b>"
    if tok["mode"] == "step":
        u = await get_user(uid) or {}
        if tok["pos"] == u.get("vstep", 0) + 1:
            upd = {"vstep": tok["pos"], "vtime": t, "vdate": ist_date(t)}
            if tok["pos"] >= tok["total"]:
                upd["free_until"] = valid_until(t, S["free_dur"])
            await users.update_one({"_id": uid}, {"$set": upd})
        if tok["pos"] >= tok["total"]:
            msg += f"\n\n🎉 Free access for: <b>{fmt_duration(S['free_dur'])}</b>"
        else:
            msg += f"\n\n⏳ Next verification in: <b>{fmt_duration(S['vsteps'][str(tok['idx'])]['time'])}</b>"
    d = ist_date()
    for k in (f"{d}:{tok['kind']}:{tok['idx']}", f"{d}:{tok['kind']}:all"):
        await stats.update_one({"_id": k}, {"$inc": {"n": 1}}, upsert=True)
    try:
        await send_ui(client, uid, msg, kb([[("📥 Get File", f"gf:{tok['_id']}")]]), "done")
    except Exception as e:
        if not is_dead_user(e):
            raise
        await users.update_one({"_id": uid}, {"$set": {"blocked": True}})  # blocked the bot meanwhile; the verification still counts
    u = await get_user(uid) or {}
    await log(client, f"#VERIFIED\n✅ Verification {tok['pos']}/{tok['total']} ({tok['kind']}) by "
                      f"{mention(uid, u.get('name'))} <code>{uid}</code>", key="verify_log")
    return True
