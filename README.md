# File Store Bot (Kurigram + MongoDB)

Start command: `python3 bot.py`   |   Build command: `pip install -r requirements.txt`

## Render setup (Web Service, Python 3.11)
Environment variables: `API_ID, API_HASH, BOT_TOKEN, MONGO_URI, ADMINS` (your user ID),
`BASE_URL` (your Render URL, e.g. https://yourapp.onrender.com), optional `DB_CHANNEL, LOG_CHANNEL`, `PYTHON_VERSION=3.11.9`.

## First steps
1. Send /settings to the bot (admin) -> set Database Channel and Log Channel (bot must be admin there).
2. Monetag: add your bot as a Telegram Mini App in Monetag, create a Rewarded Interstitial zone, paste the Zone ID in Settings -> Monetag Ads -> Monetag Account.
3. Token Verification: choose steps (1/1, 1/2, 1/3), set times, and either Shortener or Monetag (only one runs at a time).
3b. AdsGram (optional): Settings -> AdsGram Ads -> AdsGram Account shows the values to fill in partner.adsgram.ai (Telegram direct link, Web app URL, Bot ID), then paste the Block ID. Only one of Shortener / Monetag / AdsGram runs at a time.
4. Premium Plan -> Plans & Prices and UPI Setup.

## Files
- web/verify.html - shortener verification page (Render URL + random token), redirects after 5 seconds
- bot.py - starts bot + web server + auto-delete loop
- server.py + web/index.html - Monetag mini app page and API
- plugins/start.py, generator.py, delivery.py, verify.py, premium.py, fsub.py, settings.py, router.py

## Keeping the server awake (Render)
- `/health` answers "ok" in milliseconds, even while the bot is still starting. `/health?deep=1` also shows database and Telegram status (503 if something is down).
- Inside the bot: a keep-alive pings the public `/health` every ~4 minutes (turn off with `KEEPALIVE=0`), a watchdog restarts the process if Telegram stays disconnected for 5 minutes, and background loops restart themselves if they crash.
- Outside: in cron-job.org create a job for `https://YOUR-SERVICE.onrender.com/health` every 5 minutes (expect HTTP 200). A second pinger (for example UptimeRobot, HEAD request) a few minutes apart is a good backup.
- Limits of the free plan (Render docs): a free web service spins down after 15 minutes without inbound traffic, Render may restart it at any time, and the 750 free instance hours per month are shared by ALL free web services of the workspace. One always-on service uses about 720-744 hours, so two always-on services run out of hours and Render suspends them until next month. For a bot that must never sleep, use a paid instance (Starter).
- Each restart is announced in the log channel (#BOT_STARTED / #BOT_RESTARTED), so you can see how often it happens.
