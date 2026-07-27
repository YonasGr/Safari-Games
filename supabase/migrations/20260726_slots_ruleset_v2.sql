-- Migration: Fruit Slots ruleset v2 - ported from the "Fruit Reels"
-- reference game (slot-game/ in this repo).
--
-- This REPLACES the betting model and paytable shape introduced in
-- 20260725_add_fruit_slots.sql, which already ran against production.
-- Changes here are additive/backward-compatible at the SQL level (old
-- columns are dropped only after their replacements exist), since
-- slots_settings/slot_spins may already contain a live row.
--
-- What's changing and why:
--   * Betting was a flat bet_amount (min/max/step). The reference game
--     bets coin_bet x active_lines (1-5 lines, 5 coin sizes) - each
--     winning line pays multiplier x coin_bet, not the total stake.
--   * The symbol set grows from 7 generic fruit symbols to the reference
--     game's 8-symbol structure, one of which is a WILD that substitutes
--     for any symbol when matching a line. Symbols are named after the
--     actual pixel-art assets in slot-game/assets/ (a nautical/treasure
--     theme) rather than the reference game's placeholder tinted-diamond
--     spritesheet - "wheel" (ship's wheel) is the wild.
--   * payouts changes shape from {symbol: multiplier} to
--     {symbol: {"1": x, "2": y, "3": z}} - every symbol needs a "3"
--     entry, but cherry additionally pays on a partial 1-or-2 match
--     (the reference game's "classic cherry rule").

-- --- slots_settings: replace the bet-amount fields with coin-bet x lines ---
ALTER TABLE slots_settings ADD COLUMN IF NOT EXISTS coin_bet_options JSONB NOT NULL DEFAULT '[5,10,20,50,100]'::jsonb;
ALTER TABLE slots_settings ADD COLUMN IF NOT EXISTS default_coin_bet INTEGER NOT NULL DEFAULT 10;
ALTER TABLE slots_settings ADD COLUMN IF NOT EXISTS default_active_lines INTEGER NOT NULL DEFAULT 3;
ALTER TABLE slots_settings DROP COLUMN IF EXISTS min_bet;
ALTER TABLE slots_settings DROP COLUMN IF EXISTS max_bet;
ALTER TABLE slots_settings DROP COLUMN IF EXISTS bet_step;
ALTER TABLE slots_settings DROP COLUMN IF EXISTS default_bet;

-- New symbol set (8 symbols named after the actual pixel-art assets in
-- slot-game/assets/ - a nautical/treasure theme, "wheel" is the wild) and
-- payout shape ({symbol: {count: multiplier}}). Retuned from the
-- reference game's original numbers, which simulate to ~130% RTP (a fun
-- demo number that loses money for the house) - these simulate to ~90%
-- RTP instead, same mechanics. See SlotsService.estimate_rtp.
ALTER TABLE slots_settings ALTER COLUMN symbol_weights SET DEFAULT
    '{"rope":18,"seastar":17,"lifebuoy":15,"wheel":7,"binocular":13,"chest":8,"anchor":11,"shell":15}'::jsonb;
ALTER TABLE slots_settings ALTER COLUMN payouts SET DEFAULT
    '{"rope":{"3":6},"seastar":{"3":7},"lifebuoy":{"3":9},"wheel":{"3":45},"binocular":{"3":12},"chest":{"3":30},"anchor":{"3":15},"shell":{"1":1,"2":4,"3":18}}'::jsonb;

-- The 'global' settings row was very likely already created (by
-- get_or_create()) with the OLD symbol set/payout shape before this
-- migration runs, since the feature already launched in admin-only
-- testing - a column DEFAULT only applies to future inserts, so
-- explicitly overwrite that existing row to the new values here.
UPDATE slots_settings
SET
    symbol_weights = '{"rope":18,"seastar":17,"lifebuoy":15,"wheel":7,"binocular":13,"chest":8,"anchor":11,"shell":15}'::jsonb,
    payouts = '{"rope":{"3":6},"seastar":{"3":7},"lifebuoy":{"3":9},"wheel":{"3":45},"binocular":{"3":12},"chest":{"3":30},"anchor":{"3":15},"shell":{"1":1,"2":4,"3":18}}'::jsonb,
    updated_at = now()
WHERE id = 'global';

-- --- slot_spins: add coin_bet/active_lines, keep bet_amount as their product ---
ALTER TABLE slot_spins ADD COLUMN IF NOT EXISTS coin_bet INTEGER;
ALTER TABLE slot_spins ADD COLUMN IF NOT EXISTS active_lines INTEGER;
-- Backfill any spins already logged under the old flat-bet model (should
-- be few-to-none, this launched in admin-only testing) as a single
-- coin_bet covering 1 line, so the column stays truthful rather than
-- guessing a coin/line split that was never actually chosen.
UPDATE slot_spins SET coin_bet = bet_amount, active_lines = 1 WHERE coin_bet IS NULL;
ALTER TABLE slot_spins ALTER COLUMN coin_bet SET NOT NULL;
ALTER TABLE slot_spins ALTER COLUMN active_lines SET NOT NULL;
