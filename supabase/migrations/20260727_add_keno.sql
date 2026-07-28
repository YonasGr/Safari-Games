-- Migration: Keno Master (80-ball, round-based Keno) - a third game,
-- separate bonus ledger, following the exact same "own tables, shared
-- real balance" pattern as Fruit Slots (see
-- supabase/migrations/20260725_add_fruit_slots.sql for the original
-- rationale, which applies here unchanged):
--
--   * keno_settings - its own singleton settings row, tuned completely
--     independently of Bingo and Fruit Slots from the admin panel.
--   * keno_wallets  - a bonus balance that exists ONLY for Keno. Real
--     money balance is NOT duplicated here - Keno spends/wins against
--     the player's existing `wallets` row (balance/won_balance), exactly
--     like a Bingo stake or a Fruit Slots spin does. Only the
--     promotional first-deposit bonus is kept separate, per the explicit
--     requirement that this bonus program never touches or moves a
--     player's Bingo bonus_balance OR their Fruit Slots bonus_balance.
--   * keno_rounds   - one row per shared round. Every player watching at
--     the same wall-clock time is in the same round (round id is a
--     deterministic function of time, exactly like the reference demo),
--     but - UNLIKE the reference demo - the 20 drawn numbers are NEVER
--     computed by a public, client-side-reproducible formula. The
--     reference implementation (keno-master.html) seeds a PRNG with
--     nothing but the round id, which is itself just `floor(time /
--     cycle_length)` - a number anyone can compute for any future round
--     without placing a single ticket. That means anyone who read the
--     page source could pre-compute every future round's winning
--     numbers before betting even opens. Here, the draw is generated
--     server-side, once, using a cryptographically secure RNG, the
--     moment the betting window for that round actually closes - and is
--     never exposed to any client before then. See KenoService for the
--     exact mechanics (an UPDATE ... WHERE drawn_numbers IS NULL guard
--     makes the generation race-safe with no locking needed).
--   * keno_tickets  - one row per reserved ticket, the audit trail /
--     game history equivalent of Fruit Slots' slot_spins.
CREATE TABLE IF NOT EXISTS keno_settings (
    id                     TEXT PRIMARY KEY DEFAULT 'global',
    enabled                BOOLEAN NOT NULL DEFAULT TRUE,
    admin_only_mode        BOOLEAN NOT NULL DEFAULT TRUE,
    -- Ticket bet amount options (ETB) - player picks one, like Fruit
    -- Slots' coin_bet_options.
    bet_options            JSONB NOT NULL DEFAULT '[5,10,20,50,100]'::jsonb,
    default_bet            INTEGER NOT NULL DEFAULT 10,
    -- Round timing, all admin-tunable without a redeploy.
    bet_window_seconds      INTEGER NOT NULL DEFAULT 30 CHECK (bet_window_seconds >= 10),
    draw_interval_seconds   INTEGER NOT NULL DEFAULT 2 CHECK (draw_interval_seconds >= 1),
    result_pause_seconds    INTEGER NOT NULL DEFAULT 6 CHECK (result_pause_seconds >= 2),
    -- First-deposit welcome bonus, credited into keno_wallets.bonus_balance
    -- (never Bingo's or Fruit Slots') the first time - and only the
    -- first time - a player's deposit is approved, via bot or web panel.
    deposit_bonus_enabled   BOOLEAN NOT NULL DEFAULT TRUE,
    deposit_bonus_percent   INTEGER NOT NULL DEFAULT 25 CHECK (deposit_bonus_percent BETWEEN 0 AND 100),
    -- picks-count -> {hits: multiplier}, string keys throughout (JSON/JSONB
    -- round-trip). Ported from the keno-master.html reference paytable.
    payouts JSONB NOT NULL DEFAULT '{
        "1":{"1":3},
        "2":{"2":12},
        "3":{"2":1,"3":40},
        "4":{"2":1,"3":4,"4":100},
        "5":{"3":1,"4":15,"5":300},
        "6":{"3":1,"4":4,"5":50,"6":700},
        "7":{"4":2,"5":15,"6":150,"7":1200},
        "8":{"4":1,"5":8,"6":80,"7":400,"8":1800},
        "9":{"4":1,"5":4,"6":20,"7":100,"8":600,"9":3000},
        "10":{"5":2,"6":15,"7":40,"8":150,"9":1500,"10":8000}
    }'::jsonb,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS keno_wallets (
    id                      TEXT PRIMARY KEY,
    player_id               TEXT NOT NULL UNIQUE,
    bonus_balance           INTEGER NOT NULL DEFAULT 0,
    lifetime_bonus_granted  INTEGER NOT NULL DEFAULT 0,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS keno_rounds (
    -- Deterministic round number: floor(epoch_ms / cycle_ms) at the
    -- settings' timing in effect when the round started. Shared by every
    -- client polling at that moment, same as the reference demo's
    -- roundId - the difference is everything below this column.
    id                  BIGINT PRIMARY KEY,
    -- NULL until the betting window closes for this round; set exactly
    -- once via an atomic "WHERE drawn_numbers IS NULL" update, which is
    -- also the signal to run settlement for every ticket in the round.
    drawn_numbers       JSONB,
    -- Set in the same statement/transaction that first sets drawn_numbers,
    -- so a concurrent poller can never observe drawn_numbers set but
    -- settlement not yet run.
    settled_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS keno_tickets (
    id                  TEXT PRIMARY KEY,
    round_id            BIGINT NOT NULL,
    player_id           TEXT NOT NULL,
    picks               JSONB NOT NULL,          -- sorted array of 1-10 unique numbers, 1-80
    bet_amount          INTEGER NOT NULL,
    -- "real" | "bonus" | "mixed:<real>:<bonus>" - same convention as
    -- Fruit Slots' funded_by / Transaction.note.
    funded_by            TEXT NOT NULL,
    hits                INTEGER,                 -- NULL until settled
    payout_amount       INTEGER NOT NULL DEFAULT 0,
    is_win              BOOLEAN NOT NULL DEFAULT FALSE,
    settled             BOOLEAN NOT NULL DEFAULT FALSE,
    real_balance_after  INTEGER,
    bonus_balance_after INTEGER,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_keno_tickets_round ON keno_tickets (round_id);
CREATE INDEX IF NOT EXISTS idx_keno_tickets_player ON keno_tickets (player_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_keno_tickets_unsettled ON keno_tickets (round_id) WHERE NOT settled;
CREATE INDEX IF NOT EXISTS idx_keno_rounds_created_at ON keno_rounds (created_at DESC);
