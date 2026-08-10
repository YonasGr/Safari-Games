-- Migration: Add max_payout_per_ticket and max_tickets_per_player to keno_settings
-- and update default Keno payouts to calibrated tail multipliers.

ALTER TABLE keno_settings
ADD COLUMN IF NOT EXISTS max_payout_per_ticket INTEGER NOT NULL DEFAULT 10000,
ADD COLUMN IF NOT EXISTS max_tickets_per_player INTEGER NOT NULL DEFAULT 5;

-- Update existing default payouts in database if set to legacy 8000x defaults
UPDATE keno_settings
SET payouts = '{
    "1":{"1":3},
    "2":{"2":12},
    "3":{"2":1,"3":40},
    "4":{"2":1,"3":4,"4":100},
    "5":{"3":1,"4":15,"5":300},
    "6":{"3":1,"4":4,"5":50,"6":500},
    "7":{"4":2,"5":15,"6":100,"7":500},
    "8":{"4":1,"5":8,"6":50,"7":200,"8":600},
    "9":{"4":1,"5":4,"6":15,"7":80,"8":300,"9":800},
    "10":{"5":2,"6":15,"7":30,"8":100,"9":500,"10":1000}
}'::jsonb
WHERE payouts->'10'->>'10' = '8000';
