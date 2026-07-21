-- New cards are explicitly marked "unfunded" until their stake is charged.
-- Unknown funding is handled as bonus-only by WalletService, preventing a
-- malformed or legacy marker from creating withdrawable winnings.
ALTER TABLE cards
    ALTER COLUMN funded_by SET DEFAULT 'unfunded';
