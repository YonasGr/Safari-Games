-- Migration: Add stop_loss_enabled and daily_loss_limit to keno_settings, slots_settings, and aviator_settings

ALTER TABLE keno_settings
ADD COLUMN IF NOT EXISTS stop_loss_enabled BOOLEAN NOT NULL DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS daily_loss_limit INTEGER NOT NULL DEFAULT 5000;

ALTER TABLE slots_settings
ADD COLUMN IF NOT EXISTS stop_loss_enabled BOOLEAN NOT NULL DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS daily_loss_limit INTEGER NOT NULL DEFAULT 5000;

ALTER TABLE aviator_settings
ADD COLUMN IF NOT EXISTS stop_loss_enabled BOOLEAN NOT NULL DEFAULT TRUE,
ADD COLUMN IF NOT EXISTS daily_loss_limit INTEGER NOT NULL DEFAULT 5000;
