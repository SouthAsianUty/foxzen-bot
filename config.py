import os
from pathlib import Path
from dotenv import load_dotenv

# Base Directory
BASE_DIR = Path(__file__).resolve().parent

# Load .env file
load_dotenv(BASE_DIR / ".env")

# App configurations
BOT_TOKEN = os.getenv("BOT_TOKEN", "8444936570:AAHPhqLVDQuhTYohxasvJoXHLBguMrEGecY").strip()
ADMIN_BOT_TOKEN = os.getenv("ADMIN_BOT_TOKEN", "9088050558:AAEpzubiyrQWFUMOGiHGc1iJD1JqdV21G5A").strip()
ADMIN_TELEGRAM_ID = os.getenv("ADMIN_TELEGRAM_ID", "6443134339").strip()

BINANCE_PAY_ID = os.getenv("BINANCE_PAY_ID", "717053382").strip() or "717053382"
BINANCE_API_KEY = os.getenv("BINANCE_API_KEY", "").strip()
BINANCE_API_SECRET = os.getenv("BINANCE_API_SECRET", "").strip()

QAMIFY_API_KEY = os.getenv("QAMIFY_API_KEY", "").strip()
QAMIFY_API_URL = os.getenv("QAMIFY_API_URL", "https://api.qamify.co").strip()
QAMIFY_MARKUP_PERCENT = float(os.getenv("QAMIFY_MARKUP_PERCENT", "25.0"))

WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("PORT", os.getenv("WEB_PORT", "8000")))
SITE_URL = os.getenv("SITE_URL", "https://foxzen.up.railway.app").strip().rstrip("/")
SECRET_KEY = os.getenv("SECRET_KEY", "foxzen_default_secret_key_change_me")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

# Backup Vault Chat ID (defaults to primary Admin Telegram ID)
BACKUP_CHAT_ID = os.getenv("BACKUP_CHAT_ID", "").strip()

# Database & Persistent Uploads Path
# Auto-detects Railway Volumes (RAILWAY_VOLUME_MOUNT_PATH or /data), Docker volumes, or custom DATA_DIR
DATA_DIR = (
    os.getenv("DATA_DIR", "").strip()
    or os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
)
if not DATA_DIR:
    for candidate in ("/data", "/var/data"):
        if Path(candidate).is_dir() and os.access(candidate, os.W_OK):
            DATA_DIR = candidate
            break

PERSISTENT_VOLUME_ACTIVE = bool(DATA_DIR)

if DATA_DIR:
    data_dir_path = Path(DATA_DIR)
    data_dir_path.mkdir(parents=True, exist_ok=True)
    DB_PATH = data_dir_path / "bot_database.db"
    UPLOADS_DIR = data_dir_path / "uploads"
else:
    DB_PATH = BASE_DIR / "bot_database.db"
    UPLOADS_DIR = BASE_DIR / "uploads"

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
