-- Give every Keno round a full 60-second number-selection window.
ALTER TABLE keno_settings
    ALTER COLUMN bet_window_seconds SET DEFAULT 60;

-- Apply the requested 60-second selection window to the live singleton.
UPDATE keno_settings
SET bet_window_seconds = 60,
    updated_at = now();
