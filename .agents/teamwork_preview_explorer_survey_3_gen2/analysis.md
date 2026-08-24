# Deep Technical Exploration: Infrastructure, Deployment & Documentation Ecosystem

**Survey Generation:** Explorer 3 (`teamwork_preview_explorer_survey_3_gen2`)  
**Date:** 2026-08-24  
**Project Root:** `/home/jonah/Github/bingo`  
**Working Directory:** `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_3_gen2/`

---

## Executive Summary

This report delivers a comprehensive, code-verified technical survey of the **Safari Games / Safric Bingo** infrastructure, container topology, deployment pipelines, management scripting, database schema evolution, environment configurations, and documentation catalog.

### Key Highlights & Observations:
1. **Container & Hosting Topology:** The production infrastructure is containerized via Docker and orchestrated with Docker Compose on **AWS EC2 (t4g.micro / Ubuntu)**, fronted by a **Caddy 2 reverse proxy** (with automatic Let's Encrypt TLS / HTTP/3) and optionally exposed via a **Cloudflare Zero-Trust Tunnel** (`cloudflared`).
2. **Multi-Stage Build Pipeline:** The root `Dockerfile` uses a two-stage build (`node:20-slim` with `esbuild` for static asset minification, followed by `python:3.11-slim` running as non-root user `bingo:1000`).
3. **Database Architecture:** All state is persisted in **PostgreSQL** (hosted on Supabase or Azure Flexible Server) accessed via `asyncpg` connection pools. Schema is defined in `supabase/schema.sql` and evolved through 14 sequential SQL migrations in `supabase/migrations/`.
4. **Documentation Ecosystem:** Exactly **23 Markdown documentation files** exist across the repository. While the root `README.md`, `API_REFERENCE.md`, `FRUIT_REELS_RTP_GUIDE.md`, and `GAME_SYSTEM_ANALYSIS.md` are rich and detailed, legacy discrepancies exist (e.g. `DEPLOYMENT.md` still referencing Azure Container Instances instead of the active AWS EC2 workflow, `quickstart.sh` having legacy Firebase checks, and `PROJECT_SUMMARY.md` reflecting the initial Firestore prototype).
5. **Test Suite Health:** Pytest executes 21 test files with **170 passing tests (100% pass rate)** covering game engines, auth HMAC, admin services, risk controls, and wallet transaction ledgers.

---

## 1. Containerization, Reverse Proxy & Infrastructure Topology

### 1.1 Dockerfile Architecture (`/home/jonah/Github/bingo/Dockerfile`)
The application uses a multi-stage `Dockerfile` separating frontend compilation/minification from Python backend execution:

```
┌────────────────────────────────────────────────────────────┐
│ Stage 1: Assets Build (node:20-slim)                        │
│ - Copies package.json & scripts/build_assets.sh            │
│ - Runs esbuild to minify src/static/js/*.js & css/*.css    │
└──────────────────────────┬─────────────────────────────────┘
                           │ minified src/static
┌──────────────────────────▼─────────────────────────────────┐
│ Stage 2: Runtime Engine (python:3.11-slim)                  │
│ - System packages: gcc (for wheel compilation)             │
│ - Python packages: requirements.txt via pip                │
│ - User: non-root user 'bingo' (UID 1000)                   │
│ - Exposes: 8000                                            │
│ - Default Command: ["python", "main.py", "api"]            │
└────────────────────────────────────────────────────────────┘
```

#### Key Dockerfile Details:
- **Base image:** `python:3.11-slim`
- **Builder image:** `node:20-slim` (installs `esbuild` via npm)
- **Asset minification:** Runs `bash scripts/build_assets.sh` in-place, then copies the minified static directory into the Python runtime image (`COPY --from=assets /app/src/static src/static`).
- **Security:** Creates dedicated non-root user `useradd -m -u 1000 bingo` and executes under `USER bingo`.
- **Port:** Exposes port `8000`.

---

### 1.2 Docker Compose Configurations

The repository contains two distinct Docker Compose configurations:

#### A. Local Development: `docker-compose.yml`
- **File Path:** `/home/jonah/Github/bingo/docker-compose.yml`
- **Purpose:** Local containerized testing of the API and Bot services.
- **Services:**
  - `api`: Builds root `Dockerfile`, command `["python", "main.py", "api"]`, port mapping `8000:8000`, loads `.env`.
  - `bot`: Builds root `Dockerfile`, command `["python", "main.py", "bot"]`, loads `.env`.
  - `db` (commented out): Optional local `postgres:16-alpine` on `5432:5432` with named volume `bingo-db-data` for offline development without internet access to Supabase.

#### B. Production Stack: `docker-compose.production.yml`
- **File Path:** `/home/jonah/Github/bingo/docker-compose.production.yml`
- **Purpose:** Production deployment on AWS EC2.
- **Services:**
  1. **`api` (`bingo-api`)**:
     - Image: `bingo-app:${IMAGE_TAG:-latest}`
     - Command: `["python", "main.py", "api"]`
     - Env: Loads `.env`, `PORT=8000`, `HOST=0.0.0.0`
     - Volumes: `./uploads:/app/uploads` (for local receipt screenshot uploads)
     - Healthcheck: Executes `python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"` every 30s, 10s timeout, 3 retries, 20s startup period.
  2. **`bot` (`bingo-bot`)**:
     - Image: `bingo-app:${IMAGE_TAG:-latest}`
     - Command: `["python", "main.py", "bot"]`
     - Env: Loads `.env`
     - Volumes: `./uploads:/app/uploads`
  3. **`caddy` (`bingo-caddy`)**:
     - Image: `caddy:2-alpine`
     - Ports: `80:80`, `443:443`, `443:443/udp` (enables HTTP/3 QUIC)
     - Volumes: `./Caddyfile:/etc/caddy/Caddyfile:ro`, `caddy_data:/data`, `caddy_config:/config`
     - Dependencies: `depends_on: api: condition: service_healthy` (Caddy only routes traffic once the API passes `/health`).

---

### 1.3 Reverse Proxy & Ingress Gateway

#### A. Caddyfile Configuration (`/home/jonah/Github/bingo/Caddyfile`)
```caddy
safari.yonasgr.me {
    reverse_proxy api:8000
}
```
- Automatically obtains and renews TLS certificates via Let's Encrypt / ZeroSSL.
- Proxies all incoming HTTPS/WSS traffic to the internal `api:8000` service on the Docker bridge network.

#### B. Cloudflare Zero-Trust Tunnel (`/home/jonah/Github/bingo/cloudflared/`)
- **Config File:** `cloudflared/config.yml`
- **Credentials File:** `cloudflared/creds.json`
- **Tunnel UUID:** `c33e3ed7-51bd-41c6-b908-6cd157fdb5b8`
- **Ingress Rules:**
  - `hostname: safari.yonasgr.me` -> `service: http://api:8000`
  - Fallback: `service: http_status:404`
- **Capability:** Allows exposing the server without public inbound IP port forwarding, protected by Cloudflare DDoS & WAF protections.

---

### 1.4 Production CI/CD Pipeline (`.github/workflows/deploy.yml`)

The repository contains an automated deployment pipeline targeting AWS EC2 on push to `main` (or manual `workflow_dispatch`):

```
┌─────────────────────────────────────────────────────────────┐
│ Job 1: Test (runs-on: ubuntu-latest)                        │
│ - Python 3.11 setup                                         │
│ - Install requirements.txt                                  │
│ - Run pytest suite with mock environment                    │
└──────────────────────────┬──────────────────────────────────┘
                           │ (on test success)
┌──────────────────────────▼──────────────────────────────────┐
│ Job 2: Deploy to EC2 (environment: production)              │
│ 1. Compute image_tag = short commit SHA (12 chars)          │
│ 2. Sed inject cache buster ?v=${image_tag} in templates     │
│ 3. Setup SSH key (secrets.EC2_SSH_PRIVATE_KEY)              │
│ 4. Rsync repository files to ubuntu@${EC2_HOST}:~/bingo/    │
│ 5. Write production .env file from GitHub Secrets           │
│ 6. Run on EC2:                                              │
│    IMAGE_TAG=${tag} docker compose -f                       │
│      docker-compose.production.yml up -d --build             │
│      --remove-orphans                                       │
│ 7. Docker image prune -f                                    │
│ 8. Poll https://safari.yonasgr.me/health (up to 3 min)      │
└─────────────────────────────────────────────────────────────┘
```

---

## 2. Startup Scripts, Management CLI & Database Lifecycle

### 2.1 Main Application Entry Point (`/home/jonah/Github/bingo/main.py`)

`main.py` controls the startup mode of the backend services:

| Command | Process Topology | Description |
|:---|:---|:---|
| `python main.py` | Dual Process (`multiprocessing.Process` + Main) | Spawns FastAPI API server in a child subprocess and runs Telegram Bot (long polling) in the main process. Gracefully terminates API upon Bot exit. |
| `python main.py api` | Single Process (Uvicorn ASGI) | Runs FastAPI ASGI app on `settings.host:settings.port` (`0.0.0.0:8000`) with optional reload if `DEBUG=True`. |
| `python main.py bot` | Single Process (python-telegram-bot) | Runs Telegram bot polling handlers (`bot.setup()` + `bot.run()`). |

---

### 2.2 Shell Utilities & Operations Tooling (`/home/jonah/Github/bingo/scripts/`)

| Script | Path | Purpose & Execution Details |
|:---|:---|:---|
| `quickstart.sh` | `/home/jonah/Github/bingo/quickstart.sh` | Interactive wizard for local environment bootstrap: checks Python 3.10+, creates `.venv`, installs requirements, creates `.env` from `.env.example`, and offers an interactive menu (1. Run tests, 2. Start API, 3. Start Bot, 4. Start Docker Compose). |
| `build_assets.sh` | `/home/jonah/Github/bingo/scripts/build_assets.sh` | Runs `npx esbuild` in-place on `src/static/js/*.js` and `src/static/css/*.css` to produce minified assets during Docker builds. |
| `rebuild.sh` | `/home/jonah/Github/bingo/scripts/rebuild.sh` | Local deployment & cache-busting tool: stamps a timestamp `?v=$(date +%Y%m%d%H%M%S)` into `src/templates/*.html`, rebuilds containers via `docker compose build [api bot]`, restores clean templates via git, and restarts services. |
| `migrate_db.sh` | `/home/jonah/Github/bingo/scripts/migrate_db.sh` | Automated database transfer tool: executes `pg_dump` against `SOURCE_DB_URL` (e.g. Azure Flexible Server) and imports via `psql` into `LOCAL_URL`, followed by automated row-count parity checks across 7 tables (`players`, `wallets`, `transactions`, `game_rooms`, `cards`, `claims`, `admins`). |
| `backup_local_db.sh` | `/home/jonah/Github/bingo/scripts/backup_local_db.sh` | Cron-ready database backup tool: runs `pg_dump` into compressed `.sql.gz` files in `$HOME/bingo-db-backups/` and automatically prunes dumps older than 14 days. |
| `verify_supabase_repositories.py` | `/home/jonah/Github/bingo/scripts/verify_supabase_repositories.py` | Real integration test suite that connects to live PostgreSQL (`DATABASE_URL`) and exercises SQL DDL/DML across all repository classes (Players, Wallets, Transactions, Rooms, Cards, Payment Methods, Admins, Settings, Referrals, Claims, Draw Logs, Link Codes). |
| `verify_supabase_e2e.py` | `/home/jonah/Github/bingo/scripts/verify_supabase_e2e.py` | Real end-to-end game simulation test against PostgreSQL: simulates player creation, wallet funding, room lobby countdown, cartela selection (#17), round start, stake deduction, ball drawing sequence, winning claim verification, payout crediting, and round rotation. |

---

### 2.3 Database Schema & Incremental Migration Registry

#### A. Baseline Database Schema (`/home/jonah/Github/bingo/supabase/schema.sql`)
The PostgreSQL schema defines 15 core tables with JSONB columns for nested data (eliminating the old Firestore nested-array limitation):
1. `players` (Telegram user registry, withdrawal accounts, ban status, bot flag)
2. `game_rooms` (75-ball room state, pattern JSONB, prize pool split real/bonus, winners JSONB)
3. `cards` (5x5 grid JSONB, cartela number, owner, funding source)
4. `wallets` (3-tier ledger: `balance`, `won_balance`, `bonus_balance`, `lifetime_deposited`)
5. `transactions` (Audit log: top-ups, stakes, payouts, withdrawals, SMS receipt info)
6. `payment_methods` (Dynamic cashier payment rails: Telebirr, CBE Birr)
7. `admins` (Telegram admin users & super-admin flags)
8. `system_settings` (Singleton `global` settings: stake amounts, countdown, deposit/withdrawal bounds)
9. `bot_players` (50 seeded Ethiopian bot profiles for automated backfilling)
10. `referrals` (Referrer tracking, bonus award tracking)
11. `claims` (Win audit records with verification messages)
12. `draw_logs` (Cryptographic RNG audit trail: seed, draw sequence JSONB, final SHA-256 hash)
13. `link_codes` (Web-to-Telegram account linking OTPs)
14. `slots_settings` (Fruit Reels 3x3 slot RTP, symbol weights, paytable)
15. `slots_wallets` & `slot_spins` (Fruit Reels isolated bonus balance & spin audit trail)

#### B. Sequential Migration Files (`/home/jonah/Github/bingo/supabase/migrations/`)

| Migration File | Key Alterations & Additions |
|:---|:---|
| `20260721_bonus_withdrawal_guard.sql` | Ensures bonus balance cannot be withdrawn. |
| `20260722_enforce_two_player_minimum.sql` | Adds check constraint `min_players_to_start >= 2` to `system_settings`. |
| `20260723_add_sms_verification_to_transactions.sql` | Adds SMS receipt parsing and deduplication fields to `transactions`. |
| `20260724_add_bot_players_system.sql` | Creates `bot_players` table and `is_bot` column on `players`. |
| `20260725_add_fruit_slots.sql` | Introduces `slots_settings`, `slots_wallets`, and `slot_spins` for the 3x3 slot machine. |
| `20260726_add_bot_rotation_tracking.sql` | Adds `last_played_at` index on `bot_players` to ensure natural player rotation. |
| `20260726_prize_pool_funding_split.sql` | Adds `prize_pool_real` and `prize_pool_bonus` columns to `game_rooms`. |
| `20260726_slots_ruleset_v2.sql` | Calibrates symbol weights and paytables for Fruit Reels v2 ruleset. |
| `20260727_add_keno.sql` | Adds `keno_settings`, `keno_wallets`, `keno_rounds`, `keno_tickets` for 80-ball Keno. |
| `20260804_set_keno_bet_window_60_seconds.sql` | Updates default Keno bet window to 60 seconds. |
| `20260806_add_aviator.sql` | Adds `aviator_settings`, `aviator_rounds`, `aviator_bets` with provably-fair hash chain. |
| `20260807_aviator_dual_bets.sql` | Adds `bet_slot` (Slot 1 vs Slot 2) to `aviator_bets` for dual independent bet panels. |
| `20260810_add_keno_max_payout_and_ticket_limits.sql` | Adds `max_payout_per_ticket` (10,000 ETB) and `max_tickets_per_player` (5) to Keno. |
| `20260811_add_stop_loss_and_presets.sql` | Adds `stop_loss_enabled` and `daily_loss_limit` across Keno, Slots, and Aviator. |

*Note regarding `alembic/`:* The `alembic` directory is an empty legacy leftover with no `alembic.ini`. The active migration workflow uses idempotent SQL DDL scripts applied via `psql` or Supabase CLI (`supabase/config.toml`).

---

## 3. Exhaustive Documentation Ecosystem Catalog

All **23 Markdown documentation files** in the repository were cataloged, read, and verified for accuracy, target audience, and current status:

| File Path | Document Title | Purpose & Scope | Target Audience | Status / Notes |
|:---|:---|:---|:---|:---|
| `README.md` | Safari Games Platform | Modern root documentation portal, system architecture, game suite overview, admin overview, quick start, deployment, and doc links. | Developers, Operators | **Active** (Primary portal) |
| `API_REFERENCE.md` | API Reference - Ethio Bingo | Full REST API & WebSocket specification: endpoints for room lifecycle, cartelas, claims, health, data structures, and WebSocket events. | Developers, Integrators | **Active** (Core API spec) |
| `DEPLOYMENT.md` | Deployment Guide | Comprehensive guide for hosting on Supabase + Render, Railway, Fly.io, Google Cloud Run, plus EC2/Docker workflows. | DevOps, Sysadmins | **Active** (Note: Section 9 contains historical Azure ACI notes) |
| `ETHIO_BINGO_GUIDE.md` | Ethio Bingo - How to Play & Host | User and host guide for 75-ball and 90-ball Bingo, winning patterns, BotFather configuration, and fairness. | Players, Game Hosts | **Active** (Branded as Ethio Bingo) |
| `SAFRIC_BINGO_GUIDE.md` | Safric Bingo - How to Play & Host | Rebranded clone of Ethio Bingo player/host guide for the Safric Bingo brand name. | Players, Game Hosts | **Active** (Branded as Safric Bingo) |
| `PRODUCT.md` | Product Register & Principles | Product definition, user persona (Ethiopian Telegram mobile users), brand personality, design principles, accessibility (WCAG AA). | Product Managers, Designers | **Active** (Strategic Product Spec) |
| `DESIGN.md` | Design System: Safric Bingo | Visual design contract: "The Community Board" creative north star, OKLCH color tokens, system typography, button specs, component definitions. | Frontend Engineers, Designers | **Active** (Design System Spec) |
| `GAME_SYSTEM_ANALYSIS.md` | Bingo Game System & Random Calling Engine | Deep technical architecture analysis: deterministic cartela generator, seeded Fisher-Yates draw RNG, bonus-card win adjustment algorithm, and concurrency controls. | Architects, Security Auditors | **Active** (Engine Deep Dive) |
| `FRUIT_REELS_RTP_GUIDE.md` | Fruit Reels — RTP & Economics Guide | Mathematical model and economic guide for Fruit Reels 3x3 slot: RTP (~90.4%), wild substitution branching, shell partial match simulation, symbol weights, paytables. | Operators, Economists | **Active** (Math & Casino Economics) |
| `FRUIT_REELS_TEST_DATA_CLEANUP.md` | Cleaning Up Test Play Before Launch | Operator runbook for purging test spins (`slot_spins`), resetting admin test wallets, and verifying clean lifetime metrics before public launch. | Operators, DBAs | **Active** (Operator Runbook) |
| `MIGRATING_TO_SUPABASE.md` | Migrating to / Setting up Supabase | Migration guide detailing the move from Cloud Firestore to Supabase Postgres (reasons: Firestore daily read quotas and nested array limitations), verification scripts. | Developers, DBAs | **Active** (Architecture History & Setup) |
| `AZURE_STORAGE_SETUP.md` | Azure Storage Account & Container Setup Guide | Step-by-step Azure CLI guide for provisioning persistent Azure Blob Storage (`screenshots` container) for cashier top-up receipts. | DevOps, Cloud Engineers | **Active** (Blob Storage Setup) |
| `SECURITY_AUDIT.md` | Security Audit Report - Safric Bingo | Historical security audit report (2026-07-16) covering dependency CVE fixes, CORS origin lockdown, initData replay reduction, and rate limiting. | Security Team | **Historical Reference** (Superseded by Incident Response) |
| `INCIDENT_RESPONSE.md` | Security incident response & Google Authenticator setup | Emergency containment runbook and mandatory TOTP 2FA enrollment guide for admin panel (`/admin`) access. | Sysadmins, Operators | **Active** (Security Protocol) |
| `IMPECCABLE_AUDIT.md` | Impeccable Audit: Safric Bingo | Design system and accessibility audit (July 2026): A11y findings (ARIA labels, form linkages), DOM optimization, and tactile press states. | Frontend Engineers | **Active** (UX/A11y Audit) |
| `PROJECT_SUMMARY.md` | Ethio Bingo - Project Summary | High-level summary from the initial development phase describing the original Cloud Firestore architecture. | Historical / Archival | **Legacy Reference** (Reflects early Firestore state) |
| `CONTRIBUTING.md` | Contributing to Ethio Bingo | Contribution guide: code of conduct, bug reporting, PR workflow, PEP 8 styling, and pytest requirements. | Open Source Contributors | **Active** (Contributor Guide) |
| `aviator-bot/ReadMe.md` | Aviator Betting Bot | Submodule documentation for Node.js / Puppeteer automated betting test harness for the Aviator crash game. | Test Automation Engineers | **Active** (Submodule Documentation) |
| `slot-game/readme.md` | Fruit Reels Slots | Submodule documentation for standalone TypeScript / PixiJS Fruit Reels prototype and Jest testing harness. | Game Developers | **Active** (Submodule Documentation) |
| `backups/admin-panel-pre-rebuild/README.md` | Admin panel backup | Git commit identifier (`4abb2a329f661a6d5dbf37c611d353faca7accc2`) preserving the original admin panel code prior to redesign. | Developers | **Archival Reference** |
| `design-concepts/admin-panel/README.md` | Safric Admin Panel concepts | Documentation of 5 static HTML/CSS prototypes exploring different operator dashboard layouts. | UI/UX Designers | **Concept Documentation** |
| `design-concepts/bingo-room-selection/README.md` | Safari Bingo — የክፍል ምርጫ ንድፍ ሀሳቦች | Amharic documentation for visual prototypes exploring Bingo room selection screens. | UI/UX Designers | **Concept Documentation** |
| `design-concepts/game-selection/README.md` | Safari Games — game selection concepts | Documentation of static visual prototypes for the multi-game casino lobby. | UI/UX Designers | **Concept Documentation** |

*Note on `ARCHITECTURE.md`:* No standalone `ARCHITECTURE.md` file exists in the repository. Architectural diagrams and call flows are detailed in `README.md`, `GAME_SYSTEM_ANALYSIS.md`, and `PROJECT_SUMMARY.md`.

---

## 4. Environment Variables, Local Setup & Production Verification

### 4.1 Environment Configuration Matrix

The application's runtime configuration is defined in `src/core/config.py` using `pydantic-settings.BaseSettings`:

| Environment Variable | Type | Default | Required | Description & Production Tuning |
|:---|:---|:---|:---|:---|
| `DATABASE_URL` | String | *None* | **Yes** | Standard PostgreSQL connection URI (e.g. `postgresql://postgres.xxx:pass@aws-0-region.pooler.supabase.com:6543/postgres`). |
| `TELEGRAM_BOT_TOKEN` | String | *None* | **Yes** | Telegram Bot API token issued by `@BotFather`. |
| `TELEGRAM_BOT_USERNAME` | String | `""` | No | Bot username without `@` (e.g. `safari_bingo_bot`) for deep linking. |
| `PUBLIC_BASE_URL` | String | `None` | No | Public HTTPS base URL (e.g. `https://safari.yonasgr.me`) used for Mini App launch buttons and CORS validation. |
| `SECRET_KEY` | String | *None* | **Yes** | Cryptographic key used for signing session cookies and tokens. |
| `SUPER_ADMIN_TELEGRAM_ID` | String | `None` | No | Numeric Telegram ID of the initial Super Admin bootstrapped on first launch. |
| `ADMIN_TOTP_SECRETS` | String | `""` | **Yes (for admin login)** | Mapping of admin IDs to Base32 seeds (`ID:SEED,ID2:SEED2`) for mandatory 2FA. |
| `ADMIN_TELEGRAM_IDS` | String | `""` | No | Comma-separated list of fallback admin Telegram IDs. |
| `ADMIN_CHAT_ID` | String | `None` | No | Telegram Chat/Group ID where cashier top-up notifications and screenshots are forwarded. |
| `DB_POOL_MIN_SIZE` | Integer | `2` | No | Minimum asyncpg database connections in pool. |
| `DB_POOL_MAX_SIZE` | Integer | `30` | No | Maximum asyncpg database connections in pool (tune according to DB tier). |
| `DB_COMMAND_TIMEOUT_SECONDS` | Float | `15.0` | No | Maximum seconds before an uncompleted asyncpg query times out. |
| `DB_USE_PREPARED_STATEMENTS` | Boolean | `False` | No | Must be `False` when using transaction poolers (PgBouncer/Supabase pooler); set `True` for direct Postgres. |
| `APP_ENV` | String | `"development"` | No | Environment identifier (`development` or `production`). |
| `DEBUG` | Boolean | `False` | No | Enables FastAPI auto-reload and verbose logging. |
| `AZURE_STORAGE_CONNECTION_STRING` | String | `None` | No | Azure Blob Storage connection string for persisting payment receipt screenshots. |
| `AZURE_STORAGE_CONTAINER_NAME` | String | `"screenshots"` | No | Blob container name in Azure Storage account. |
| `HOST` | String | `"0.0.0.0"` | No | Listening IP for Uvicorn server. |
| `PORT` | Integer | `8000` | No | Listening port for Uvicorn server. |
| `GAME_STAKE_AMOUNT` | Integer | `10` | No | Default ETB stake amount per Bingo card. |
| `FREE_CREDIT_AMOUNT` | Integer | `50` | No | Welcome bonus credit granted to first-time players. |
| `MIN_PLAYERS_TO_START` | Integer | `1` | No | Minimum player count to commence a Bingo round. |
| `LOBBY_COUNTDOWN_SECONDS` | Integer | `30` | No | Seconds players have to select cartelas before round start. |
| `MIN_DEPOSIT_AMOUNT` | Integer | `50` | No | Minimum allowed top-up amount in ETB. |
| `MAX_DEPOSIT_AMOUNT` | Integer | `70000` | No | Maximum allowed top-up amount in ETB. |
| `MIN_WITHDRAWAL_AMOUNT` | Integer | `200` | No | Minimum allowed withdrawal payout in ETB. |
| `MAX_WITHDRAWAL_AMOUNT` | Integer | `10000` | No | Maximum allowed withdrawal payout in ETB. |

---

### 4.2 Step-by-Step Local Development Setup

```bash
# 1. Clone repository
git clone https://github.com/YonasGr/bingo.git
cd bingo

# 2. Set up Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 4. Create environment file from template
cp .env.example .env
# Edit .env and supply your TELEGRAM_BOT_TOKEN, DATABASE_URL, and SECRET_KEY

# 5. Apply PostgreSQL Schema
psql "$DATABASE_URL" -f supabase/schema.sql

# 6. Apply all incremental migrations
for file in supabase/migrations/*.sql; do
    psql "$DATABASE_URL" -f "$file"
done

# 7. Verify live database connection & services
python scripts/verify_supabase_repositories.py
python scripts/verify_supabase_e2e.py

# 8. Start full development stack (Bot + FastAPI API)
python main.py
```

---

### 4.3 Production Deployment Steps (Docker & Caddy on AWS EC2)

```bash
# 1. SSH into the EC2 host
ssh -i ~/.ssh/your-ec2-key.pem ubuntu@your-ec2-ip

# 2. Clone repository & prepare directories
git clone https://github.com/YonasGr/bingo.git ~/bingo
cd ~/bingo
mkdir -p uploads

# 3. Configure production .env
cp .env.example .env
# Set DATABASE_URL, TELEGRAM_BOT_TOKEN, PUBLIC_BASE_URL=https://safari.yonasgr.me,
# SECRET_KEY, ADMIN_TOTP_SECRETS, and AZURE_STORAGE_CONNECTION_STRING

# 4. Verify Caddyfile domain mapping
cat Caddyfile
# safari.yonasgr.me { reverse_proxy api:8000 }

# 5. Build and launch production containers in detached mode
docker compose -f docker-compose.production.yml up -d --build --remove-orphans

# 6. Verify health and container logs
docker compose -f docker-compose.production.yml ps
curl -I https://safari.yonasgr.me/health
docker compose -f docker-compose.production.yml logs -f --tail=50
```

---

### 4.4 Automated Testing & Quality Verification

```bash
# 1. Run full unit & integration test suite (21 test suites, 170 tests)
pytest -v

# 2. Run test coverage analysis
pytest --cov=src --cov-report=term-missing

# 3. Run slot engine tests in slot-game submodule
cd slot-game && npm test && cd ..
```

---

## 5. Summary of Identified Discrepancies & Recommendations

| Item | Current Repo State | Recommended Alignment for Root README & Docs |
|:---|:---|:---|
| **Deployment Target** | `.github/workflows/deploy.yml` and `docker-compose.production.yml` target **AWS EC2 + Caddy**, but `DEPLOYMENT.md` (Section 9) still details **Azure Container Instances (ACI)**. | Clarify in root README that primary CI/CD deploys to AWS EC2 via Docker Compose + Caddy, while Render/Railway/Fly.io/Azure are alternative options. |
| **Setup Script References** | `quickstart.sh` comments and checks still check for `FIREBASE_PROJECT_ID` despite the core codebase fully migrated to PostgreSQL/Supabase. | Update `quickstart.sh` or document the PostgreSQL/Supabase prerequisite in root README. |
| **Doc Brand Naming** | `ETHIO_BINGO_GUIDE.md` vs `SAFRIC_BINGO_GUIDE.md` coexist with different names for the same game. | Unify references under Safari Games / Safric Bingo in the documentation index. |
| **Architecture Doc** | `ARCHITECTURE.md` is cited in some requirement specs but does not exist as a standalone file. | Point architecture links in `README.md` to the embedded Mermaid diagrams and `GAME_SYSTEM_ANALYSIS.md`. |
| **Environment Examples** | `env.example` contains `CLOUDFLARE_TUNNEL_TOKEN`, whereas `.env.example` does not. | Ensure `.env.example` remains the primary documented template and reference `cloudflared/` for tunnel users. |
