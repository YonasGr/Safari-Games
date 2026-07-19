# 🎉 Ethio Bingo

A real-time multiplayer Bingo game built as a **Telegram Mini App**, with
75-ball and 90-ball variants, server-verified claims, and an auditable
random number generator. All game state lives in **Cloud Firestore** -
there's no database server to install, so setup is: get a Firebase
project, get a Telegram bot token, set a few environment variables, run.

![Python](https://img.shields.io/badge/python-3.11+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-green.svg)
![Firestore](https://img.shields.io/badge/database-Cloud%20Firestore-orange.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

**New to this repo?** Start here, then:
- [ETHIO_BINGO_GUIDE.md](ETHIO_BINGO_GUIDE.md) - how to play/host a game
  once the bot is running
- [DEPLOYMENT.md](DEPLOYMENT.md) - Firebase setup + deploying to
  Render/Railway/Fly.io/Cloud Run
- [API_REFERENCE.md](API_REFERENCE.md) - REST + WebSocket API reference
- [CONTRIBUTING.md](CONTRIBUTING.md) - contribution guidelines

## Contents

- [How it works](#how-it-works)
- [Project layout](#project-layout)
- [Prerequisites](#prerequisites)
- [Setup](#setup)
  - [1. Get a Telegram bot token](#1-get-a-telegram-bot-token)
  - [2. Create a Firebase project + Firestore](#2-create-a-firebase-project--firestore)
  - [3. Configure environment variables](#3-configure-environment-variables)
  - [4. Install and run](#4-install-and-run)
- [Running with Docker](#running-with-docker)
- [Testing](#testing)
- [Deploying](#deploying)
- [Troubleshooting](#troubleshooting)

## How it works

- **Telegram bot** (`src/bot`) handles chat commands (`/start`, `/play`,
  `/create`, `/join`) and hands off to a **Mini App** - a small web app
  Telegram renders inside the chat.
- **FastAPI backend** (`src/api`) serves that Mini App, a REST API for
  room/card/claim management, and a WebSocket endpoint that broadcasts
  live game events (numbers drawn, players joining, claim results).
- **Game logic** (`src/services/game_service.py`) is pure, dependency-free
  Python: card generation, the seeded RNG draw engine, and pattern
  verification. It's unit-tested with no external services required.
- **Room lifecycle** (`src/services/room_service.py`) ties the game logic
  to persistence: create a room, join it, start it, draw numbers, verify
  claims.
- **Persistence** (`src/repositories`) is Cloud Firestore, accessed only
  through this layer - nothing else in the codebase imports Firestore
  directly, so the game logic and room lifecycle can be tested without any
  cloud credentials (see [Testing](#testing)).

```
Telegram chat  ──►  Bot commands  ──┐
                                     ├──►  FastAPI (REST + WebSocket)
Telegram Mini App (browser) ────────┘            │
                                                   ▼
                                          RoomService (game rules)
                                                   │
                                                   ▼
                                   Repositories  ──►  Cloud Firestore
```

## Project layout

```
src/
├── api/main.py            FastAPI app: REST endpoints, WebSocket broadcast
├── bot/telegram_bot.py    Telegram bot commands and Mini App launch links
├── core/
│   ├── config.py          Environment-variable settings
│   └── firebase.py        Firestore client bootstrap (credentials handling)
├── models/schemas.py      Pydantic data models (Player, GameRoom, Card, ...)
├── repositories/          Firestore read/write layer, one class per collection
├── services/
│   ├── game_service.py    Card generation, RNG draw engine, pattern rules
│   └── room_service.py    Room lifecycle: create/join/start/draw/claim
├── static/                Mini App frontend (CSS/JS)
├── templates/index.html   Mini App HTML shell
└── tests/                 Unit tests
```

## Prerequisites

- Python 3.11+
- A [Telegram bot token](https://t.me/botfather)
- A [Firebase](https://console.firebase.google.com/) project with
  Firestore enabled (free tier is enough to develop and test)
- (Optional) Docker, if you'd rather not manage a local virtualenv

## Setup

### 1. Get a Telegram bot token

Message [@BotFather](https://t.me/botfather), send `/newbot`, and follow
the prompts. Save the token it gives you, and note the bot's `@username`
too (shown right under its name in BotFather, and in the URL of its
chat, `t.me/<username>`) - you'll need both.

### 2. Create a Firebase project + Firestore

1. In the [Firebase console](https://console.firebase.google.com/), click
   **Add project** (an existing Google Cloud project works too).
2. Open **Build -> Firestore Database -> Create database** (production
   mode, any region).
3. Open **Project settings -> Service accounts -> Generate new private
   key**. This downloads a JSON key file - keep it out of version control.
4. Note your **Project ID** from **Project settings -> General**.

Full details, including hosting-platform-specific credential handling,
are in [DEPLOYMENT.md](DEPLOYMENT.md#1-one-time-firebase-setup).

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env`:

```env
TELEGRAM_BOT_TOKEN=123456789:AAExampleTokenValue
TELEGRAM_BOT_USERNAME=your_bot_username_without_the_at_sign
PUBLIC_BASE_URL=http://localhost:8000        # or your ngrok/deployed URL

FIREBASE_PROJECT_ID=your-firebase-project-id
FIREBASE_CREDENTIALS_FILE=./firebase-service-account.json

SECRET_KEY=any-random-string-for-local-dev
```

Place the downloaded service-account JSON at
`./firebase-service-account.json` (already covered by `.gitignore`).

> On a hosting platform where uploading a file is inconvenient, set
> `FIREBASE_CREDENTIALS_BASE64` instead (see `.env.example` for how to
> generate it) and leave `FIREBASE_CREDENTIALS_FILE` unset.

### 4. Install and run

The included script automates the steps below (venv, install, run/test):
```bash
./quickstart.sh
```

Or manually:
```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Run both the bot and API together:
python main.py

# ...or run them separately (useful for logs / restarting independently):
python main.py api     # FastAPI on http://localhost:8000
python main.py bot     # Telegram bot (long-polling)
```

Once the API is running, visit `http://localhost:8000/docs` for
interactive Swagger docs, or `http://localhost:8000/health` for a quick
liveness check.

**Testing the Mini App locally:** Telegram requires an HTTPS URL for Mini
Apps, so for local testing tunnel your API with something like
[ngrok](https://ngrok.com/) (`ngrok http 8000`) and set `PUBLIC_BASE_URL`
to the `https://*.ngrok.io` URL it gives you before starting the bot.

## Running with Docker

```bash
cp .env.example .env   # fill in real values first
docker compose up --build
```

This starts two containers - the API and the bot - both talking to your
real Cloud Firestore project (there are no local database containers to
manage). See `docker-compose.yml` for details.

## Testing

```bash
pytest -v            # all tests
pytest --cov=src     # with coverage
```

- `src/tests/test_game_service.py` tests the pure game logic (card
  generation, RNG, pattern verification) - no I/O, no credentials needed.
- `src/tests/test_room_service.py` tests the full room lifecycle (create
  → join → start → draw → claim) against **in-memory fake repositories**,
  so it also runs with no Firestore project or credentials required.

If you want integration tests against real Firestore behavior, install
the [Firestore emulator](https://firebase.google.com/docs/emulator-suite)
(`firebase emulators:start --only firestore`) and point
`FIRESTORE_EMULATOR_HOST=localhost:8080` at it before running your tests -
the `google-cloud-firestore` client picks that variable up automatically.

## Deploying

See [DEPLOYMENT.md](DEPLOYMENT.md) for the full guide, covering:
- One-time Firebase/Firestore setup
- Render, Railway, Fly.io, and Google Cloud Run walkthroughs
- Long-polling vs. webhook bot deployment
- Scaling notes and cost expectations

## Troubleshooting

- **`DefaultCredentialsError` on startup** - `FIREBASE_PROJECT_ID` or your
  credentials variable (`FIREBASE_CREDENTIALS_FILE` /
  `FIREBASE_CREDENTIALS_BASE64`) is missing or wrong. The app fails fast
  on startup so this is easy to spot in the logs.
- **Mini App button does nothing** - `PUBLIC_BASE_URL` must be a real,
  reachable HTTPS URL (Telegram Mini Apps refuse plain `http://`, except
  when testing via `t.me` deep links in some clients - use ngrok locally).
- **`/join` says room not found** - the API and bot must point at the
  *same* `FIREBASE_PROJECT_ID`.
- More gameplay/hosting troubleshooting: see
  [ETHIO_BINGO_GUIDE.md](ETHIO_BINGO_GUIDE.md#-troubleshooting).

## License

MIT License - see [LICENSE](LICENSE).
