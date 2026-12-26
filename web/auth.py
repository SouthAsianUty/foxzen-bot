import hmac
import hashlib
import time
from typing import Optional
from fastapi import Request, HTTPException, status
from fastapi.responses import RedirectResponse
from config import SECRET_KEY
from database import get_setting, verify_password

COOKIE_NAME = "foxzen_admin_session"
USER_COOKIE_NAME = "foxzen_user_session"

def create_session_token(username: str) -> str:
    """Creates a signed admin session token: username:timestamp:signature"""
    ts = str(int(time.time()))
    data = f"{username}:{ts}"
    signature = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    return f"{data}:{signature}"

def verify_session_token(token: str) -> Optional[str]:
    """Verifies admin session token and returns username if valid"""
    if not token or ":" not in token:
        return None
    parts = token.split(":")
    if len(parts) != 3:
        return None
    username, ts, signature = parts
    data = f"{username}:{ts}"
    expected_sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    
    if not hmac.compare_digest(signature, expected_sig):
        return None
        
    # Check session expiration (e.g. 7 days)
    try:
        token_time = int(ts)
        if time.time() - token_time > 7 * 24 * 3600:
            return None
    except ValueError:
        return None
        
    return username

def create_user_session_token(telegram_id: int) -> str:
    """Creates a signed customer Telegram session token (30-day validity)."""
    ts = str(int(time.time()))
    data = f"tg:{int(telegram_id)}:{ts}"
    sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    return f"{data}:{sig}"

def verify_user_session_token(token: str, max_age: int = 30 * 24 * 3600) -> Optional[int]:
    """Verifies customer Telegram session token or bot magic-link token and returns telegram_id."""
    if not token:
        return None
    parts = token.split(":")
    if len(parts) != 4 or parts[0] != "tg":
        return None
    _, uid_str, ts_str, sig = parts
    data = f"tg:{uid_str}:{ts_str}"
    expected_sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        uid = int(uid_str)
        ts = int(ts_str)
        if time.time() - ts > max_age:
            return None
        return uid
    except ValueError:
        return None

def create_tg_magic_link_token(telegram_id: int) -> str:
    """Short URL-safe HMAC token used when redirecting from @foxzen_bot -> Website for zero-click auto-login."""
    ts = str(int(time.time()))
    data = f"ml.{int(telegram_id)}.{ts}"
    sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{data}.{sig}"

def verify_tg_magic_link_token(token: str, max_age: int = 7 * 24 * 3600) -> Optional[int]:
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != "ml":
        return None
    _, uid_str, ts_str, sig = parts
    data = f"ml.{uid_str}.{ts_str}"
    expected_sig = hmac.new(SECRET_KEY.encode(), data.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        uid = int(uid_str)
        ts = int(ts_str)
        if time.time() - ts > max_age:
            return None
        return uid
    except ValueError:
        return None

def get_logged_in_telegram_id(request: Request) -> Optional[int]:
    """Reads and verifies customer's Telegram session cookie if logged in."""
    token = request.cookies.get(USER_COOKIE_NAME)
    return verify_user_session_token(token) if token else None

async def get_current_admin(request: Request) -> str:
    """Dependency for securing admin routes"""
    token = request.cookies.get(COOKIE_NAME)
    username = verify_session_token(token)
    if not username:
        raise HTTPException(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Location": "/login"}
        )
    return username
