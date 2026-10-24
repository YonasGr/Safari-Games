"""Application configuration for the AWS/RDS deployment."""
from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment variables / .env"""

    # --- Telegram Bot -------------------------------------------------
    telegram_bot_token: str
    # Bot's @username (no @), e.g. "safricbingo_bot" - used to build the
    # t.me deep link for the web account-linking flow. Falls back to
    # asking Telegram's API for it at startup if left blank (see
    # telegram_bot.py's on_startup), but setting it explicitly avoids
    # that extra call.
    telegram_bot_username: str = ""
    # Public HTTPS URL where this app is reachable through Caddy on EC2.
    # Used to build the Telegram Mini App link and (optionally) the webhook.
    public_base_url: Optional[str] = None
    # If set, the bot runs with a webhook instead of long-polling.
    telegram_webhook_secret: Optional[str] = None
    telegram_game_short_name: Optional[str] = "bingo"
    # How long a Telegram Mini App's signed `initData` stays accepted after
    # it was issued. Telegram generates this string once when the Mini App
    # launches and does NOT refresh it while the app stays open in the
    # background - a bingo lobby wait + a full round easily runs well past
    # any short window, so this must comfortably outlast a normal play
    # session or every identity-checked call (profile, wallet, claim, the
    # WebSocket handshake) starts failing partway through a game with no
    # user-visible cause other than "reopen the app". Default: 6 hours.
    telegram_init_data_max_age_seconds: int = 6 * 60 * 60

    # --- Database (AWS RDS PostgreSQL) -----------------------------------
    # DATABASE_URL points directly at the production RDS PostgreSQL endpoint.
    # Direct RDS connections use port 5432 with SSL.
    # leave db_use_prepared_statements=False (the default) - see the note
    # on that setting below.
    # Example: postgresql://user:PASSWORD@your-db-host:5432/dbname
    database_url: str
    # Connection pool sizing - tune these up as concurrent players grow.
    # 10 max connections is fine for local dev/testing but saturates fast
    # once many players are polling /api/session + taking actions at once,
    # which shows up as slow/failed requests across the whole app. Check
    # your Postgres provider's own max_connections limit (varies by plan/
    # tier) before raising this much further, especially if anything else
    # (the bot process, an admin session, migrations) also connects.
    db_pool_min_size: int = 2
    db_pool_max_size: int = 30
    # Seconds a query may run before asyncpg gives up and raises - without
    # this, one hung query can tie up a pool connection indefinitely.
    db_command_timeout_seconds: float = 15.0
    # Direct RDS connections support asyncpg's prepared statement cache.
    db_use_prepared_statements: bool = True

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
    referral_bonus_amount: int = 20  # ETB credited per successful referral
    max_referrals_per_user: int = 3  # bonus-earning cap per referrer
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
    # One Base32 TOTP seed per administrator: "telegram_id:BASE32SEED,...".
    # This is mandatory for admin login; there is deliberately no desktop
    # shared-secret fallback. Keep it in a secrets manager, never in git.
    admin_totp_secrets: str = ""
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
