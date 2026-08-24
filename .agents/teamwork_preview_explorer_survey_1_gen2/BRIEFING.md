# BRIEFING — 2026-08-24T14:35:45Z

## Mission
Perform deep technical exploration of backend services, game engines (Ethio Bingo, Fruit Reels, Aviator, Keno), bots, workers, database models, migrations, and configs.

## 🔒 My Identity
- Archetype: explorer
- Roles: [explorer, synthesist]
- Working directory: /home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/
- Original parent: 912ddac8-e125-46c6-b537-ba67d244c66a
- Milestone: codebase-survey

## 🔒 Key Constraints
- Read-only investigation — do NOT implement / modify application source code
- Keep active progress.md with timestamps
- Produce analysis.md and 5-component handoff.md in working directory
- Communicate via send_message to parent (912ddac8-e125-46c6-b537-ba67d244c66a)

## Current Parent
- Conversation ID: 912ddac8-e125-46c6-b537-ba67d244c66a
- Updated: 2026-08-24T14:35:45Z

## Investigation State
- **Explored paths**:
  - `main.py`, `src/api/main.py`, `src/api/dependencies.py`, `src/api/routers/*`
  - `src/services/*` (`game_service.py`, `room_service.py`, `slots_service.py`, `aviator_service.py`, `keno_service.py`, `bot_service.py`, `wallet_service.py`, `admin_service.py`, `broadcast_service.py`, `notifications.py`, `screenshot_storage.py`, `sms_parser.py`, `referral_service.py`)
  - `src/models/schemas.py`, `src/models/database.py`
  - `src/core/config.py`, `src/core/db.py`, `src/core/admin_auth.py`, `src/core/telegram_auth.py`
  - `src/bot/telegram_bot.py`
  - `supabase/schema.sql`, `supabase/migrations/*`
  - `Dockerfile`, `docker-compose.yml`, `docker-compose.production.yml`, `Caddyfile`, `cloudflared/config.yml`
  - `aviator-bot/`, `slot-game/`
- **Key findings**:
  - 4 active game engines: Ethio Bingo (75-ball, 3 tracks), Fruit Reels (3x3 slots, 5 paylines), Aviator Crash (provably-fair HMAC-SHA256 commit-reveal, dual bets), Keno Master (80-ball, hypergeometric RTP, synchronized cycle).
  - PostgreSQL backend via `asyncpg` with direct JSONB codecs, advisory locks, connection pool (2-30 connections).
  - Bot systems: internal 50-bot rotation pool for Bingo; standalone Puppeteer bot for Aviator (`aviator-bot/`).
  - Strict financial integrity: real vs bonus segregation, won_balance tracking, proportional payout splits, SMS confirmation parsing, Azure screenshot storage with local fallback.
  - Deployment topology: FastAPI on 8000 + Telegram Bot worker + Caddy reverse proxy (80/443) + Cloudflare tunnel.
- **Unexplored areas**: None within the backend/game engine survey scope.

## Key Decisions Made
- Fully documented all 4 games, data models, repositories, bots, workers, security layers, and env configs in `analysis.md`.

## Artifact Index
- `DISPATCH.md` — Initial dispatch message
- `BRIEFING.md` — Persistent situational awareness index
- `progress.md` — Task progress & heartbeat log
- `analysis.md` — Comprehensive technical exploration report
- `handoff.md` — Final 5-component handoff report
