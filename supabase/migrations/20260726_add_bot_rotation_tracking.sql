-- Migration: Track when each bot last played, so the bot service can
-- rotate through the full pool of 50 bots (least-recently-used first)
-- instead of the same handful of bots tending to get picked every round.
ALTER TABLE bot_players ADD COLUMN IF NOT EXISTS last_played_at TIMESTAMPTZ;

-- NULLS FIRST is the default for ascending sort in Postgres, but we index
-- explicitly so "bots that have never played" are always favored first,
-- then oldest-played-first, without a full table scan as the bot count
-- grows.
CREATE INDEX IF NOT EXISTS idx_bot_players_last_played_at
    ON bot_players (last_played_at ASC NULLS FIRST);
