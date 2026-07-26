-- Migration: Track how much of each room's prize_pool is real (deposited)
-- money vs bonus credit, set once when the round starts. Payouts must be
-- split against this - the pool's actual composition - never against just
-- the winning card's own funding, otherwise a real-money stake can win
-- (and make withdrawable) money that only ever existed as promotional
-- bonus credit from other players' stakes.
ALTER TABLE game_rooms ADD COLUMN IF NOT EXISTS prize_pool_real INTEGER NOT NULL DEFAULT 0;
ALTER TABLE game_rooms ADD COLUMN IF NOT EXISTS prize_pool_bonus INTEGER NOT NULL DEFAULT 0;

-- Migration: 3-track lobby (real_10, real_50, bonus). Each track has its
-- own concurrently-running room, its own stake amount, and its own
-- independent bot enabled/max-bots toggle in the admin panel.
ALTER TABLE game_rooms ADD COLUMN IF NOT EXISTS track TEXT NOT NULL DEFAULT 'real_10';
CREATE INDEX IF NOT EXISTS idx_game_rooms_track_state ON game_rooms (track, state);

ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS stake_amount_real_10 INTEGER NOT NULL DEFAULT 10;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS stake_amount_real_50 INTEGER NOT NULL DEFAULT 50;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS stake_amount_bonus INTEGER NOT NULL DEFAULT 10;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS bot_enabled_real_10 BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS bot_enabled_real_50 BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS bot_enabled_bonus BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS max_bots_real_10 INTEGER NOT NULL DEFAULT 10;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS max_bots_real_50 INTEGER NOT NULL DEFAULT 10;
ALTER TABLE system_settings ADD COLUMN IF NOT EXISTS max_bots_bonus INTEGER NOT NULL DEFAULT 10;

-- Backfill: carry forward whatever the old global stake/bot settings
-- were into the real_10 track specifically, so existing deployments keep
-- the same behavior on that track after upgrading.
UPDATE system_settings SET
    stake_amount_real_10 = stake_amount,
    bot_enabled_real_10 = bot_system_enabled,
    max_bots_real_10 = max_bots_to_join
WHERE id = 'global';
