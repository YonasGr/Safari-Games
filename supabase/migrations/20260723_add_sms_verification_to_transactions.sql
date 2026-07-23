-- Migration: Add sms_text and payment_verification_url to transactions table
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS sms_text TEXT;
ALTER TABLE transactions ADD COLUMN IF NOT EXISTS payment_verification_url TEXT;

-- Create unique index on payment_verification_url to prevent duplicate deposit requests
CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_payment_verification_url
ON transactions (payment_verification_url)
WHERE payment_verification_url IS NOT NULL;
