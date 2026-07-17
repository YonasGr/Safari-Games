"""
Application configuration.

All configuration is provided via environment variables (or a local .env
file when developing). See `.env.example` for the full list of variables
and README.md for a guided setup (Telegram bot token + Firebase project).
"""
from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment variables / .env"""

    # --- Telegram Bot -------------------------------------------------
    telegram_bot_token: str
    # Public HTTPS URL where this app is reachable (Render/Railway/Fly/etc).
    # Used to build the Telegram Mini App link and (optionally) the webhook.
    public_base_url: Optional[str] = None
    # If set, the bot runs with a webhook instead of long-polling.
    telegram_webhook_secret: Optional[str] = None
    telegram_game_short_name: Optional[str] = "bingo"

    # --- Firebase / Firestore ------------------------------------------
    # Firebase project id (visible in the Firebase console, Project settings).
    firebase_project_id: str
    # Path to a service-account JSON key file. Used for local development.
    firebase_credentials_file: Optional[str] = None
    # Base64-encoded contents of a service-account JSON key. Preferred for
    # hosting platforms (Render, Railway, Fly.io, Cloud Run, etc.) where
    # storing a file is inconvenient - just paste the encoded value as an
    # environment variable secret.
    firebase_credentials_base64: Optional[str] = None

    # --- Application -----------------------------------------------------
    secret_key: str
    app_env: str = "development"
    debug: bool = False

    # --- Game configuration ------------------------------------------------
    max_players_per_room: int = 100
    default_draw_interval: int = 2
    auto_mark_enabled: bool = False  # players mark their own cards; the bot never auto-marks
    game_stake_amount: int = 10  # ETB cost to join one round
    free_credit_amount: int = 50  # ETB granted once to first-time players (bonus balance, not withdrawable)
    referral_bonus_amount: int = 20  # ETB credited to a referrer's bonus balance per successful referral (fallback if Firestore settings unreachable)
    max_referrals_per_user: int = 3  # bonus-earning cap per referrer (fallback if Firestore settings unreachable)
    # How long the winner-celebration screen stays "the" active session after
    # a round ends. The payout is credited to the winner's wallet the
    # instant their claim is verified (NOT delayed until this window
    # elapses) - this timer only controls how long the round stays visible
    # to everyone (so a poll/reload during the celebration never orphans it
    # into a brand new empty lobby) before the next round is allowed to start.
    winner_celebration_seconds: int = 10
    # A single player is enough - one caller machine can run a round for
    # any number of players, exactly like a physical bingo hall.
    min_players_to_start: int = 1
    lobby_countdown_seconds: int = 30  # time players get to pick cartelas before auto-start

    # --- Deposits / withdrawals --------------------------------------------
    min_deposit_amount: int = 50
    max_deposit_amount: int = 70000
    min_withdrawal_amount: int = 200
    max_withdrawal_amount: int = 10000

    # --- Admin / payments -----------------------------------------------
    # Telegram numeric user ID of the ONE super admin, bootstrapped from the
    # environment on first startup. The super admin can promote/demote other
    # admins from the admin panel; nothing else needs an env var again.
    super_admin_telegram_id: Optional[str] = None
    # Optional secret required (alongside a claimed Telegram ID) to use the
    # admin panel OUTSIDE of Telegram's own WebView, where there's no
    # initData signature to verify. If unset, admin panel access is
    # restricted to opening it from within Telegram (recommended) - the
    # panel simply has no way to authenticate a plain browser tab without
    # this token. Set a long random value and share it only with admins
    # who genuinely need desktop-browser access.
    admin_panel_access_token: Optional[str] = None
    # Legacy fallback list (comma-separated Telegram numeric IDs). Still
    # honored for backwards compatibility, but new admins should be managed
    # via AdminService/the admin panel instead of editing env vars.
    admin_telegram_ids: str = ""
    # Chat ID (group/channel the admins are in) where top-up screenshots and
    # end-of-round reports are forwarded. If unset, falls back to DMing each
    # id in admin_telegram_ids individually.
    admin_chat_id: Optional[str] = None
    # Legacy comma-separated payment method names. Payment methods are now
    # managed dynamically (see PaymentMethodRepository / AdminService) so
    # admins can edit account numbers without a redeploy; this only seeds
    # the very first run.
    payment_methods: str = "Telebirr,CBE Birr"

    @property
    def admin_ids(self) -> list[int]:
        return [int(x) for x in self.admin_telegram_ids.split(",") if x.strip().isdigit()]

    @property
    def payment_method_list(self) -> list[str]:
        return [m.strip() for m in self.payment_methods.split(",") if m.strip()]

    # --- Server --------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8000

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")


@lru_cache
def get_settings() -> "Settings":
    """Cached settings accessor - use this instead of instantiating Settings()
    directly so tests / scripts can import config without requiring every
    environment variable to already be set."""
    return Settings()


# Convenience module-level instance used throughout the codebase.
settings = get_settings()
