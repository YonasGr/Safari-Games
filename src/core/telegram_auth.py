"""
Telegram WebApp `initData` verification.

Telegram signs the data it hands to a Mini App with an HMAC-SHA256 derived
from the bot token (see
https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app).
Verifying this signature server-side is the ONLY way to trust a claimed
Telegram identity - a client-supplied `telegram_id` or `player_id` on its
own is trivially spoofable (anyone can send any ID in a header/body).

Every endpoint that reads or moves a specific player's money, or that
grants admin access, must resolve identity through `extract_telegram_id`
here rather than trusting a raw id from the request.

This module also issues and verifies "web session tokens": a plain
browser outside Telegram has no WebView handing it fresh initData on
every request, so once a player completes the one-time account-linking
flow (see /api/link/* in api/main.py), we hand their browser a
self-issued, long-lived signed token instead. It's carried in the exact
same `X-Telegram-Init-Data` header real initData would use - distinguished
by its own prefix - so every endpoint that already calls
`extract_telegram_id` supports both forms with no changes needed.
"""
import base64
import hashlib
import hmac
import json
import logging
import time
from typing import Optional
from urllib.parse import parse_qsl

from src.core.config import settings

logger = logging.getLogger(__name__)

# initData older than this is rejected, even if the signature is valid -
# limits how long a captured/replayed initData string stays useful.
MAX_INIT_DATA_AGE_SECONDS = 24 * 60 * 60

# Web session tokens (see module docstring) are long-lived - the whole
# point is a browser can stay "logged in" the way any normal website
# would, without needing to re-link every day.
WEB_SESSION_TOKEN_PREFIX = "wst."
WEB_SESSION_TOKEN_TTL_SECONDS = 180 * 24 * 60 * 60  # 180 days


def create_web_session_token(telegram_id: str) -> str:
    """Issues a long-lived, self-contained signed token proving 'the
    bearer of this token completed a real, verified account-linking flow
    for this telegram_id'. Signed with the app's own secret key (NOT the
    bot token - deliberately a separate trust domain), and prefixed so
    `extract_telegram_id` can tell it apart from real Telegram initData
    unambiguously. Issued exactly once per successful link, by
    /api/link/status in api/main.py."""
    expires_at = int(time.time()) + WEB_SESSION_TOKEN_TTL_SECONDS
    payload = f"{telegram_id}:{expires_at}"
    signature = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    encoded = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"{WEB_SESSION_TOKEN_PREFIX}{encoded}.{signature}"


def _verify_web_session_token(token: str) -> Optional[str]:
    body = token[len(WEB_SESSION_TOKEN_PREFIX):]
    try:
        encoded, signature = body.rsplit(".", 1)
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = base64.urlsafe_b64decode(padded.encode()).decode()
        telegram_id, expires_at_str = payload.rsplit(":", 1)
        expires_at = int(expires_at_str)
    except (ValueError, UnicodeDecodeError, base64.binascii.Error):
        return None

    expected = hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return None
    if expires_at < time.time():
        return None
    return telegram_id


def verify_init_data(init_data: str, max_age_seconds: int = MAX_INIT_DATA_AGE_SECONDS) -> Optional[dict]:
    """Validates a Telegram WebApp `initData` string against the bot
    token. Returns the parsed fields (with `user` decoded from JSON) if
    the signature is valid and fresh, otherwise None.
    """
    if not init_data or not settings.telegram_bot_token:
        return None

    try:
        pairs = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        return None

    received_hash = pairs.pop("hash", None)
    if not received_hash:
        return None

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", settings.telegram_bot_token.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        return None

    auth_date = pairs.get("auth_date")
    if auth_date:
        try:
            if time.time() - int(auth_date) > max_age_seconds:
                return None
        except ValueError:
            return None

    result = dict(pairs)
    if "user" in result:
        try:
            result["user"] = json.loads(result["user"])
        except (ValueError, TypeError):
            pass
    return result


def extract_telegram_id(init_data: Optional[str]) -> Optional[str]:
    """Convenience wrapper: verifies `init_data` - which may be either a
    real Telegram-signed initData string, or a self-issued web session
    token from the account-linking flow (see module docstring) - and
    returns the caller's Telegram numeric user id as a string, or None if
    missing/invalid/expired."""
    if not init_data:
        return None
    if init_data.startswith(WEB_SESSION_TOKEN_PREFIX):
        return _verify_web_session_token(init_data)
    data = verify_init_data(init_data)
    if not data:
        return None
    user = data.get("user")
    if isinstance(user, dict) and "id" in user:
        return str(user["id"])
    return None
