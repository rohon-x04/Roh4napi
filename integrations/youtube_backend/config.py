"""Centralised configuration — all secrets and tunables in one place.

Values are read from environment variables. A local `.env` file is loaded
automatically at startup if present.
"""

import os


def load_dotenv(dotenv_path=".env"):
    if os.path.exists(dotenv_path):
        with open(dotenv_path, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip().strip("'\"")
                    if key:
                        os.environ.setdefault(key, val)


# Load environment variables from .env file
load_dotenv()

# ── Telegram Bot ───────────────────────────────────────────────
API_ID = int(os.environ.get("API_ID", 2040))
API_HASH = os.environ.get("API_HASH", "b18441a1ff607e10a989891a5462e627")

# Main API bot token (for commands, status, admin)
BOT_TOKEN = os.environ.get("BOT_TOKEN")

# 2nd bot token used for fetching/uploading songs to channel
FETCH_BOT_TOKEN = os.environ.get("FETCH_BOT_TOKEN")

# Telegram group/channel handles (without '@')
TG_GROUP = os.environ.get("TG_GROUP", "PBXCHATS")
TG_CHANNEL = os.environ.get("TG_CHANNEL", "PBX_UPDATE")

# Channel ID where songs are uploaded (numeric, e.g. -1001234567890)
SONG_CHANNEL_ID = int(os.environ.get("SONG_CHANNEL_ID", 0))

START_BOT = (
    os.environ.get("START_BOT", "true").strip().lower() in ("true", "1", "yes")
    and os.environ.get("ENABLE_BOT", "true").strip().lower() in ("true", "1", "yes")
)

admin_ids_str = os.environ.get("ADMIN_IDS", "")
ADMIN_IDS = [int(x) for x in admin_ids_str.split() if x.isdigit()]

# ── MongoDB ────────────────────────────────────────────────────
# Replaces Redis — used for caching, rate limiting, user data
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "pbx_yt_api")

# ── API Rate Limits ────────────────────────────────────────────
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", 1000))
ADMIN_LIMIT = int(os.environ.get("ADMIN_LIMIT", 10000))

# ── Cookie-less tuning (all optional) ──────────────────────────
# yt-dlp player clients to try, e.g. "android_vr,web_embedded,tv_simply,mweb".
# Empty = yt-dlp's own defaults (best maintained). Use this if the defaults start
# failing on your host IP.
YTDLP_PLAYER_CLIENTS = os.environ.get("YTDLP_PLAYER_CLIENTS", "")
# Base URL of a bgutil PO-token HTTP provider (e.g. http://127.0.0.1:4416). Lets the
# yt-dlp fallback use web clients without cookies. Needs the `bgutil-ytdlp-pot-provider`
# pip plugin; ignored when empty.
YTDLP_POT_URL = os.environ.get("YTDLP_POT_URL", "")

# ── Deployment Host & Base URL ─────────────────────────────────
API_HOST = os.environ.get("API_HOST", "0.0.0.0")
BASE_URL = os.environ.get("BASE_URL", f"https://{API_HOST}").rstrip("/")

# ── Optional: Official YouTube Data API keys ───────────────────
YOUTUBE_API_KEYS = os.environ.get("YOUTUBE_API_KEYS", "")

# ── Optional: Subprocess & Concurrency Tuning ─────────────────
YTDLP_MAX_PROCS = int(os.environ.get("YTDLP_MAX_PROCS", str((os.cpu_count() or 2) * 2)))
WEB_CONCURRENCY = int(os.environ.get("WEB_CONCURRENCY", 1))
