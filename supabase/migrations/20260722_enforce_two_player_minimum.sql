-- Existing deployments may have an old testing value of 1. Normalize it
-- before adding the database constraint so no production round can start
-- with fewer than two players, even if settings are edited outside the UI.
UPDATE system_settings
SET min_players_to_start = 2
WHERE min_players_to_start < 2;

ALTER TABLE system_settings
  DROP CONSTRAINT IF EXISTS system_settings_min_players_to_start_check;

ALTER TABLE system_settings
  ADD CONSTRAINT system_settings_min_players_to_start_check
  CHECK (min_players_to_start >= 2);
