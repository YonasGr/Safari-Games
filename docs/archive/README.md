# Archived infrastructure history

These documents and scripts describe previous Safari Games infrastructure
phases. They are retained for migration history and audit context only, not
as current deployment instructions.

## Current production

- AWS EC2 with Docker Compose
- FastAPI API, Telegram bot, and Caddy containers
- AWS RDS PostgreSQL in `eu-central-1`
- Local payment screenshots on the EC2 `uploads` volume

Archived material:

- `MIGRATING_TO_SUPABASE.md` documents the Firestore-to-PostgreSQL/Supabase
  migration phase.
- `AZURE_STORAGE_SETUP.md` documents an abandoned Azure Blob Storage design.
- `scripts/archive/` contains old database migration and Supabase verification
  helpers.
