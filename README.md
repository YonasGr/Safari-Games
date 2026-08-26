<div align="center">

# Safari Games

**A server-authoritative, real-time gaming platform for Telegram Mini Apps and the web.**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%2B-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Telegram](https://img.shields.io/badge/Telegram-Mini%20App-26A5E4?style=flat-square&logo=telegram&logoColor=white)](https://core.telegram.org/bots/webapps)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?style=flat-square&logo=docker&logoColor=white)](https://www.docker.com/)
[![License](https://img.shields.io/badge/License-MIT-F7B93E?style=flat-square)](LICENSE)

[Overview](#overview) · [Quick start](#quick-start) · [Architecture](#architecture) · [Games](#games) · [Development](#development) · [Documentation](#documentation)

</div>

---

## Overview

Safari Games brings four server-authoritative games, a Telegram bot, a web/TMA client suite, and an operator console into one FastAPI application. Gameplay, wallet updates, game outcomes, and payouts are decided on the server; the client renders state and sends player actions.

| Area | What it provides |
| --- | --- |
| 🎮 **Games** | Multiplayer bingo, Fruit Reels slots, Aviator crash, and Keno lottery |
| ⚡ **Real time** | WebSocket-driven bingo and Aviator rounds alongside REST APIs |
| 💳 **Wallets** | Real, winnings, and bonus balances with transaction history |
| 🤖 **Telegram** | Bot commands, Mini App entry point, account linking, and operator alerts |
| 🛠️ **Operations** | Admin dashboard for players, game settings, payment review, and reporting |

> [!IMPORTANT]
> This repository contains gaming and payment workflows. Configure secrets only through your deployment environment, review local regulations before operating a real-money service, and never commit a populated `.env` file.

## Games

| Game | Experience | Server-side mechanics |
| --- | --- | --- |
| **Ethio Bingo** | 75-ball multiplayer bingo | Deterministic cartelas, live room lifecycle, pattern verification, and WebSocket broadcasts |
| **Fruit Reels** | 3×3 video slot | Weighted symbol selection, five paylines, wallet debits, and payout evaluation |
| **Aviator** | Live crash multiplier | Commit–reveal fairness data, dual bets, timed ticks, and automatic cash-out |
| **Keno Master** | Global 80-number lottery | Synchronized rounds, number selection, server draw, and ticket settlement |

### Aviator fairness at a glance

Before an Aviator round, the server publishes a hash of its secret seed. After the round, it reveals the seed so the client can verify the commitment and reproduce the round value.

$$
\mathrm{commitment} = \operatorname{SHA256}(\mathrm{server\_seed})
$$

$$
r = \frac{\operatorname{int}(\mathrm{HMAC\text{-}SHA256}(\mathrm{server\_seed},\ \mathrm{round\_id})[0:13],\ 16)}{2^{52}}
$$

The verification endpoint is `GET /api/aviator/round/{round_id}/verify`. See the [API reference](API_REFERENCE.md) for the contract and the implementation in [`src/services/aviator_service.py`](src/services/aviator_service.py).

## Architecture

```mermaid
flowchart LR
    player["Player<br/>Telegram Mini App or web"] -->|HTTPS / WSS| api["FastAPI application<br/>REST API · WebSockets · templates"]
    admin["Operator"] -->|HTTPS| api
    telegram["Telegram Bot API"] <--> bot["Telegram bot worker"]
    bot <--> api
    api <--> db[("PostgreSQL")]
    api --> storage["Azure Blob Storage<br/>optional receipt storage"]
```

The application is organized so that HTTP handlers stay thin, services own business rules, and repositories own database access:

```text
src/
├── api/           FastAPI routes, dependencies, and WebSocket handlers
├── bot/           Telegram bot commands and notifications
├── core/          Configuration, authentication, and database setup
├── models/        Pydantic schemas and domain models
├── repositories/  PostgreSQL persistence layer
├── services/      Game engines, wallets, and business workflows
├── static/        Browser assets
├── templates/     Jinja templates
└── tests/         Unit and integration tests
```

## Quick start

### Prerequisites

- Python 3.11 or later
- PostgreSQL 16 or later (or a compatible hosted PostgreSQL provider)
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- Node.js 20 or later only when rebuilding browser assets

### Run locally

```bash
git clone https://github.com/YonasGr/bingo.git
cd bingo

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
# Edit .env: at minimum set TELEGRAM_BOT_TOKEN, DATABASE_URL, and SECRET_KEY.
```

Apply the database baseline and migrations to an empty database:

```bash
psql "$DATABASE_URL" -f supabase/schema.sql
for migration in supabase/migrations/*.sql; do
  psql "$DATABASE_URL" -f "$migration"
done
```

Start the API and bot together:

```bash
python main.py
```

For a single process, pass `api` or `bot`:

```bash
python main.py api
python main.py bot
```

The API is available at `http://localhost:8000`; use `GET /health` for a health check.

### Run with Docker

Docker Compose expects a configured `.env` and uses the external database identified by `DATABASE_URL`.

```bash
cp .env.example .env
# Configure .env first.
docker compose up --build
```

For the production stack (API, bot, and Caddy), use:

```bash
docker compose -f docker-compose.production.yml up -d --build --remove-orphans
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for hosting, TLS, and operational guidance.

## Configuration

Use [`.env.example`](.env.example) as the canonical configuration template. Do not copy credentials into documentation or source control.

| Variable | Required | Purpose |
| --- | :---: | --- |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot authentication |
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `SECRET_KEY` | Yes | Application signing secret |
| `PUBLIC_BASE_URL` | Recommended | Public HTTPS URL used in Mini App links |
| `ADMIN_TOTP_SECRETS` | Production | Per-admin TOTP seeds; admin authentication fails closed when unset |
| `AZURE_STORAGE_CONNECTION_STRING` | No | Optional receipt screenshot storage |

Additional database pool, gameplay, cashier, and bot settings are documented inline in [`.env.example`](.env.example).

## Development

### Quality checks

```bash
# Python tests
pytest -v

# Coverage report
pytest --cov=src --cov-report=term-missing

# Style and type checks
black --check src
flake8 src
mypy src

# Build browser assets
npm install
npm run build:assets
```

### Database verification

The repository includes scripts for exercising repositories and an end-to-end game flow against a PostgreSQL database:

```bash
python scripts/verify_supabase_repositories.py
python scripts/verify_supabase_e2e.py
```

Use a dedicated test database for any command that writes data. The standalone slot prototype has its own test command in [`slot-game/`](slot-game/).

## Documentation

| Topic | Guide |
| --- | --- |
| HTTP and WebSocket endpoints | [API Reference](API_REFERENCE.md) |
| Deployment and operations | [Deployment guide](DEPLOYMENT.md) |
| Security practices and incident response | [Security audit](SECURITY_AUDIT.md) · [Incident response](INCIDENT_RESPONSE.md) |
| PostgreSQL and Supabase setup | [Migration guide](MIGRATING_TO_SUPABASE.md) |
| Receipt storage | [Azure Storage setup](AZURE_STORAGE_SETUP.md) |
| Bingo rules and implementation | [Ethio Bingo guide](ETHIO_BINGO_GUIDE.md) · [Game system analysis](GAME_SYSTEM_ANALYSIS.md) |
| Fruit Reels economics | [RTP guide](FRUIT_REELS_RTP_GUIDE.md) |
| Product and design direction | [Product brief](PRODUCT.md) · [Design system](DESIGN.md) |
| Contributing | [Contributing guide](CONTRIBUTING.md) |

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md), keep API routes focused on transport concerns, place business logic in `src/services/`, and add tests for behavioral changes.

## License

Distributed under the [MIT License](LICENSE).
