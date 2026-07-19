"""
Tests for src.core.telegram_auth - the HMAC-SHA256 verification of
Telegram WebApp `initData`. This is the ONLY trustworthy way the backend
establishes a caller's real Telegram identity, so its correctness is
security-critical: a bug here either locks out legitimate users or (far
worse) lets a forged identity through.
"""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from src.core import telegram_auth
from src.core.config import settings


def _sign(pairs: dict, bot_token: str) -> str:
    """Builds a valid, correctly-signed initData string exactly the way
    Telegram's client does, so tests exercise the real verification path."""
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    full = {**pairs, "hash": computed_hash}
    return urlencode(full)


@pytest.fixture(autouse=True)
def bot_token(monkeypatch):
    token = "123456:TESTTOKENfake"
    monkeypatch.setattr(settings, "telegram_bot_token", token)
    return token


def _valid_pairs(user_id=987654321):
    return {
        "auth_date": str(int(time.time())),
        "query_id": "AAABBBCCC",
        "user": json.dumps({"id": user_id, "first_name": "Test", "username": "testuser"}),
    }


def test_valid_init_data_verifies(bot_token):
    init_data = _sign(_valid_pairs(), bot_token)
    result = telegram_auth.verify_init_data(init_data)
    assert result is not None
    assert result["user"]["id"] == 987654321


def test_extract_telegram_id_happy_path(bot_token):
    init_data = _sign(_valid_pairs(user_id=555), bot_token)
    assert telegram_auth.extract_telegram_id(init_data) == "555"


def test_tampered_user_id_fails_verification(bot_token):
    """The whole point of the signature: changing so much as one field
    after signing must invalidate it."""
    pairs = _valid_pairs(user_id=111)
    init_data = _sign(pairs, bot_token)
    # Attacker swaps their own id in after the fact, without the secret
    # key needed to produce a matching hash.
    forged = init_data.replace("111", "999")
    assert telegram_auth.verify_init_data(forged) is None


def test_wrong_bot_token_fails_verification(bot_token):
    """Signed with a DIFFERENT bot's token - must never verify against
    ours, or any bot could forge identities for this one."""
    init_data = _sign(_valid_pairs(), "different-bot-token")
    assert telegram_auth.verify_init_data(init_data) is None


def test_missing_hash_fails(bot_token):
    pairs = _valid_pairs()
    init_data = urlencode(pairs)  # no hash included at all
    assert telegram_auth.verify_init_data(init_data) is None


def test_expired_auth_date_fails(bot_token):
    pairs = _valid_pairs()
    pairs["auth_date"] = str(int(time.time()) - 999999)  # ~11 days old
    init_data = _sign(pairs, bot_token)
    assert telegram_auth.verify_init_data(init_data, max_age_seconds=86400) is None


def test_empty_init_data_returns_none(bot_token):
    assert telegram_auth.verify_init_data("") is None
    assert telegram_auth.extract_telegram_id(None) is None
    assert telegram_auth.extract_telegram_id("") is None


def test_no_bot_token_configured_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "telegram_bot_token", "")
    init_data = _sign(_valid_pairs(), "some-token")
    assert telegram_auth.verify_init_data(init_data) is None


# ---------------------------------------------------------------------
# Web session tokens (account-linking flow) - a separate trust domain
# from initData, signed with the app's own secret_key, distinguished by
# the "wst." prefix so extract_telegram_id can tell the two apart.
# ---------------------------------------------------------------------

@pytest.fixture(autouse=True)
def app_secret(monkeypatch):
    monkeypatch.setattr(settings, "secret_key", "test-app-secret-key")


def test_web_session_token_round_trips():
    token = telegram_auth.create_web_session_token("555444333")
    assert token.startswith(telegram_auth.WEB_SESSION_TOKEN_PREFIX)
    assert telegram_auth.extract_telegram_id(token) == "555444333"


def test_web_session_token_tampering_fails():
    token = telegram_auth.create_web_session_token("111")
    last = token[-1]
    tampered = token[:-1] + ("a" if last != "a" else "b")
    assert telegram_auth.extract_telegram_id(tampered) is None


def test_web_session_token_wrong_secret_fails(monkeypatch):
    token = telegram_auth.create_web_session_token("222")
    monkeypatch.setattr(settings, "secret_key", "a-completely-different-secret")
    assert telegram_auth.extract_telegram_id(token) is None


def test_web_session_token_expired_fails(monkeypatch):
    monkeypatch.setattr(telegram_auth, "WEB_SESSION_TOKEN_TTL_SECONDS", -10)
    token = telegram_auth.create_web_session_token("333")
    assert telegram_auth.extract_telegram_id(token) is None


def test_garbage_wst_prefixed_string_does_not_crash():
    assert telegram_auth.extract_telegram_id("wst.not-valid-at-all") is None
    assert telegram_auth.extract_telegram_id("wst.") is None
    assert telegram_auth.extract_telegram_id("wst.####.####") is None


def test_web_session_token_never_confused_with_real_init_data(bot_token):
    """A web session token must never accidentally verify as real
    initData, and vice versa - they're deliberately different formats."""
    token = telegram_auth.create_web_session_token("999")
    # Not parseable as Telegram initData (no valid hash field), so the
    # real-initData path must reject it outright.
    assert telegram_auth.verify_init_data(token) is None
