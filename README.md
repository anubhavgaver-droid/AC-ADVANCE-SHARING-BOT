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
