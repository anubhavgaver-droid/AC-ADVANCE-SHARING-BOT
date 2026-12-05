"""Admin settings panel (inline buttons). Everything is stored in MongoDB and applies instantly."""
import asyncio
import html
import os
import secrets
import sys
import time
from datetime import datetime

from pyrogram import Client, filters
from pyrogram.enums import ChatMemberStatus

import config
import database
from database import S, add_premium, stats, users
import menu
from plugins import guard
from helpers import (ADMIN, BOT, HASHTAGS, Copy, IST, edit_ui, fmt_duration, fwd_info, is_admin, ist_date, is_owner, kb, log,
                     mention, parse_duration)
from plugins.router import action, clear_state, set_state

SCREENS = {}
CANCEL_LINE = "\n\n/cancel - cancel this process."


def screen(name):
    def d(fn):
        SCREENS[name] = fn
        return fn
    return d


def ok(b):
    return "✅" if b else "❌"


def esc(x):
    return html.escape(str(x))


def back(to="main"):
    return ("« Back", f"s:{to}")


# ================================================================ screens
@screen("main")
def sc_main():
    rows = [
        [("🎯 Monetag Ads", "s:mt"), ("📺 AdsGram Ads", "s:ag")], [("💸 Premium Plan", "s:pp")], [("🆓 Free Usage Limit", "s:fl")],
        [("🌍 Refer and Earn", "s:rf")], [("⏰ Token Verification", "s:tv")], [("📢 Force Subscribe", "s:fs")],
        [("🍿 Caption", "s:cap"), ("🖼 Thumbnail", "s:th")], [("🔘 Button", "s:bt"), ("♻️ Auto Delete", "s:ad")],
        [("♾ Permanent Link", "s:pl"), ("🎭 Start Sticker", "s:ss")], [(f"🔒 Protect Content {ok(S['protect'])}", "s:prot")],
        [("🗄 Database Channel", "s:db"), ("📜 Log Channel", "s:lg")], [("👮 Admins", "s:am"), ("🚫 Ban & Spam", "s:bn")], [("🛠 Maintenance", "s:mn"), ("🔄 Restart", "s:rs")],
        [("« Back", "home")],
    ]
    return "⚙️ <b>Settings</b>\n\nCustomize your bot as per your need.", kb(rows)


# ---------------------------------------------------------------- Monetag
@screen("mt")
def sc_mt():
    m = S["monetag"]
    mode = {"every": "Every link", "some": f"Some links (1 ad per {m['some_n']} links)",
            "alternate": "Alternate links", "by_time": "By time"}[m["mode"]]
    text = ("🎯 <b>Monetag Ads</b>\n\n<blockquote>Users watch a short ad in a web app to unlock your links and you earn "
            "from your own Monetag account. Ads can be asked on every link, some links, alternate links, or by time "
            "(just like token verification: 1/1, 1/2 or 1/3 steps).</blockquote>\n\n"
            f"Mode: <b>{mode}</b>\nZone ID: <code>{esc(m['zone']) or 'not set'}</code>\n"
            f"Verification provider: <b>{S['provider']}</b>")
    rows = [[("🔑 Monetag Account", "s:mta")], [("🎬 Ads Tutorial", "s:mtt")], [("🎛 Ads Mode", "s:mtm")],
            [("⏰ Steps & Time", "s:tv")], [("🎓 Total Ads Watched Today", "s:mts")],
            [(f"🎯 Monetag Ads - {ok(S['provider'] == 'monetag')}", "s:mtp")], [back()]]
    return text, kb(rows)


@screen("mt_acc")
def sc_mt_acc():
    z = S["monetag"]["zone"]
    text = ("🔑 <b>Monetag Account</b>\n\n<blockquote>Zone ID: your Monetag Telegram Mini App zone (rewarded interstitial).\n\n"
            f"In your Monetag account add your bot @{BOT['username']} as your Telegram Mini App, create a zone and "
            f"send its ID here.</blockquote>\n\nWeb app URL: <code>{config.BASE_URL or 'set BASE_URL'}/ad</code>\n\n"
            + (f"Zone ID: <code>{esc(z)}</code>" if z else "You didn't add any zone ID"))
    return text, kb([[("📋 Copy Web App URL", Copy(f"{config.BASE_URL}/ad"))], [("Set Zone ID", "s:mtz")],
                     [("Delete Zone ID", "s:mtzd")], [back("mt")]])


@screen("mt_mode")
def sc_mt_mode():
    cur = S["monetag"]["mode"]
    text = ("🎛 <b>Ads Mode</b>\n\n<blockquote>• Every link: ads on every link a user opens.\n"
            "• Some links: 1 ad after every N links (you set N).\n• Alternate links: ads on 1st link, no ads on 2nd, ads on 3rd...\n"
            "• By time: after the ad(s) the user gets no ads for the time you set (like token verification).</blockquote>")
    rows = [[(f"{ok(cur == k)} {t}" if cur == k else t, f"s:mtmm:{k}")] for k, t in
            (("every", "Every Link"), ("some", "Some Links"), ("alternate", "Alternate Links"), ("by_time", "By Time"))]
    return text, kb(rows + [[back("mt")]])


# ---------------------------------------------------------------- AdsGram (same idea as Monetag)
@screen("ag")
def sc_ag():
    m = S["adsgram"]
    mode = {"every": "Every link", "some": f"Some links (1 ad per {m['some_n']} links)",
            "alternate": "Alternate links", "by_time": "By time"}[m["mode"]]
    text = ("📺 <b>AdsGram Ads</b>\n\n<blockquote>Users watch a short AdsGram ad in a mini app to unlock your links and you earn "
            "from your own AdsGram account. Works exactly like Monetag: every link, some links, alternate links, or by time "
            "(1/1, 1/2 or 1/3 steps).</blockquote>\n\n"
            f"Mode: <b>{mode}</b>\nBlock ID: <code>{esc(m['block']) or 'not set'}</code>\n"
            f"Verification provider: <b>{S['provider']}</b>\n\nOnly one provider runs at a time (Shortener, Monetag or AdsGram).")
    rows = [[("🔑 AdsGram Account", "s:aga")], [("🎬 Ads Tutorial", "s:agt")], [("🎛 Ads Mode", "s:agm")],
            [("⏰ Steps & Time", "s:tv")], [("🎓 Total Ads Watched Today", "s:ags")],
            [("🔔 Reward URL", "s:agr")], [(f"📺 AdsGram Ads - {ok(S['provider'] == 'adsgram')}", "s:agp")], [back()]]
    return text, kb(rows)


@screen("ag_acc")
def sc_ag_acc():
    b = S["adsgram"]["block"]
    text = ("🔑 <b>AdsGram Account</b>\n\n<blockquote>1. Open partner.adsgram.ai → Platforms → New ad platform (TMA) and fill:\n"
            f"• Telegram direct link: <code>https://t.me/{BOT['username']}</code>\n"
            f"• Web app URL: <code>{config.BASE_URL or 'set BASE_URL'}/ad</code>\n• Bot ID: <code>{BOT['id']}</code>\n\n"
            "2. Inside that platform create a block (Reward or Interstitial) and send its Block ID here.</blockquote>\n\n"
            + (f"Block ID: <code>{esc(b)}</code>" if b else "You didn't add any block ID"))
    return text, kb([[("📋 Copy Direct Link", Copy(f"https://t.me/{BOT['username']}")),
                      ("📋 Copy Web App URL", Copy(f"{config.BASE_URL}/ad"))], [("📋 Copy Bot ID", Copy(str(BOT["id"])))],
                     [("Set Block ID", "s:agz")], [("Delete Block ID", "s:agzd")], [back("ag")]])


@screen("ag_rw")
def sc_ag_rw():
    m = S["adsgram"]
    url = f"{config.BASE_URL or 'set BASE_URL'}/reward/adsgram?userid=[userId]&key={m['secret']}"
    text = ("🔔 <b>AdsGram Reward URL</b>\n\n<blockquote>AdsGram's server calls this link when a user finishes a rewarded ad. "
            "With the server check ON, a verification counts only after AdsGram confirms it, so nobody can fake it.\n\n"
            "Paste the link below in AdsGram → your block → Reward url. Keep <code>[userId]</code> exactly as it is.</blockquote>\n\n"
            f"<code>{esc(url)}</code>\n\nServer check: {'ON ✅' if m['reward_check'] else 'OFF ❌'}\n"
            "Turn it ON only after the Reward URL is saved in AdsGram, and only for Reward blocks.")
    return text, kb([[("📋 Copy Reward URL", Copy(url))], [(f"Server Check - {'ON ✅' if m['reward_check'] else 'OFF ❌'}", "s:agrt")],
                     [("🔄 New Secret Key", "s:agrn")], [back("ag")]])


@screen("ag_mode")
def sc_ag_mode():
    cur = S["adsgram"]["mode"]
    text = ("🎛 <b>Ads Mode (AdsGram)</b>\n\n<blockquote>• Every link: an ad on every link a user opens.\n"
            "• Some links: 1 ad after every N links (you set N).\n• Alternate links: ads on 1st link, no ads on 2nd, ads on 3rd...\n"
            "• By time: steps and free time from Token Verification.</blockquote>")
    rows = [[(f"{ok(cur == k)} {t}" if cur == k else t, f"s:agmm:{k}")] for k, t in
            (("every", "Every Link"), ("some", "Some Links"), ("alternate", "Alternate Links"), ("by_time", "By Time"))]
    return text, kb(rows + [[back("ag")]])


# ---------------------------------------------------------------- Premium
@screen("pp")
def sc_pp():
    text = ("💎 <b>Premium Plan</b>\n\n<blockquote>A paid subscription that gives users ad-free access, faster downloads "
            "and exclusive entry to restricted files or groups.</blockquote>")
    rows = [[("📝 Premium Plan Message", "s:ppm")], [("➕ Add Premium User", "s:ppa")], [("➖ Remove Premium User", "s:ppr")],
            [("📋 Premium Users List", "s:ppl")], [("💰 Plans & Prices", "s:ppp")], [("🏦 UPI Setup", "s:ppu")],
            [(f"💎 Premium is {'ON' if S['premium_on'] else 'OFF'} {ok(S['premium_on'])}", "s:ppo")], [back()]]
    return text, kb(rows)


@screen("pp_plans")
def sc_pp_plans():
    lines = "\n".join(f"{i + 1}. {p['days']} days — ₹{p['price']}" for i, p in enumerate(S["plans"])) or "No plans yet."
    text = f"💰 <b>Plans & Prices</b>\n\n{lines}"
    rows = [[(f"🗑 Delete: {p['days']} days — ₹{p['price']}", f"s:ppd:{i}")] for i, p in enumerate(S["plans"])]
    return text, kb(rows + [[("➕ Add Plan", "s:ppn")], [back("pp")]])


@screen("pp_upi")
def sc_pp_upi():
    text = (f"🏦 <b>UPI Setup</b>\n\nUPI ID: <code>{esc(S['upi_id']) or 'not set'}</code>\n"
            f"Payee name: <code>{esc(S['upi_name']) or 'not set'}</code>\n\nA QR code is generated automatically for every plan.")
    return text, kb([[("Set UPI ID", "s:ppy")], [("Set Payee Name", "s:ppe")], [back("pp")]])


# ---------------------------------------------------------------- Free usage limit / refer
@screen("fl")
def sc_fl():
    fl = S["free_limit"]
    state = f"{fl['count']} files per {fmt_duration(fl['period'])}" if fl["count"] and fl["period"] else "🚫 DISABLED (unlimited access)"
    text = ("🆓 <b>Free Usage Limit</b>\n\n<blockquote>Controls how many files a user can access for free through your share "
            "link, per period (days, weeks, months). After the limit is reached the user must verify or buy premium.\n\n"
            "If no limit is set this feature is disabled. It only works when premium or token verification is enabled.\n\n"
            f"Example: 5 files every 1 month.</blockquote>\n\nFree usage limit: <b>{state}</b>")
    return text, kb([[("Set Free Usage Limit", "s:fls")], [("Delete Free Usage Limit", "s:fld")], [back()]])


@screen("rf")
def sc_rf():
    text = ("🌍 <b>Refer and Earn</b>\n\n<blockquote>When a user shares their referral link and a new user joins with it, the "
            f"user earns <b>{S['refer_days']} day(s)</b> of free premium, in which no token verification is needed.\n\n"
            "Enable: users can refer and earn premium.\nDisable: referral does not work.</blockquote>\n\n"
            f"Refer mode - {'Enabled ✅' if S['refer_on'] else 'Disabled ❌'}")
    return text, kb([[("Disable ❌" if S["refer_on"] else "Enable ✅", "s:rft")], [("🎁 Set Premium Days", "s:rfd")], [back()]])


# ---------------------------------------------------------------- Token verification
@screen("tv")
def sc_tv():
    n = int(S["steps"])
    text = ("⏰ <b>Token Verification</b>\n\n<blockquote>Users watch ads or open a shortener link to unlock bot access for the "
            "time you set, and you earn whenever a user clicks. Pick how many steps (1/1, 1/2 or 1/3). Unfinished progress "
            "resets at midnight (IST).</blockquote>\n\n"
            f"Provider: <b>{S['provider']}</b> (shortener / monetag / adsgram)\n"
            "If an ad cannot load (network block or no ad), the user can switch to the shortener, when it is set up.\nSteps: <b>{n}</b>\nFree time after the last step: <b>{fmt_duration(S['free_dur'])}</b>")
    rows = [[("⏰ First Verification", "s:vs:1")], [("⏰ Second Verification", "s:vs:2")], [("⏰ Third Verification", "s:vs:3")],
            [(f"{ok(n == k)} 1/{k}" if n == k else f"1/{k}", f"s:tvn:{k}") for k in (1, 2, 3)],
            [("⏳ Free Time After All Steps", "s:tvd")],
            [(f"🔗 Shortener Verification - {ok(S['provider'] == 'shortener')}", "s:tvp")],
            [(f"Ads fail → Shortener - {'ON ✅' if S['ad_fallback'] else 'OFF ❌'}", "s:tvf")],
            [("📢 Verify Log Channel", "s:tvl")], [back()]]
    return text, kb(rows)


@screen("tv_dur")
def sc_tv_dur():
    text = (f"⏳ <b>Free time after all steps</b>\n\nCurrent: <b>{fmt_duration(S['free_dur'])}</b>\n\n"
            "After the user completes the last step, no verification is asked for this long.")
    rows = [[("8 hours", "s:tvdq:28800"), ("12 hours", "s:tvdq:43200")], [("1 day", "s:tvdq:86400"), ("2 days", "s:tvdq:172800")],
            [("Till midnight (IST)", "s:tvdq:-1")], [("✏️ Custom time", "s:tvdc")], [back("tv")]]
    return text, kb(rows)


@screen("vs")
def sc_vs(i):
    c = S["vsteps"][str(i)]
    name = {"1": "First", "2": "Second", "3": "Third"}[str(i)]
    text = (f"⏰ <b>{name} Token Verification</b>\n\nShortener: <code>{esc(c['api_url']) or 'not set'}</code>\n"
            f"Tutorial: {esc(c['tutorial']) or 'not set'}\nTime (valid after this step): <b>{fmt_duration(c['time'])}</b>\n"
            f"Status: {ok(c['on'])}")
    rows = [[("🔗 Verify Shortener", f"s:vss:{i}")], [("🍿 Verify Tutorial", f"s:vst:{i}")], [("⏳ Verify Time", f"s:vsi:{i}")],
            [("🎓 Total User Verified Today", f"s:vsn:{i}")], [(f"🔒 Verify - {ok(c['on'])}", f"s:vso:{i}")], [back("tv")]]
    return text, kb(rows)


@screen("vs_time")
def sc_vs_time(i):
    text = (f"⏳ <b>Verify time</b>\n\nCurrent: <b>{fmt_duration(S['vsteps'][str(i)]['time'])}</b>\n\n"
            "How long the user stays free after this step, before the next verification is asked. For the last step the "
            "“Free Time After All Steps” setting is used.")
    rows = [[("30 min", f"s:vsq:{i}:1800"), ("1 hour", f"s:vsq:{i}:3600")], [("6 hours", f"s:vsq:{i}:21600"), ("12 hours", f"s:vsq:{i}:43200")],
            [("Till midnight (IST)", f"s:vsq:{i}:-1")], [("✏️ Custom time", f"s:vsc:{i}")], [back(f"vs:{i}")]]
    return text, kb(rows)


# ---------------------------------------------------------------- Force subscribe
@screen("fs")
def sc_fs():
    text = ("📢 <b>Force Subscribe</b>\n\n<blockquote>Users must join your channel(s) before they can access files.\n\n"
            "Direct join: the user clicks a join button and the bot checks membership instantly.\n"
            "Join request: the user sends a request to join a private channel, then can access files.\n\n"
            "You can add multiple channels.</blockquote>\n\n"
            f"Force subscribe - {'ON ✅' if S['fsub_on'] else 'OFF ❌'}")
    rows = [[(c["title"], f"s:fsc:{i}")] for i, c in enumerate(S["fsub_channels"])]
    rows += [[("➕ Add Channel ➕", "s:fsa")], [("OFF Force Subscribe" if S["fsub_on"] else "ON Force Subscribe", "s:fst")],
             [("Force Subscribe Message", "s:fsg")], [back()]]
    return text, kb(rows)


@screen("fs_ch")
def sc_fs_ch(i):
    c = S["fsub_channels"][int(i)]
    text = (f"📄 <b>Your channel</b>\n\n- Title: <code>{esc(c['title'])}</code>\n- Channel ID: <code>{c['id']}</code>\n"
            f"- Username: {esc(c.get('username') or 'private')}\n- Mode: {'Join Request' if c['mode'] == 'request' else 'Direct Join'}")
    return text, kb([[("🗑 Remove Channel", f"s:fsr:{i}")], [back("fs")]])


# ---------------------------------------------------------------- Look & feel
@screen("cap")
def sc_cap():
    text = ("🍿 <b>Caption</b>\n\n<blockquote>A custom caption added to every media file the bot sends. Use <code>{caption}</code> "
            "to keep the original caption. HTML is supported.</blockquote>\n\n" + (S["caption"] or "No caption set."))
    return text, kb([[("Set Caption", "s:capa")], [("Delete Caption", "s:capd")], [back()]])


THUMBS = [("default", "🖼 All other screens"), ("start", "🏠 Start / Home"), ("help", "🆘 Help"), ("about", "ℹ️ About"),
          ("features", "✨ Features"), ("verify", "⏰ Token Verification"), ("monetag", "🎯 Monetag Ads"), ("adsgram", "📺 AdsGram Ads"),
          ("done", "✅ Verification Complete"), ("fsub", "📢 Force Subscribe"), ("premium", "💎 Premium Plans"),
          ("autodel", "♻️ Auto Delete Notice")]


def _has_thumb(key):
    return bool(S["thumb"] if key == "default" else S["thumbs"].get(key))


@screen("th")
def sc_th():
    text = ("🖼 <b>Thumbnail</b>\n\n<blockquote>Pick a screen and add or delete its own photo. A screen without its own photo "
            "uses “All other screens”. Photos show on the start page, verification, ads, force subscribe, premium, auto delete "
            "and more.\n\nBlur: one switch for all photos. ON shows every thumbnail blurred (Telegram spoiler, tap to reveal), OFF shows them normal.</blockquote>")
    rows = [[(f"🌫 Blur All Thumbnails - {'ON ✅' if S['thumb_blur'] else 'OFF ❌'}", "s:thb")]]
    rows += [[(f"{label} {ok(_has_thumb(k))}", f"s:thk:{k}")] for k, label in THUMBS]
    return text, kb(rows + [[back()]])


@screen("th_key")
def sc_th_key(key):
    label = dict(THUMBS)[key]
    text = f"🖼 <b>{label}</b>\n\nPhoto: {'set ✅' if _has_thumb(key) else 'not set ❌'}"
    return text, kb([[("Set Thumbnail", f"s:ths:{key}")], [("Delete Thumbnail", f"s:thd:{key}")], [back("th")]])


@screen("bt")
def sc_bt():
    cur = "\n".join(" | ".join(f"{b['text']}" for b in row) for row in S["buttons"]) or "No buttons set."
    text = ("🔘 <b>Message Button</b>\n\n<blockquote>Create custom URL buttons for your stored messages. The bot attaches them to "
            "every file it sends.\n\n• Up to two buttons per row\n• Multiple rows supported</blockquote>\n\n" + esc(cur))
    return text, kb([[("Add Button", "s:bta")], [("Delete All Buttons", "s:btd")], [back()]])


@screen("ad")
def sc_ad():
    text = ("♻️ <b>Message Auto Delete</b>\n\n<blockquote>If time is set, the bot automatically deletes the sent files. This "
            "prevents the bot from getting banned or copyright claims.</blockquote>\n\n"
            f"Auto delete - {'ON ✅' if S['autodel_on'] else 'OFF ❌'}\nDelete time - {fmt_duration(S['autodel_time'])}")
    rows = [[("Set Time", "s:adt")], [("OFF Auto Delete" if S["autodel_on"] else "ON Auto Delete", "s:ado")],
            [("Auto Delete Message", "s:adm")], [(f"Get File Again Button - {ok(S['getagain'])}", "s:adg")], [back()]]
    return text, kb(rows)


@screen("pl")
def sc_pl():
    text = ("♾ <b>Permanent Link</b>\n\n<blockquote>Generated links go through your redirector page, so they keep working even "
            "if the bot username changes. Put your redirector URL below.</blockquote>\n\n"
            f"Status: {ok(S['perm_on'])}\n"
            f"Redirector: <code>{esc(S['perm_base']) or 'built-in (your server /go/...)'}</code>\n\n"
            "Put your Vercel redirector URL here (example: https://your-redirector.vercel.app). Links become "
            "<code>redirector/?p=&lt;code&gt;</code> and the page asks this bot's server for the current bot username, "
            "so they keep working after you change the bot token.\n\n"
            "Leave it empty to use the built-in link on your own server.")
    return text, kb([[(f"Permanent Link - {ok(S['perm_on'])}", "s:plt")], [("Set Redirector URL", "s:plu")],
                     [("Use Built-in Link", "s:plc")], [back()]])


def _chan_screen(key, title, note):
    v = S[key] or (config.DB_CHANNEL if key == "db_channel" else config.LOG_CHANNEL if key == "log_channel" else 0)
    return f"{title}\n\n<blockquote>{note}</blockquote>\n\nCurrent: <code>{v or 'not set'}</code>"


@screen("db")
def sc_db():
    return _chan_screen("db_channel", "🗄 <b>Database Channel</b>", "Files from /link, /custom_batch, /multiple_batch and /special_link are saved here. Make the bot admin."), \
        kb([[("Set Database Channel", "s:dba")], [back()]])


@screen("lg")
def sc_lg():
    text = _chan_screen("log_channel", "📜 <b>Log Channel</b>",
                           "New users, verifications, payment screenshots, errors and bot start / restart messages (with version, time "
                           "and reason) are sent here with hashtags. Make the bot admin.")
    return text + "\n\n" + HASHTAGS, kb([[("Set Log Channel", "s:lga")], [("📋 Send Hashtag List To Channel", "s:lgh")],
                                          [("🔔 Send Test Message", "s:lgt")], [back()]])


@screen("ss")
def sc_ss():
    ss = S["start_sticker"]
    text = ("🎭 <b>Start Sticker</b>\n\n<blockquote>When a user starts the bot, this sticker is sent first. After the time you set it "
            "is deleted and the welcome message appears.</blockquote>\n\n"
            f"Status: {'ON ✅' if ss['on'] else 'OFF ❌'}\nSticker: {'set ✅' if ss['file_id'] else 'not set ❌'}\n"
            f"Time: <b>{ss['secs']:g} seconds</b>")
    rows = [[("Set Sticker", "s:sss"), ("Delete Sticker", "s:ssd")], [(f"Start Sticker - {'ON ✅' if ss['on'] else 'OFF ❌'}", "s:sso")],
            [("⏱ Set Time", "s:sst"), ("👁 Preview", "s:ssp", "primary")], [back()]]
    return text, kb(rows)


@screen("mn")
def sc_mn():
    mt = S["maintenance"]
    text = ("🛠 <b>Maintenance mode</b>\n\n<blockquote>When ON the bot works only for admins. Everyone else sees the message below. "
            "Use it while you change the database, channels or settings.</blockquote>\n\n"
            f"Status: {'ON ✅' if mt['on'] else 'OFF ❌'}\n\nMessage users see:\n{esc(mt['msg'])}")
    return text, kb([[(f"Maintenance - {'ON ✅' if mt['on'] else 'OFF ❌'}", "s:mnt")], [("Set Message", "s:mnm")], [back()]])


@screen("bn")
def sc_bn():
    a = S["antispam"]
    text = ("🚫 <b>Ban & Spam</b>\n\n<blockquote>Banned users cannot use the bot at all. Anti-spam mutes a user for a short time "
            "when they send too many requests too fast. Admins are never limited.</blockquote>\n\n"
            f"Banned users: <b>{len(guard.BANNED)}</b>\nAnti-spam: {'ON ✅' if a['on'] else 'OFF ❌'}\n"
            f"Rule: more than <b>{a['limit']}</b> requests in <b>{a['window']}s</b> = muted for <b>{a['mute']}s</b>")
    rows = [[("🚫 Ban User", "s:bnb", "danger"), ("♻️ Unban User", "s:bnu", "success")], [("📋 Banned List", "s:bnl")],
            [(f"Anti-Spam - {'ON ✅' if a['on'] else 'OFF ❌'}", "s:bns")], [("⚙️ Anti-Spam Limits", "s:bnc")]]
    return text, kb(rows + [[back()]])


@screen("admins")
def sc_admins():
    owners = "\n".join(f"👑 <code>{i}</code>" for i in config.ADMINS) or "-"
    info = S["admin_info"]
    name = lambda i: esc(info.get(str(i), {}).get("name") or "Admin")
    extra = "\n".join(f"👮 {name(i)} <code>{i}</code>" for i in S["admins"]) or "No extra admins yet."
    text = ("👮 <b>Admins</b>\n\n<b>Owners</b> (set in Render, cannot be removed)\n" + owners + "\n\n<b>Admins</b>\n" + extra +
            "\n\nAdmins can use /settings and every admin command. Only owners can add or remove admins.")
    rows = [[("➕ Add Admin", "s:ama", "success")]]
    rows += [[(f"Remove {name(i)} {i}", f"s:amr:{i}", "danger")] for i in S["admins"]]
    return text, kb(rows + [[back()]])


# ================================================================ callbacks
async def go(q, name, *a):
    text, markup = SCREENS[name](*a)
    await edit_ui(q.message, text, markup)


async def ask(q, act, prompt, **ctx):
    set_state(q.from_user.id, act, panel=(q.message.chat.id, q.message.id), **ctx)
    await q.answer()
    await q.message.reply(prompt + CANCEL_LINE)


NAV = {"main": "main", "mt": "mt", "mta": "mt_acc", "mtm": "mt_mode", "ag": "ag", "aga": "ag_acc", "agm": "ag_mode", "pp": "pp", "ppp": "pp_plans", "ppu": "pp_upi",
       "fl": "fl", "rf": "rf", "tv": "tv", "tvd": "tv_dur", "fs": "fs", "cap": "cap", "th": "th", "thk": "th_key", "bt": "bt", "ad": "ad",
       "pl": "pl", "db": "db", "lg": "lg", "am": "admins", "mn": "mn", "ss": "ss", "vs": "vs", "vsi": "vs_time", "fsc": "fs_ch"}
TOGGLES = {"tvf": ("ad_fallback", "tv"), "thb": ("thumb_blur", "th"), "ppo": ("premium_on", "pp"), "fst": ("fsub_on", "fs"), "ado": ("autodel_on", "ad"), "adg": ("getagain", "ad"),
           "plt": ("perm_on", "pl"), "prot": ("protect", "main"), "rft": ("refer_on", "rf")}
ASKS = {  # name: (action, prompt)
    "agz": ("ag_block", "Now send me your AdsGram Block ID (example: 12345 or int-12345)."),
    "agt": ("ag_tut", "Send the link of your ads tutorial video."),
    "mtz": ("mt_zone", "Now send me your Monetag Zone ID."), "mtt": ("mt_tut", "Send the link of your ads tutorial video."),
    "ppm": ("pp_msg", "Send the new premium plan message (HTML allowed)."),
    "ppa": ("pp_add", "Send me the user ID to add premium."), "ppr": ("pp_rm", "Send me the user ID to remove premium."),
    "ppn": ("pp_plan", "Send plans, one per line: <code>days price</code>\nExample:\n<code>7 15\n30 45\n60 100</code>"),
    "ppy": ("pp_upi", "Send your UPI ID (example: name@bank)."), "ppe": ("pp_payee", "Send the payee name shown in the UPI app."),
    "fls": ("fl_set", "Send the limit as <code>files period</code>\nExample: <code>5 1month</code> or <code>3 7d</code>"),
    "rfd": ("rf_days", "Send how many premium days a referral gives (example: 1)."),
    "tvdc": ("tv_dur", "Send the time (example: <code>12h</code>, <code>2d</code>, <code>1d 6h</code>, or <code>midnight</code>)."),
    "tvl": ("tv_log", "Forward a message from your verify log channel, or send its ID. Make me admin there."),
    "fsa": ("fs_add", "Forward a message from your force subscribe channel with forward tag and make me admin in that channel with full rights."),
    "fsg": ("fs_msg", "Send the new force subscribe message (HTML allowed)."),
    "capa": ("cap_set", "Send the caption. Use <code>{caption}</code> to keep the original caption."),
    "bta": ("bt_add", "Send buttons like this:\n<code>Text - https://link.com</code>\nTwo in one row:\n<code>Text 1 - https://a.com && Text 2 - https://b.com</code>\nOne row per line."),
    "adt": ("ad_time", "Send the delete time (example: <code>30m</code>, <code>1h</code>)."),
    "adm": ("ad_msg", "Send the auto delete message. Use <code>{time}</code> for the delete time (HTML allowed)."),
    "plu": ("pl_url", "Send your redirector URL (example: https://your-redirector.vercel.app/)."),
    "plp": ("pl_param", "Send the query parameter name your redirector reads (example: <code>url</code>)."),
    "sss": ("ss_set", "Send the sticker you want to use (any sticker)."),
    "sst": ("ss_time", "Send how many seconds the sticker should stay (example: <code>2</code>, or <code>0.5</code> to <code>60</code>)."),
    "mnm": ("mn_msg", "Send the message users should see during maintenance (HTML allowed)."),
    "bnb": ("bn_ban", "Send the user ID to ban. You can add a reason after it.\nExample: <code>123456789 spam</code>"),
    "bnu": ("bn_unban", "Send the user ID to unban."),
    "bnc": ("bn_cfg", "Send <code>limit window mute</code> in numbers.\nExample: <code>8 10 30</code> = more than 8 requests in 10 seconds mutes the user for 30 seconds."),
    "ama": ("admin_add", "Send the user ID of the new admin, or forward a message from that user."),
    "dba": ("chan_db", "Forward a message from your database channel, or send its ID. Make me admin there."),
    "lga": ("chan_log", "Forward a message from your log channel, or send its ID. Make me admin there."),
}
PENDING_FS = {}


@Client.on_callback_query(filters.regex(r"^s:") & ADMIN)
async def panel(client, q):
    name, *a = q.data.split(":")[1:]
    uid = q.from_user.id
    if name in ("am", "ama", "amr") and not is_owner(uid):
        return await q.answer("Only the owner can manage admins.", show_alert=True)
    if name == "bn":
        await guard.ensure()
        await go(q, "bn")
    elif name in NAV:
        await go(q, NAV[name], *a)
    elif name in TOGGLES:
        key, scr = TOGGLES[name]
        S[key] = not S[key]
        await S.save()
        await go(q, scr)
    elif name in ASKS:
        await ask(q, *ASKS[name])
    elif name == "close":
        await q.message.delete()
    elif name == "mtzd":
        S["monetag"]["zone"] = ""
        await S.save()
        await go(q, "mt_acc")
    elif name == "agr":
        if not S["adsgram"]["secret"]:
            S["adsgram"]["secret"] = secrets.token_urlsafe(18)
            await S.save()
        await go(q, "ag_rw")
    elif name == "agrt":
        if not S["adsgram"]["reward_check"] and not S["adsgram"]["secret"]:
            return await q.answer("Open Reward URL first.", show_alert=True)
        S["adsgram"]["reward_check"] = not S["adsgram"]["reward_check"]
        await S.save()
        await go(q, "ag_rw")
    elif name == "agrn":
        S["adsgram"]["secret"] = secrets.token_urlsafe(18)
        await S.save()
        await go(q, "ag_rw")
    elif name == "agzd":
        S["adsgram"]["block"] = ""
        await S.save()
        await go(q, "ag_acc")
    elif name == "agp":  # shortener, Monetag and AdsGram never run together
        S["provider"] = "off" if S["provider"] == "adsgram" else "adsgram"
        await S.save()
        await go(q, "ag")
    elif name == "agmm":
        if a[0] == "some":
            return await ask(q, "ag_some", "After how many links should an ad be asked? Send a number (example: 3).")
        S["adsgram"]["mode"] = a[0]
        await S.save()
        await go(q, "ag_mode")
    elif name == "ags":
        n = (await stats.find_one({"_id": f"{ist_date()}:adsgram:all"}) or {}).get("n", 0)
        await q.answer(f"Total AdsGram ads watched today: {n}", show_alert=True)
    elif name == "mtp":  # monetag and shortener never run together
        S["provider"] = "off" if S["provider"] == "monetag" else "monetag"
        await S.save()
        await go(q, "mt")
    elif name == "tvp":
        S["provider"] = "off" if S["provider"] == "shortener" else "shortener"
        await S.save()
        await go(q, "tv")
    elif name == "mtmm":
        if a[0] == "some":
            return await ask(q, "mt_some", "After how many links should an ad be asked? Send a number (example: 3).")
        S["monetag"]["mode"] = a[0]
        await S.save()
        await go(q, "mt_mode")
    elif name == "mts":
        n = (await stats.find_one({"_id": f"{ist_date()}:monetag:all"}) or {}).get("n", 0)
        await q.answer(f"Total ads watched today: {n}", show_alert=True)
    elif name == "vsn":
        n = (await stats.find_one({"_id": f"{ist_date()}:{S['provider']}:{a[0]}"}) or {}).get("n", 0)
        await q.answer(f"Total users verified today (step {a[0]}): {n}", show_alert=True)
    elif name == "tvn":
        S["steps"] = int(a[0])
        await S.save()
        await go(q, "tv")
    elif name == "tvdq":
        S["free_dur"] = int(a[0])
        await S.save()
        await go(q, "tv_dur")
    elif name == "vso":
        c = S["vsteps"][a[0]]
        c["on"] = not c["on"]
        await S.save()
        await go(q, "vs", a[0])
    elif name == "vsq":
        S["vsteps"][a[0]]["time"] = int(a[1])
        await S.save()
        await go(q, "vs_time", a[0])
    elif name == "vss":
        await ask(q, "vs_short", "Send your shortener domain and API key like this:\n<code>domain.com your_api_key</code>", i=a[0])
    elif name == "vst":
        await ask(q, "vs_tut", "Send the link of the tutorial video for this verification.", i=a[0])
    elif name == "vsc":
        await ask(q, "vs_time", "Send the time (example: <code>30m</code>, <code>2h</code>, <code>1d</code>, or <code>midnight</code>).", i=a[0])
    elif name == "fld":
        S["free_limit"] = {"count": 0, "period": 0}
        await S.save()
        await go(q, "fl")
    elif name == "ppd":
        if int(a[0]) < len(S["plans"]):
            S["plans"].pop(int(a[0]))
            await S.save()
        await go(q, "pp_plans")
    elif name == "ppl":
        rows = [u async for u in users.find({"premium_until": {"$gt": time.time()}}).limit(60)]
        lines = [f"<code>{u['_id']}</code> - {datetime.fromtimestamp(u['premium_until'], IST).strftime('%d %b %Y %I:%M %p')}" for u in rows]
        await q.answer()
        await q.message.reply("📋 <b>Premium users</b>\n\n" + ("\n".join(lines) if lines else "No premium users."))
    elif name == "ppv":  # grant premium: s:ppv:<uid>:<secs|c>
        if a[1] == "c":
            return await ask(q, "pp_custom", "Send the premium time (example: <code>10d</code>, <code>2w</code>).", uid_=int(a[0]))
        await q.answer()
        await _grant(client, q.message, int(a[0]), int(a[1]))
    elif name == "fsm":  # force sub mode chosen
        ch = PENDING_FS.pop(uid, None)
        if not ch:
            return await q.answer("Expired. Add the channel again.", show_alert=True)
        try:
            ch["link"] = await _invite(client, ch, a[0])
        except Exception as e:
            return await q.message.edit_text(f"❌ Could not create an invite link. Make me admin with invite rights.\n<code>{e}</code>")
        ch["mode"] = a[0]
        S["fsub_channels"] = [c for c in S["fsub_channels"] if c["id"] != ch["id"]] + [ch]
        await S.save()
        await go(q, "fs")
    elif name == "fsr":
        if int(a[0]) < len(S["fsub_channels"]):
            S["fsub_channels"].pop(int(a[0]))
            await S.save()
        await go(q, "fs")
    elif name == "ssd":
        S["start_sticker"].update(file_id="", on=False)
        await S.save()
        await go(q, "ss")
    elif name == "sso":
        ss = S["start_sticker"]
        if not ss["on"] and not ss["file_id"]:
            return await q.answer("Set a sticker first.", show_alert=True)
        ss["on"] = not ss["on"]
        await S.save()
        await go(q, "ss")
    elif name == "ssp":
        ss = S["start_sticker"]
        if not ss["file_id"]:
            return await q.answer("Set a sticker first.", show_alert=True)
        await q.answer(f"Preview: shown for {ss['secs']:g}s")

        async def _preview(chat=q.message.chat.id, fid=ss["file_id"], secs=float(ss["secs"])):
            try:
                st_msg = await client.send_sticker(chat, fid)
                await asyncio.sleep(secs)
                await st_msg.delete()
            except Exception:
                pass
        asyncio.create_task(_preview())
    elif name == "mnt":
        await guard.set_maintenance(client, not S["maintenance"]["on"], q.from_user)
        await go(q, "mn")
    elif name == "bns":
        S["antispam"]["on"] = not S["antispam"]["on"]
        await S.save()
        await go(q, "bn")
    elif name == "bnl":
        rows = await guard.banned_list()
        lines = [f"<code>{u['_id']}</code>" + (f" - {esc(u['ban_reason'])}" if u.get("ban_reason") else "") for u in rows]
        await q.answer()
        await q.message.reply("🚫 <b>Banned users</b>\n\n" + ("\n".join(lines) if lines else "No banned users."))
    elif name == "amr":
        rm = int(a[0])
        if rm in S["admins"]:
            S["admins"].remove(rm)
            S["admin_info"].pop(str(rm), None)
            await S.save()
            await menu.reset_menu(client, rm)
            await log(client, f"#ADMIN_REMOVED\n👮 Admin <code>{rm}</code> removed by {mention(uid, q.from_user.first_name)}")
        await go(q, "admins")
    elif name == "lgh":
        if not (S["log_channel"] or config.LOG_CHANNEL):
            return await q.answer("Set the Log Channel first.", show_alert=True)
        await log(client, HASHTAGS)
        await q.answer("Hashtag list sent to the log channel ✅", show_alert=True)
    elif name == "lgt":
        if not (S["log_channel"] or config.LOG_CHANNEL):
            return await q.answer("Set the Log Channel first.", show_alert=True)
        await log(client, f"#LOG_TEST\n🔔 Test message from {mention(uid, q.from_user.first_name)}")
        await q.answer("Test message sent ✅", show_alert=True)
    elif name == "plc":
        S["perm_base"] = ""
        await S.save()
        await go(q, "pl")
    elif name == "capd":
        S["caption"] = ""
        await S.save()
        await go(q, "cap")
    elif name == "ths":
        await ask(q, "th_set", "Send a photo to use for this screen.", key=a[0])
    elif name == "thd":
        if a[0] == "default":
            S["thumb"] = ""
        else:
            S["thumbs"].pop(a[0], None)
        await S.save()
        await go(q, "th_key", a[0])
    elif name == "btd":
        S["buttons"] = []
        await S.save()
        await go(q, "bt")
    elif name == "rs":
        await q.answer("Restarting...")
        msg = await q.message.reply("🔄 Restarting the bot...")
        S["restart"] = {"chat": msg.chat.id, "id": msg.id, "by": uid, "name": q.from_user.first_name}
        await S.save()
        os.execv(sys.executable, [sys.executable] + sys.argv)
    try:
        await q.answer()  # no-op if a branch above already answered
    except Exception:
        pass


async def _invite(client, ch, mode):
    if mode == "direct" and ch.get("username"):
        return f"https://t.me/{ch['username']}"
    inv = await client.create_chat_invite_link(ch["id"], creates_join_request=(mode == "request"))
    return inv.invite_link


async def _grant(client, msg, uid, secs):
    until = await add_premium(uid, secs)
    when = datetime.fromtimestamp(until, IST).strftime("%d %b %Y, %I:%M %p")
    out = f"✅ Premium added for <code>{uid}</code> till {when} IST."
    try:
        await client.send_message(uid, f"🎉 <b>Premium activated!</b>\nValid till: <b>{when} IST</b>")
    except Exception as e:
        out += f"\n\nError at sending premium notification to user\n<code>{esc(e)}</code>"
    await msg.reply(out)


# ================================================================ input actions
async def done(client, m, st, scr, *a, note="✅ Saved."):
    clear_state(m.from_user.id)
    try:
        text, markup = SCREENS[scr](*a)
        await client.edit_message_text(st["panel"][0], st["panel"][1], text, reply_markup=markup)
    except Exception:
        pass
    await m.reply(note)


def _text(m):
    return (m.text or "").strip()


@action("ag_block")
async def a_ag_block(client, m, st):
    t = _text(m)
    if not t or len(t) > 40 or " " in t:
        return await m.reply("❌ Send only the Block ID, like <code>12345</code> or <code>int-12345</code>.")
    S["adsgram"]["block"] = t
    await S.save()
    await done(client, m, st, "ag_acc")


@action("ag_tut")
async def a_ag_tut(client, m, st):
    S["adsgram"]["tutorial"] = _text(m)
    await S.save()
    await done(client, m, st, "ag")


@action("ag_some")
async def a_ag_some(client, m, st):
    if not _text(m).isdigit() or int(_text(m)) < 1:
        return await m.reply("❌ Send a number like 3.")
    S["adsgram"].update(mode="some", some_n=int(_text(m)))
    await S.save()
    await done(client, m, st, "ag_mode")


@action("mt_zone")
async def a_mt_zone(client, m, st):
    if not _text(m).isdigit():
        return await m.reply("❌ Zone ID must be a number.")
    S["monetag"]["zone"] = _text(m)
    await S.save()
    await done(client, m, st, "mt_acc")


@action("mt_tut")
async def a_mt_tut(client, m, st):
    S["monetag"]["tutorial"] = _text(m)
    await S.save()
    await done(client, m, st, "mt")


@action("mt_some")
async def a_mt_some(client, m, st):
    if not _text(m).isdigit() or int(_text(m)) < 1:
        return await m.reply("❌ Send a number like 3.")
    S["monetag"].update(mode="some", some_n=int(_text(m)))
    await S.save()
    await done(client, m, st, "mt_mode")


@action("pp_msg")
async def a_pp_msg(client, m, st):
    S["premium_msg"] = m.text.html if m.text else ""
    await S.save()
    await done(client, m, st, "pp")


@action("pp_add")
async def a_pp_add(client, m, st):
    if not _text(m).lstrip("-").isdigit():
        return await m.reply("❌ Send a numeric user ID.")
    clear_state(m.from_user.id)
    uid = int(_text(m))
    rows = [[("3 Days", f"s:ppv:{uid}:259200"), ("1 Week", f"s:ppv:{uid}:604800")],
            [("1 Month", f"s:ppv:{uid}:2592000"), ("Custom Time", f"s:ppv:{uid}:c")]]
    await m.reply("Choose your plan validity for this user\n\n/cancel - cancel this process.", reply_markup=kb(rows))


@action("pp_custom")
async def a_pp_custom(client, m, st):
    secs = parse_duration(_text(m))
    if not secs or secs < 0:
        return await m.reply("❌ Invalid time. Try 10d or 2w.")
    clear_state(m.from_user.id)
    await _grant(client, m, st["uid_"], secs)


@action("pp_rm")
async def a_pp_rm(client, m, st):
    if not _text(m).lstrip("-").isdigit():
        return await m.reply("❌ Send a numeric user ID.")
    clear_state(m.from_user.id)
    await users.update_one({"_id": int(_text(m))}, {"$set": {"premium_until": 0}})
    await m.reply(f"✅ Premium removed for <code>{_text(m)}</code>.")


@action("pp_plan")
async def a_pp_plan(client, m, st):
    new = []
    for line in _text(m).splitlines():
        p = line.replace("₹", " ").split()
        if len(p) != 2 or not p[0].isdigit() or not p[1].isdigit():
            return await m.reply(f"❌ Wrong format: <code>{esc(line)}</code>\nUse <code>days price</code>")
        new.append({"days": int(p[0]), "price": int(p[1])})
    S["plans"] = S["plans"] + new
    await S.save()
    await done(client, m, st, "pp_plans")


@action("pp_upi")
async def a_pp_upi(client, m, st):
    if "@" not in _text(m):
        return await m.reply("❌ A UPI ID looks like name@bank.")
    S["upi_id"] = _text(m)
    await S.save()
    await done(client, m, st, "pp_upi")


@action("pp_payee")
async def a_pp_payee(client, m, st):
    S["upi_name"] = _text(m)
    await S.save()
    await done(client, m, st, "pp_upi")


@action("fl_set")
async def a_fl_set(client, m, st):
    p = _text(m).split(None, 1)
    per = parse_duration(p[1]) if len(p) == 2 else None
    if len(p) != 2 or not p[0].isdigit() or not per:
        return await m.reply("❌ Use <code>files period</code>, e.g. <code>5 1month</code>.")
    S["free_limit"] = {"count": int(p[0]), "period": per}
    await S.save()
    await done(client, m, st, "fl")


@action("rf_days")
async def a_rf_days(client, m, st):
    if not _text(m).isdigit() or int(_text(m)) < 1:
        return await m.reply("❌ Send a number like 1.")
    S["refer_days"] = int(_text(m))
    await S.save()
    await done(client, m, st, "rf")


@action("tv_dur")
async def a_tv_dur(client, m, st):
    d = parse_duration(_text(m))
    if d is None:
        return await m.reply("❌ Invalid time. Try 12h, 2d or midnight.")
    S["free_dur"] = d
    await S.save()
    await done(client, m, st, "tv_dur")


@action("vs_short")
async def a_vs_short(client, m, st):
    p = _text(m).split()
    if len(p) != 2:
        return await m.reply("❌ Send like: <code>domain.com your_api_key</code>")
    S["vsteps"][st["i"]].update(api_url=p[0], api_key=p[1])
    await S.save()
    await done(client, m, st, "vs", st["i"])


@action("vs_tut")
async def a_vs_tut(client, m, st):
    S["vsteps"][st["i"]]["tutorial"] = _text(m)
    await S.save()
    await done(client, m, st, "vs", st["i"])


@action("vs_time")
async def a_vs_time(client, m, st):
    if "i" not in st:
        return
    d = parse_duration(_text(m))
    if d is None:
        return await m.reply("❌ Invalid time. Try 30m, 2h, 1d or midnight.")
    S["vsteps"][st["i"]]["time"] = d
    await S.save()
    await done(client, m, st, "vs_time", st["i"])


async def _pick_channel(client, m):
    chat, _ = fwd_info(m)
    if chat:
        return chat
    t = _text(m)
    if t.lstrip("-").isdigit():
        try:
            return await client.get_chat(int(t))
        except Exception:
            return None
    return None


async def _is_admin(client, chat_id):
    try:
        me = await client.get_chat_member(chat_id, "me")
        return me.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        return False


@action("fs_add")
async def a_fs_add(client, m, st):
    chat = await _pick_channel(client, m)
    if not chat:
        return await m.reply("❌ Forward a message from the channel (with forward tag).")
    if not await _is_admin(client, chat.id):
        return await m.reply("❌ Make me admin in that channel with full rights, then forward again.")
    clear_state(m.from_user.id)
    PENDING_FS[m.from_user.id] = {"id": chat.id, "title": chat.title or str(chat.id), "username": chat.username}
    await m.reply("Choose the join mode for this channel:", reply_markup=kb(
        [[("Direct Join", "s:fsm:direct"), ("Join Request", "s:fsm:request")]]))


@action("fs_msg")
async def a_fs_msg(client, m, st):
    S["fsub_msg"] = m.text.html if m.text else S["fsub_msg"]
    await S.save()
    await done(client, m, st, "fs")


@action("cap_set")
async def a_cap_set(client, m, st):
    S["caption"] = m.text.html if m.text else ""
    await S.save()
    await done(client, m, st, "cap")


@action("th_set")
async def a_th_set(client, m, st):
    if not m.photo:
        return await m.reply("❌ Send a photo.")
    if st["key"] == "default":
        S["thumb"] = m.photo.file_id
    else:
        S["thumbs"][st["key"]] = m.photo.file_id
    await S.save()
    await done(client, m, st, "th_key", st["key"])


@action("bt_add")
async def a_bt_add(client, m, st):
    rows = []
    for line in _text(m).splitlines():
        row = []
        for part in line.split("&&")[:2]:
            if " - " not in part:
                return await m.reply(f"❌ Wrong format: <code>{esc(part)}</code>\nUse <code>Text - https://link</code>")
            t, u = part.rsplit(" - ", 1)
            if not u.strip().startswith(("http://", "https://", "tg://")):
                return await m.reply(f"❌ Invalid link: <code>{esc(u)}</code>")
            row.append({"text": t.strip(), "url": u.strip()})
        rows.append(row)
    S["buttons"] = S["buttons"] + rows
    await S.save()
    await done(client, m, st, "bt")


@action("ad_time")
async def a_ad_time(client, m, st):
    d = parse_duration(_text(m))
    if not d or d < 0:
        return await m.reply("❌ Invalid time. Try 30m or 1h.")
    S["autodel_time"] = d
    await S.save()
    await done(client, m, st, "ad")


@action("ad_msg")
async def a_ad_msg(client, m, st):
    S["autodel_msg"] = m.text.html if m.text else S["autodel_msg"]
    await S.save()
    await done(client, m, st, "ad")


@action("pl_url")
async def a_pl_url(client, m, st):
    if not _text(m).startswith("http"):
        return await m.reply("❌ Send a full URL starting with https://")
    S["perm_base"] = _text(m)
    await S.save()
    await done(client, m, st, "pl")


@action("pl_param")
async def a_pl_param(client, m, st):
    S["perm_param"] = _text(m).strip("?=& ") or "url"
    await S.save()
    await done(client, m, st, "pl")


async def _set_channel(client, m, st, key, scr):
    chat = await _pick_channel(client, m)
    if not chat:
        return await m.reply("❌ Forward a message from the channel, or send its ID (starts with -100).")
    if not await _is_admin(client, chat.id):
        return await m.reply("❌ Make me admin in that channel first, then try again.")
    S[key] = chat.id
    await S.save()
    await done(client, m, st, scr)


def _user_id(m):
    t = (m.text or "").strip()
    if t.lstrip("-").isdigit():
        return int(t)
    u = getattr(m, "forward_from", None) or getattr(getattr(m, "forward_origin", None), "sender_user", None)
    return u.id if u else None


@action("admin_add")
async def a_admin_add(client, m, st):
    new = _user_id(m)
    if not new:
        return await m.reply("❌ Send a numeric user ID, or forward a message from that user (hidden accounts can't be read).")
    if is_admin(new):
        return await m.reply("This user is already an admin.")
    name = ""
    try:
        name = (await client.get_users(new)).first_name or ""
    except Exception:
        pass
    S["admins"].append(new)
    S["admin_info"][str(new)] = {"name": name, "by": m.from_user.id, "t": time.time()}
    await S.save()
    note = f"✅ <code>{new}</code> is now an admin."
    try:
        await client.send_message(new, "👮 <b>You are now an admin of this bot.</b>\n\nSend /settings to manage it.")
        await menu.set_admin_menu(client, new)
    except Exception:
        note += "\n\n⚠️ I could not message them. Ask them to start the bot once, then send /start."
    await log(client, f"#ADMIN_ADDED\n👮 {esc(name) or 'User'} <code>{new}</code> added by {mention(m.from_user.id, m.from_user.first_name)}")
    await done(client, m, st, "admins", note=note)


@action("ss_set")
async def a_ss_set(client, m, st):
    if not m.sticker:
        return await m.reply("❌ Send a sticker (not a photo or text).")
    S["start_sticker"]["file_id"] = m.sticker.file_id
    await S.save()
    await done(client, m, st, "ss")


@action("ss_time")
async def a_ss_time(client, m, st):
    try:
        secs = float(_text(m).replace("s", "").strip())
    except ValueError:
        return await m.reply("❌ Send a number of seconds, like 2 or 5.")
    if not 0.5 <= secs <= 60:
        return await m.reply("❌ Choose between 0.5 and 60 seconds.")
    S["start_sticker"]["secs"] = int(secs) if secs == int(secs) else secs
    await S.save()
    await done(client, m, st, "ss")


@action("mn_msg")
async def a_mn_msg(client, m, st):
    S["maintenance"]["msg"] = m.text.html if m.text else S["maintenance"]["msg"]
    await S.save()
    await done(client, m, st, "mn")


@action("bn_ban")
async def a_bn_ban(client, m, st):
    p = _text(m).split(None, 1)
    if not p or not p[0].lstrip("-").isdigit():
        return await m.reply("❌ Send a numeric user ID, then an optional reason.")
    r = await guard.do_ban(client, int(p[0]), p[1] if len(p) > 1 else "", m.from_user.id, m.from_user.first_name)
    await done(client, m, st, "bn", note="❌ Admins cannot be banned." if r == "admin" else f"🚫 <code>{p[0]}</code> is banned.")


@action("bn_unban")
async def a_bn_unban(client, m, st):
    if not _text(m).lstrip("-").isdigit():
        return await m.reply("❌ Send a numeric user ID.")
    ok_ = await guard.do_unban(client, int(_text(m)), m.from_user.id, m.from_user.first_name)
    await done(client, m, st, "bn", note="✅ Unbanned." if ok_ else "This user was not banned.")


@action("bn_cfg")
async def a_bn_cfg(client, m, st):
    p = _text(m).split()
    if len(p) != 3 or not all(x.isdigit() and int(x) > 0 for x in p):
        return await m.reply("❌ Send three numbers: <code>limit window mute</code>, e.g. <code>8 10 30</code>.")
    S["antispam"].update(limit=int(p[0]), window=int(p[1]), mute=int(p[2]))
    await S.save()
    await done(client, m, st, "bn")


@action("chan_db")
async def a_chan_db(client, m, st):
    await _set_channel(client, m, st, "db_channel", "db")


@action("chan_log")
async def a_chan_log(client, m, st):
    await _set_channel(client, m, st, "log_channel", "lg")


@action("tv_log")
async def a_tv_log(client, m, st):
    await _set_channel(client, m, st, "verify_log", "tv")


@Client.on_message(filters.command("settings") & filters.private & ADMIN)
async def settings_cmd(client, m):
    text, markup = sc_main()
    await m.reply(text, reply_markup=markup)


@Client.on_message(filters.command("dbinfo") & filters.private & ADMIN)
async def dbinfo(client, m):
    """Shows where the data lives, so you can check it survives restarts."""
    saved = await database.cfg.find_one({"_id": "main"}) is not None
    werr = await database.write_test()
    await m.reply(
        f"🗄 <b>Database</b>\n\nName: <code>{database.db.name}</code>\nSettings saved: {'yes ✅' if saved else 'no ❌'}\n"
        f"Write test: {'OK ✅' if not werr else '❌ ' + esc(werr)}\n"
        f"Links: <b>{await database.links.count_documents({})}</b>\nUsers: <b>{await database.users.count_documents({})}</b>")
