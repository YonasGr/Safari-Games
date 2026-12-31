-- Promotion tables. Also applied automatically at startup.
CREATE TABLE IF NOT EXISTS promo_settings (
    id TEXT PRIMARY KEY,
    winner_interval_minutes INTEGER NOT NULL DEFAULT 10,
    winner_paused BOOLEAN NOT NULL DEFAULT FALSE,
    winner_template TEXT NOT NULL DEFAULT '',
    last_winner_post_at TIMESTAMPTZ,
    bonus_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    bonus_min_deposit INTEGER NOT NULL DEFAULT 100,
    bonus_type TEXT NOT NULL DEFAULT 'fixed',
    bonus_value INTEGER NOT NULL DEFAULT 0,
    bonus_cap INTEGER NOT NULL DEFAULT 0,
    bonus_wallet TEXT NOT NULL DEFAULT 'bonus',
    bonus_once_per_player BOOLEAN NOT NULL DEFAULT FALSE,
    bonus_template TEXT NOT NULL DEFAULT '',
    bonus_custom_message TEXT NOT NULL DEFAULT '',
    -- The offer players were actually told about (set by "Post").
    live_campaign_id TEXT,
    live_since TIMESTAMPTZ,
    live_min_deposit INTEGER,
    live_type TEXT,
    live_value INTEGER,
    live_cap INTEGER,
    live_wallet TEXT,
    live_once_per_player BOOLEAN
);
INSERT INTO promo_settings (id) VALUES ('global') ON CONFLICT (id) DO NOTHING;
CREATE TABLE IF NOT EXISTS winner_queue (
    seq BIGSERIAL PRIMARY KEY,
    winner_name TEXT NOT NULL,
    amount INTEGER NOT NULL,
    phone_masked TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    posted_at TIMESTAMPTZ,
    delivered INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE INDEX IF NOT EXISTS winner_queue_status_idx ON winner_queue (status, seq);
CREATE TABLE IF NOT EXISTS deposit_bonuses (
    deposit_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    player_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    wallet TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS deposit_bonuses_campaign_idx ON deposit_bonuses (campaign_id, player_id);
ALTER TABLE promo_settings
    ADD COLUMN IF NOT EXISTS ref_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS ref_amount INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS ref_min_deposit INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS ref_cap INTEGER NOT NULL DEFAULT 10,
    ADD COLUMN IF NOT EXISTS ref_budget INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS ref_wallet TEXT NOT NULL DEFAULT 'main',
    ADD COLUMN IF NOT EXISTS ref_template TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS ref_custom_message TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS ref_campaign_id TEXT,
    ADD COLUMN IF NOT EXISTS ref_live_since TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS ref_live_amount INTEGER,
    ADD COLUMN IF NOT EXISTS ref_live_min_deposit INTEGER,
    ADD COLUMN IF NOT EXISTS ref_live_cap INTEGER,
    ADD COLUMN IF NOT EXISTS ref_live_wallet TEXT;
CREATE TABLE IF NOT EXISTS promo_images (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    content BYTEA NOT NULL
);
CREATE TABLE IF NOT EXISTS referral_promo_payouts (
    referral_id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL,
    referrer_id TEXT NOT NULL,
    amount INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS referral_promo_payouts_idx ON referral_promo_payouts (campaign_id, referrer_id);
