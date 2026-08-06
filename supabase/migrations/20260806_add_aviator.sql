-- Migration: Aviator crash game - new game, own settings + provably-fair
-- round audit trail. Follows the same "own tables, shared real wallet"
-- shape as Fruit Slots (20260725_add_fruit_slots.sql) and Keno
-- (20260727_add_keno.sql):
--   * aviator_settings - own singleton settings row, tuned independently
--     from Bingo/Slots/Keno in the admin panel.
--   * aviator_rounds   - one row per round: the committed seed hash
--     published BEFORE betting closes, the crash point, and (after the
--     round crashes) the revealed seed - so any player can independently
--     recompute sha256(server_seed) against the commit and recompute the
--     crash point from the formula, proving the outcome wasn't decided
--     after seeing bets.
--   * aviator_bets     - one row per player bet in a round, the audit
--     trail / game history equivalent of slot_spins, shown in the admin
--     panel's Games History tab.
-- Real money betting goes through the existing `wallets` table exactly
-- like a Bingo stake or Slots spin does (debit_for_stake / credit_payout)
-- - nothing here duplicates real balance.

CREATE TABLE IF NOT EXISTS aviator_settings (
    id                      TEXT PRIMARY KEY DEFAULT 'global',
    -- Master kill switch, independent of admin_only_mode.
    enabled                 BOOLEAN NOT NULL DEFAULT TRUE,
    -- While true, only accounts present in the `admins` table may open
    -- /aviator or call any /api/aviator/* endpoint.
    admin_only_mode         BOOLEAN NOT NULL DEFAULT TRUE,
    min_bet                 INTEGER NOT NULL DEFAULT 5,
    max_bet                 INTEGER NOT NULL DEFAULT 1000,
    -- Long-run house edge baked into the crash-point formula (see
    -- AviatorService.crash_point) - 0.04 means ~96% RTP.
    house_edge_percent      NUMERIC(5,2) NOT NULL DEFAULT 4.00 CHECK (house_edge_percent BETWEEN 0 AND 50),
    betting_window_seconds  NUMERIC(5,2) NOT NULL DEFAULT 6.00,
    -- How fast the multiplier climbs: multiplier = e^(growth_rate * elapsed_seconds).
    growth_rate             NUMERIC(6,4) NOT NULL DEFAULT 0.1500,
    -- Cosmetic ceiling only - a crash point above this is clamped for
    -- display sanity; it does not change the underlying RTP math.
    max_multiplier_cap      NUMERIC(8,2) NOT NULL DEFAULT 1000.00,
    crashed_pause_seconds   NUMERIC(5,2) NOT NULL DEFAULT 3.00,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS aviator_rounds (
    id                  TEXT PRIMARY KEY,
    round_number        BIGINT GENERATED ALWAYS AS IDENTITY,
    -- Published to every client BEFORE betting closes.
    server_seed_hash    TEXT NOT NULL,
    -- Revealed only after the round crashes - NULL while running, so a
    -- client can never learn it early.
    server_seed         TEXT,
    house_edge_percent  NUMERIC(5,2) NOT NULL,
    growth_rate         NUMERIC(6,4) NOT NULL,
    crash_point         NUMERIC(8,2) NOT NULL,
    status              TEXT NOT NULL DEFAULT 'waiting'
                          CHECK (status IN ('waiting', 'running', 'crashed')),
    started_at          TIMESTAMPTZ,
    crashed_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_aviator_rounds_created_at ON aviator_rounds (created_at DESC);

CREATE TABLE IF NOT EXISTS aviator_bets (
    id                  TEXT PRIMARY KEY,
    round_id            TEXT NOT NULL REFERENCES aviator_rounds(id),
    player_id           TEXT NOT NULL,
    stake               INTEGER NOT NULL,
    -- "real" | "bonus" | "mixed:<real>:<bonus>" - same convention as
    -- cards.funded_by / SlotSpin.funded_by.
    funded_by           TEXT NOT NULL,
    -- If set, server auto-cashes-out the instant the live multiplier
    -- reaches this value, without waiting for a client round trip.
    auto_cashout_at     NUMERIC(8,2),
    cashed_out_at       NUMERIC(8,2),   -- multiplier at cashout, NULL if never cashed out
    payout              INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending', 'won', 'lost')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    settled_at          TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_aviator_bets_round ON aviator_bets (round_id);
CREATE INDEX IF NOT EXISTS idx_aviator_bets_player ON aviator_bets (player_id, created_at DESC);
-- AviatorService.get_active_bet(): at most one live (pending) bet per
-- player per round - enforced here, not just in application code.
CREATE UNIQUE INDEX IF NOT EXISTS idx_aviator_bets_one_pending_per_round
    ON aviator_bets (round_id, player_id) WHERE status = 'pending';
