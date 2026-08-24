# Project: Safari Games Platform Documentation Portal & README Rewrite

## Architecture
The repository hosts a high-concurrency multi-game gaming and betting platform built for Telegram Mini Apps and Web clients.
- **Backend**: FastAPI (Python 3.11), Uvicorn ASGI server, `python-telegram-bot` 20.x, `asyncpg` async PostgreSQL connection pool (Supabase / Azure / AWS RDS).
- **Core Games**:
  1. *Ethio Bingo*: 75-ball multiplayer Bingo across 3 concurrent tracks (`real_10`, `real_50`, `bonus`), deterministic 5x5 cartela generation, 30s lobby timer, real-time ball caller, auto-daub & server auto-claim fallback, proportional real/bonus prize pool splitting.
  2. *Fruit Reels Slots*: 3x3 reel matrix, 5 paylines, 8 nautical/treasure symbols, Wilds (45x jackpot), partial shell matches, 30k-trial simulation RTP engine, presets (`standard`, `conservative`, `high_margin`), 24h loss-limit guard.
  3. *Aviator Crash Game*: Provably-fair SHA256/HMAC commit-reveal RNG, live multiplier curve ($m = e^{0.15 \cdot t}$) broadcast over `/ws/aviator` every 100ms, dual betting panels (`bet_slot` 1 & 2), server-side auto-cashout.
  4. *Keno Master*: 80-number board, 20 drawn balls, deterministic 106s wall-clock cycle, CSPRNG server-side draw, exact hypergeometric RTP calculation.
- **Bot Engine**: 50 pre-seeded Ethiopian bot players in `bot_players` rotating via least-recently-played; companion Puppeteer bot in `aviator-bot/`.
- **Frontend & Admin**: 6 HTML5/vanilla JS applications served via FastAPI Jinja2 templates (`/app`, `/bingo`, `/slots`, `/aviator`, `/keno`, `/admin`), Telegram WebApp `initData` HMAC-SHA256 authentication, RFC 6238 TOTP 2FA admin panel with cashier approval workflows, deposit screenshot verification, and game parameter controls.
- **DevOps & Ingress**: Multi-stage `Dockerfile` (Node 20 esbuild + Python 3.11 runtime), Docker Compose (local & production), Caddy 2 reverse proxy with automatic Let's Encrypt SSL (`safari.yonasgr.me`), Cloudflare Tunnel (`cloudflared/`), and GitHub Actions CI/CD to AWS EC2.

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| F1 | Repository Overview & Platform Summary | High-level summary of Safari Games platform, capabilities, and tech stack | M1 | Survey / ORIGINAL_REQUEST R1 |
| F2 | System Architecture & Service Topology | Visual Mermaid diagram showing Client -> Caddy/Cloudflare -> FastAPI -> Bots/PostgreSQL/Storage | M1 | Survey / ORIGINAL_REQUEST R2 |
| F3 | Game & Bot Real-Time Data Flow | Visual Mermaid diagram showing WebSockets, game loops, event protocols, and auto-cashout | M1 | Survey / ORIGINAL_REQUEST R2 |
| F4 | Game Engines Deep-Dive Matrix | Feature & math matrix covering Bingo (75-ball), Fruit Reels (3x3 slots), Aviator (crash), Keno (80-ball) | M1 | Survey / ORIGINAL_REQUEST R1, R3 |
| F5 | Security & Identity Architecture | Documentation of Telegram HMAC-SHA256 `initData`, TOTP 2FA admin authentication, dual-wallet ledger | M1 | Survey / ORIGINAL_REQUEST R1, R3 |
| F6 | Frontend & Admin Operations Suite | Overview of 6 HTML5 apps, Telegram Mini App hub, cashier workflows, and live economy charts | M1 | Survey / ORIGINAL_REQUEST R1, R3 |
| F7 | Verified Documentation Index | Curated links to all 23 verified Markdown guides with exact paths, titles, and descriptions | M1 | Survey / ORIGINAL_REQUEST R3 |
| F8 | Local Development & Setup Guide | Step-by-step instructions for Python venv, dependencies, .env setup, and running main.py | M1 | Survey / ORIGINAL_REQUEST R4 |
| F9 | Docker, Caddy & Cloudflare Deployment | Multi-stage Docker build, docker-compose.production.yml, Caddy automatic SSL, and tunnel config | M1 | Survey / ORIGINAL_REQUEST R4 |
| F10 | Database Migrations & Tooling CLI | Instructions for PostgreSQL setup, 14 SQL migrations, asset minification, and database backup scripts | M1 | Survey / ORIGINAL_REQUEST R4 |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Root README.md Modern Portal Rewrite | Implement complete, modern, polished README.md fulfilling all requirements F1-F10 | Survey completed | IN_PROGRESS |

## Interface Contracts
### Documentation Structure Contract
- Badges: GitHub CI/CD, Python 3.11, FastAPI v4.0.0, Docker, Caddy SSL, License.
- Table of Contents with jump links.
- Mermaid Diagrams: Valid flowchart and sequence/dataflow syntax.
- Code blocks: Explicit language tags (`bash`, `python`, `yaml`, `sql`, `json`).
- Relative link targets: Must strictly point to existing files in the repository.

## Code Layout
- Target File: `/home/jonah/Github/bingo/README.md` (Owned exclusively by Worker)
- Reference Docs:
  - `API_REFERENCE.md`, `DEPLOYMENT.md`, `ETHIO_BINGO_GUIDE.md`, `SAFRIC_BINGO_GUIDE.md`
  - `PRODUCT.md`, `DESIGN.md`, `GAME_SYSTEM_ANALYSIS.md`, `FRUIT_REELS_RTP_GUIDE.md`
  - `FRUIT_REELS_TEST_DATA_CLEANUP.md`, `MIGRATING_TO_SUPABASE.md`, `AZURE_STORAGE_SETUP.md`
  - `SECURITY_AUDIT.md`, `INCIDENT_RESPONSE.md`, `IMPECCABLE_AUDIT.md`, `PROJECT_SUMMARY.md`, `CONTRIBUTING.md`
  - `aviator-bot/ReadMe.md`, `slot-game/readme.md`
