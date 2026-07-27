-- ============================================================================
-- Safric Bingo - Supabase (Postgres) schema
-- ============================================================================
-- Run this once against a fresh Supabase project (SQL Editor -> New query
-- -> paste this whole file -> Run). It is idempotent: re-running it is safe
-- and will not duplicate tables/data (CREATE TABLE IF NOT EXISTS throughout).
--
-- This replaces the previous Firestore data model 1:1 - one table per
-- former collection, same field names, so the migration only changes how
-- data is stored, never what is stored. See MIGRATING_TO_SUPABASE.md for
-- the full story and setup steps.
--
-- Design notes:
--   * All ids are TEXT, not the built-in UUID type. The app already
--     generates its own ids (uuid4 strings, or deterministic ones like
--     "tg_123456789" / "web_<uuid>" / "global") - TEXT keeps every id
--     format valid without a translation layer.
--   * JSONB is used for anything that was a nested object/array in
--     Firestore (grids, patterns, winners, etc). Unlike Firestore, Postgres
--     has no "nested array" restriction, so the flattening workaround
--     the app used for card grids is gone entirely on the DB side (kept
--     only in the API layer for backward-compatible response shape).
--   * Every table has an index on whatever the app actually queries by -
--     see the comment above each index for which repository method it
--     serves.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- players
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS players (
    id                  TEXT PRIMARY KEY,               -- "tg_<telegram_id>"
    telegram_id         TEXT NOT NULL UNIQUE,
    display_name        TEXT NOT NULL,
    avatar_url          TEXT,
    phone_number        TEXT,
    payment_name        TEXT,
    registration_state  TEXT NOT NULL DEFAULT 'pending_contact',
    withdrawal_accounts JSONB NOT NULL DEFAULT '{}'::jsonb,
    auto_bingo_enabled  BOOLEAN NOT NULL DEFAULT FALSE,
    referred_by         TEXT,
    referral_count      INTEGER NOT NULL DEFAULT 0,
    is_banned           BOOLEAN NOT NULL DEFAULT FALSE,
    ban_reason          TEXT,
    is_bot              BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- PlayerRepository.list_all(): most-recently-registered first (admin panel)
CREATE INDEX IF NOT EXISTS idx_players_created_at ON players (created_at DESC);

-- ----------------------------------------------------------------------------
-- game_rooms
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS game_rooms (
    id                    TEXT PRIMARY KEY,
    track                 TEXT NOT NULL DEFAULT 'real_10',
    host_id               TEXT,
    variant               TEXT NOT NULL DEFAULT '75',
    number_range_min      INTEGER NOT NULL DEFAULT 1,
    number_range_max      INTEGER NOT NULL DEFAULT 75,
    cards_per_player      INTEGER NOT NULL DEFAULT 4,
    pattern               JSONB NOT NULL DEFAULT '{}'::jsonb,
    state                 TEXT NOT NULL DEFAULT 'waiting',   -- waiting | running | ended | cancelled
    called_numbers        JSONB NOT NULL DEFAULT '[]'::jsonb,
    draw_pool             JSONB NOT NULL DEFAULT '[]'::jsonb,
    winners               JSONB NOT NULL DEFAULT '[]'::jsonb,
    end_reason            TEXT,
    pending_winner        JSONB,                              -- deprecated, kept for old rows
    advanced              BOOLEAN NOT NULL DEFAULT FALSE,
    draw_interval         INTEGER NOT NULL DEFAULT 2,
    auto_draw              BOOLEAN NOT NULL DEFAULT TRUE,
    stake_amount          INTEGER NOT NULL DEFAULT 10,
    prize_pool            INTEGER NOT NULL DEFAULT 0,
    prize_pool_real       INTEGER NOT NULL DEFAULT 0,
    prize_pool_bonus      INTEGER NOT NULL DEFAULT 0,
    taken_cartelas        JSONB NOT NULL DEFAULT '[]'::jsonb,
    min_players_to_start  INTEGER NOT NULL DEFAULT 1,
    countdown_seconds     INTEGER NOT NULL DEFAULT 30,
    cartela_min           INTEGER NOT NULL DEFAULT 1,
    cartela_max           INTEGER NOT NULL DEFAULT 250,
    countdown_started_at  TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- RoomRepository.get_latest() / list_recent(): newest round first
CREATE INDEX IF NOT EXISTS idx_game_rooms_created_at ON game_rooms (created_at DESC);

-- ----------------------------------------------------------------------------
-- cards
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cards (
    id              TEXT PRIMARY KEY,
    room_id         TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    variant         TEXT NOT NULL,
    cartela_number  INTEGER NOT NULL,
    grid            JSONB NOT NULL,          -- 5x5 nested array of cell objects - no encoding trick needed
    funded_by       TEXT NOT NULL DEFAULT 'unfunded', -- set at stake charge; unknown values fail closed to bonus
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- CardRepository.list_by_room()
CREATE INDEX IF NOT EXISTS idx_cards_room ON cards (room_id);
-- CardRepository.list_by_room_and_owner()
CREATE INDEX IF NOT EXISTS idx_cards_room_owner ON cards (room_id, owner_id);

-- ----------------------------------------------------------------------------
-- wallets  (1:1 with players, keyed directly by player_id)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS wallets (
    id                  TEXT PRIMARY KEY,
    player_id           TEXT NOT NULL UNIQUE,
    balance             INTEGER NOT NULL DEFAULT 0,
    won_balance         INTEGER NOT NULL DEFAULT 0,
    bonus_balance       INTEGER NOT NULL DEFAULT 0,
    lifetime_deposited  INTEGER NOT NULL DEFAULT 0,
    free_credit_granted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- WalletRepository.get_by_player() is the only lookup - the UNIQUE
-- constraint above already gives it an index for free.

-- ----------------------------------------------------------------------------
-- transactions  (the wallet audit ledger)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS transactions (
    id                        TEXT PRIMARY KEY,
    player_id                 TEXT NOT NULL,
    type                      TEXT NOT NULL,
    amount                    INTEGER NOT NULL,
    balance_after             INTEGER,
    status                    TEXT NOT NULL DEFAULT 'completed',
    payment_method            TEXT,
    screenshot_file_id        TEXT,
    screenshot_url            TEXT,
    room_id                   TEXT,
    admin_id                  TEXT,
    note                      TEXT,
    legal_name                TEXT,
    withdrawal_address        TEXT,
    notification_chat_id      TEXT,
    notification_message_id   BIGINT,
    notification_is_photo     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at                TIMESTAMPTZ
);
-- TransactionRepository.list_pending_topups() / list_pending_withdrawals()
CREATE INDEX IF NOT EXISTS idx_transactions_type_status ON transactions (type, status);
-- TransactionRepository.list_by_player()
CREATE INDEX IF NOT EXISTS idx_transactions_player ON transactions (player_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- payment_methods
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS payment_methods (
    id                  TEXT PRIMARY KEY,
    key                 TEXT NOT NULL UNIQUE,
    name                TEXT NOT NULL,
    account_info        TEXT NOT NULL,
    account_holder      TEXT,
    instructions        TEXT,
    active              BOOLEAN NOT NULL DEFAULT TRUE,
    supports_deposit    BOOLEAN NOT NULL DEFAULT TRUE,
    supports_withdrawal BOOLEAN NOT NULL DEFAULT TRUE,
    display_order       INTEGER NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- admins
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS admins (
    id              TEXT PRIMARY KEY,
    telegram_id     TEXT NOT NULL UNIQUE,   -- AdminRepository keys documents by telegram_id directly
    is_super_admin  BOOLEAN NOT NULL DEFAULT FALSE,
    added_by        TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- system_settings  (singleton row, id is always 'global')
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS system_settings (
    id                              TEXT PRIMARY KEY DEFAULT 'global',
    stake_amount                    INTEGER NOT NULL DEFAULT 10,
    free_credit_amount              INTEGER NOT NULL DEFAULT 50,
    lobby_countdown_seconds         INTEGER NOT NULL DEFAULT 30,
    draw_interval                   INTEGER NOT NULL DEFAULT 2,
    min_deposit                     INTEGER NOT NULL DEFAULT 50,
    max_deposit                     INTEGER NOT NULL DEFAULT 70000,
    min_withdrawal                  INTEGER NOT NULL DEFAULT 200,
    max_withdrawal                  INTEGER NOT NULL DEFAULT 10000,
    payout_ratio                    DOUBLE PRECISION NOT NULL DEFAULT 0.8,
    referral_bonus                  INTEGER NOT NULL DEFAULT 20,
    max_referrals_per_user          INTEGER NOT NULL DEFAULT 3,
    cards_per_player                INTEGER NOT NULL DEFAULT 4,
    min_players_to_start            INTEGER NOT NULL DEFAULT 5 CHECK (min_players_to_start >= 2),
    cartela_min                     INTEGER NOT NULL DEFAULT 1,
    cartela_max                     INTEGER NOT NULL DEFAULT 250,
    game_inactivity_timeout_minutes INTEGER NOT NULL DEFAULT 0,
    support_contact                 TEXT NOT NULL DEFAULT '@safari_support_1',
    bot_system_enabled              BOOLEAN NOT NULL DEFAULT FALSE,
    deposits_enabled                BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- bot_players
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bot_players (
    id              TEXT PRIMARY KEY,
    player_id       TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    avatar_url      TEXT,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_played_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_bot_players_last_played_at
    ON bot_players (last_played_at ASC NULLS FIRST);

-- ----------------------------------------------------------------------------
-- referrals
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS referrals (
    id            TEXT PRIMARY KEY,
    referrer_id   TEXT NOT NULL,
    referred_id   TEXT NOT NULL UNIQUE,   -- a player can only ever be referred once
    bonus_amount  INTEGER NOT NULL DEFAULT 0,
    awarded       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    awarded_at    TIMESTAMPTZ
);
-- ReferralRepository.list_by_referrer()
CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals (referrer_id);
-- ReferralRepository.list_all(): newest first (admin panel)
CREATE INDEX IF NOT EXISTS idx_referrals_created_at ON referrals (created_at DESC);

-- ----------------------------------------------------------------------------
-- claims  (win-verification audit records)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS claims (
    id                    TEXT PRIMARY KEY,
    room_id               TEXT NOT NULL,
    player_id             TEXT NOT NULL,
    card_id               TEXT NOT NULL,
    claimed_pattern       TEXT NOT NULL,
    status                TEXT NOT NULL DEFAULT 'pending',
    verification_message  TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at           TIMESTAMPTZ
);

-- ----------------------------------------------------------------------------
-- draw_logs  (RNG fairness audit trail)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS draw_logs (
    id          TEXT PRIMARY KEY,
    room_id     TEXT NOT NULL,
    seed        TEXT NOT NULL,
    sequence    JSONB NOT NULL DEFAULT '[]'::jsonb,
    final_hash  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- DrawLogRepository.get_by_room()
CREATE INDEX IF NOT EXISTS idx_draw_logs_room ON draw_logs (room_id);

-- ----------------------------------------------------------------------------
-- link_codes  (web <-> Telegram account linking, one-time short-lived codes)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS link_codes (
    id                TEXT PRIMARY KEY,
    code              TEXT NOT NULL UNIQUE,
    web_player_id     TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending',
    telegram_id       TEXT,
    linked_player_id  TEXT,
    session_token     TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at        TIMESTAMPTZ
);

-- ----------------------------------------------------------------------------
-- Backfill for deployments that ran an earlier version of this schema
-- before player banning existed (safe to re-run; no-ops once applied).
-- ----------------------------------------------------------------------------
ALTER TABLE players ADD COLUMN IF NOT EXISTS is_banned  BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE players ADD COLUMN IF NOT EXISTS ban_reason TEXT;

-- ----------------------------------------------------------------------------
-- Fruit Slots (3x3 slot machine) - a second game sharing the Bingo bot's
-- players/wallets for real balance, but with its OWN settings and its OWN
-- promotional bonus ledger (slots_wallets) - the Bingo bonus_balance is
-- never read or written by this game. Ruleset ported from the "Fruit
-- Reels" reference game (slot-game/ in this repo): 8 symbols named after
-- the pixel-art assets in slot-game/assets/ (nautical/treasure theme,
-- "wheel" is the wild), 5 paylines, coin-bet x active-lines betting, a
-- "shell" partial-match rule. See
-- supabase/migrations/20260725_add_fruit_slots.sql and
-- supabase/migrations/20260726_slots_ruleset_v2.sql for the full design
-- notes and history on each table below.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS slots_settings (
    id                     TEXT PRIMARY KEY DEFAULT 'global',
    enabled                BOOLEAN NOT NULL DEFAULT TRUE,
    admin_only_mode        BOOLEAN NOT NULL DEFAULT TRUE,
    coin_bet_options        JSONB NOT NULL DEFAULT '[5,10,20,50,100]'::jsonb,
    default_coin_bet        INTEGER NOT NULL DEFAULT 10,
    default_active_lines    INTEGER NOT NULL DEFAULT 3,
    deposit_bonus_enabled   BOOLEAN NOT NULL DEFAULT TRUE,
    deposit_bonus_percent   INTEGER NOT NULL DEFAULT 25 CHECK (deposit_bonus_percent BETWEEN 0 AND 100),
    symbol_weights          JSONB NOT NULL DEFAULT '{"rope":18,"seastar":17,"lifebuoy":15,"wheel":7,"binocular":13,"chest":8,"anchor":11,"shell":15}'::jsonb,
    payouts                 JSONB NOT NULL DEFAULT '{"rope":{"3":6},"seastar":{"3":7},"lifebuoy":{"3":9},"wheel":{"3":45},"binocular":{"3":12},"chest":{"3":30},"anchor":{"3":15},"shell":{"1":1,"2":4,"3":18}}'::jsonb,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slots_wallets (
    id                      TEXT PRIMARY KEY,
    player_id               TEXT NOT NULL UNIQUE,
    bonus_balance           INTEGER NOT NULL DEFAULT 0,
    lifetime_bonus_granted  INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slot_spins (
    id                  TEXT PRIMARY KEY,
    player_id           TEXT NOT NULL,
    coin_bet             INTEGER NOT NULL,
    active_lines         INTEGER NOT NULL,
    bet_amount          INTEGER NOT NULL,  -- coin_bet * active_lines, kept for quick aggregate queries
    funded_by            TEXT NOT NULL,
    grid                 JSONB NOT NULL,
    win_lines            JSONB NOT NULL DEFAULT '[]'::jsonb,
    payout_amount        INTEGER NOT NULL DEFAULT 0,
    is_win               BOOLEAN NOT NULL DEFAULT FALSE,
    real_balance_after   INTEGER NOT NULL,
    bonus_balance_after  INTEGER NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_slot_spins_created_at ON slot_spins (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_slot_spins_player ON slot_spins (player_id, created_at DESC);

-- ============================================================================
-- Done. No seed data here on purpose - SettingsRepository.get_or_create(),
-- AdminService.ensure_super_admin_bootstrapped(), and
-- no payment-method seed data is present. Payment methods are configured by
-- an admin and read only from this database.
-- ============================================================================
