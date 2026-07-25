-- Migration: Fruit Slots (3x3 slot machine) - new game, separate bonus ledger
--
-- Deliberately three brand-new tables rather than reusing/extending the
-- Bingo ones:
--   * slots_settings  - its own singleton settings row, so Bingo and Fruit
--     Slots can be tuned completely independently from the admin panel
--     (separate "System Settings" groups) without either affecting the
--     other's stake/bet limits, bonus %, or payout tables.
--   * slots_wallets    - a bonus balance that exists ONLY for this game.
--     Real money balance is intentionally NOT duplicated here - Fruit
--     Slots spends/wins against the player's existing `wallets` row
--     (balance/won_balance), exactly like a Bingo stake does, so a
--     player's real balance is always one number across both games. Only
--     the promotional bonus balance is kept separate, per the explicit
--     requirement that this game's bonus program never touches or moves
--     a player's existing Bingo bonus_balance.
--   * slot_spins       - one row per spin, the audit trail / game history
--     equivalent of Bingo's `draw_logs` + `claims`, shown in the admin
--     panel's Games History tab alongside (but filterable separately
--     from) bingo rounds.
CREATE TABLE IF NOT EXISTS slots_settings (
    id                     TEXT PRIMARY KEY DEFAULT 'global',
    -- Master kill switch - independent of admin_only_mode so the game can
    -- be paused entirely (e.g. during a payout-table change) without
    -- touching the public/admin-only gate.
    enabled                BOOLEAN NOT NULL DEFAULT TRUE,
    -- While true, only accounts present in the `admins` table may open
    -- /slots or call any /api/slots/* endpoint - this is the gate this
    -- whole feature launches behind until it's ready for every player.
    admin_only_mode        BOOLEAN NOT NULL DEFAULT TRUE,
    min_bet                INTEGER NOT NULL DEFAULT 5,
    max_bet                INTEGER NOT NULL DEFAULT 200,
    bet_step                INTEGER NOT NULL DEFAULT 5,
    default_bet             INTEGER NOT NULL DEFAULT 10,
    -- First-deposit welcome bonus, credited into slots_wallets.bonus_balance
    -- (never the Bingo bonus_balance) the first time - and only the first
    -- time - a player's deposit is approved, regardless of whether that
    -- approval happened via the bot or the web admin panel.
    deposit_bonus_enabled   BOOLEAN NOT NULL DEFAULT TRUE,
    deposit_bonus_percent   INTEGER NOT NULL DEFAULT 25 CHECK (deposit_bonus_percent BETWEEN 0 AND 100),
    -- Relative RNG weight per symbol (higher = appears more often). Keys:
    -- cherry, lemon, orange, watermelon, bell, star, seven.
    symbol_weights          JSONB NOT NULL DEFAULT '{"cherry":30,"lemon":25,"orange":19,"watermelon":12,"bell":7,"star":4,"seven":3}'::jsonb,
    -- Payout multiplier of the bet for three-of-a-kind on one payline.
    payouts                 JSONB NOT NULL DEFAULT '{"cherry":3,"lemon":4,"orange":4,"watermelon":5,"bell":10,"star":20,"seven":55}'::jsonb,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slots_wallets (
    id                      TEXT PRIMARY KEY,
    player_id               TEXT NOT NULL UNIQUE,
    bonus_balance           INTEGER NOT NULL DEFAULT 0,
    -- Lifetime total ever granted (welcome bonus + any future promos) -
    -- display-only, mirrors wallets.lifetime_deposited's role.
    lifetime_bonus_granted  INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS slot_spins (
    id                  TEXT PRIMARY KEY,
    player_id           TEXT NOT NULL,
    bet_amount          INTEGER NOT NULL,
    -- "real" | "bonus" | "mixed:<real>:<bonus>" - same encoding
    -- convention as cards.funded_by / Transaction.note in the Bingo side,
    -- so a mixed-funded spin's payout can be split back proportionally.
    funded_by            TEXT NOT NULL,
    grid                 JSONB NOT NULL,          -- 3x3 array of symbol keys
    win_lines            JSONB NOT NULL DEFAULT '[]'::jsonb, -- [{line, symbol, multiplier, payout}]
    payout_amount        INTEGER NOT NULL DEFAULT 0,
    is_win               BOOLEAN NOT NULL DEFAULT FALSE,
    real_balance_after   INTEGER NOT NULL,
    bonus_balance_after  INTEGER NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- SlotSpinRepository.list_by_player() / list_recent(): newest first
CREATE INDEX IF NOT EXISTS idx_slot_spins_created_at ON slot_spins (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_slot_spins_player ON slot_spins (player_id, created_at DESC);
