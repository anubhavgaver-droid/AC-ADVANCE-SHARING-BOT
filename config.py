import os

from dotenv import load_dotenv

load_dotenv()


def _ints(v):
    out = []
    for x in v.replace(",", " ").split():
        try:
            out.append(int(x))
        except ValueError:
            pass
    return out


API_ID = int(os.environ.get("API_ID", "0") or 0)
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
MONGO_URI = os.environ.get("MONGO_URI", "")
DB_NAME = os.environ.get("DB_NAME", "filestore")
ADMINS = _ints(os.environ.get("ADMINS", ""))
DB_CHANNEL = int(os.environ.get("DB_CHANNEL", "0") or 0)
LOG_CHANNEL = int(os.environ.get("LOG_CHANNEL", "0") or 0)
BASE_URL = (os.environ.get("BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
VERSION = "1.0.0"
PORT = int(os.environ.get("PORT", "8080") or 8080)

# anti-bypass: minimum seconds before a shortener verification / ad is accepted
MIN_VERIFY_SECS = int(os.environ.get("MIN_VERIFY_SECS", "10") or 10)
MIN_PAGE_SECS = int(os.environ.get("MIN_PAGE_SECS", "5") or 5)  # wait on the verify page before the redirect
MIN_AD_SECS = int(os.environ.get("MIN_AD_SECS", "8") or 8)
