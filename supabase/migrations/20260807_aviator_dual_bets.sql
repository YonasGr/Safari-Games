-- Migration: Aviator dual bets support
-- Allows players to place up to 2 independent bets in the same round (Bet Panel 1 and Bet Panel 2)

ALTER TABLE aviator_bets 
ADD COLUMN IF NOT EXISTS bet_slot INTEGER NOT NULL DEFAULT 1 CHECK (bet_slot IN (1, 2));

-- Re-create unique index to enforce at most one pending bet per player PER BET SLOT per round
DROP INDEX IF EXISTS idx_aviator_bets_one_pending_per_round;

CREATE UNIQUE INDEX IF NOT EXISTS idx_aviator_bets_one_pending_per_slot
    ON aviator_bets (round_id, player_id, bet_slot) WHERE status = 'pending';
