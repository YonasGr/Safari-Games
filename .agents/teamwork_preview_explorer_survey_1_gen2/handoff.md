# Handoff Report — Explorer 1 (Survey Gen2)

**Author**: Explorer 1 (`teamwork_preview_explorer_survey_1_gen2`)  
**Working Directory**: `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/`  
**Date**: 2026-08-24  
**Milestone**: Codebase Survey / Backend & Game Systems Exploration  

---

## 1. Observation

Direct observations and evidence from the codebase:

- **Root Entrypoint & Frameworks (`main.py:1-82`)**:
  - `main.py` serves as the root process manager. Line 39-44 defines `run_api()` using `uvicorn.run("src.api.main:app", host=settings.host, port=settings.port)`. Line 29-35 defines `run_bot()` invoking `src.bot.telegram_bot.bot.setup()` and `bot.run()`. Lines 59-67 spawn both in multiprocessing if no arguments are passed.
- **FastAPI Core & Background Tasks (`src/api/main.py:1-441`)**:
  - Line 98 declares `app = FastAPI(title="Safric Bingo API", version="4.0.0", lifespan=lifespan)`.
  - Lines 52-69 (`lifespan`) call `init_db()`, `resume_active_room_if_needed()`, and launch `asyncio.create_task(aviator_round_task())`.
  - Background task `lobby_countdown_task` (lines 218-274) manages the 30-second lobby countdown and calls `charge_and_start`.
  - Background task `auto_draw_task` (lines 275-387) draws numbers every `draw_interval` seconds, runs server-side auto-claim checks with winner tie-break logic, and announces winners.
  - Background task `aviator_round_task` (lines 392-435) drives the continuous Aviator round lifecycle with 0.1-second tick broadcasts.
- **WebSockets & Real-Time Management (`src/api/dependencies.py:33-62`, `src/api/routers/bingo.py:349-373`, `src/api/routers/aviator.py:259-269`)**:
  - `ConnectionManager` manages room-keyed WebSocket connections (`manager.broadcast`).
  - `/ws/{room_id}` authenticates Telegram `initData` via `Sec-WebSocket-Protocol: tg.<base64>`.
  - `/ws/aviator` broadcasts live multiplier ticks, round starts, bet placements, auto-cashouts, and crashes.
- **Game Engine 1: Ethio Bingo (`src/services/game_service.py:16-70, 218-370`, `src/services/room_service.py:1-712`)**:
  - `CardGenerator.generate_cartela_card(cartela_number)` generates deterministic 5×5 cartelas using `random.Random(f"cartela-{cartela_number}")`. Center cell `[2][2]` is the free cell with null value.
  - 3 concurrent tracks supported: `real_10` (10 ETB), `real_50` (50 ETB), and `bonus` (10 ETB bonus balance).
  - Payout split (`RoomService.claim_win` lines 615-625) proportionally divides payouts into real vs. bonus based on `prize_pool_real` vs. `prize_pool_bonus`.
- **Game Engine 2: Fruit Reels Slots (`src/services/slots_service.py:1-425`, `src/models/schemas.py:427-508`)**:
  - 3×3 grid, 5 paylines (`SLOT_PAYLINES`). 8 nautical/treasure symbols (`SLOT_SYMBOLS`). Wild symbol `wheel` (3 wilds pay 45x jackpot). Partial match symbol `shell` (pays 1, 2, or 3 in a row).
  - RNG draw: `_draw_grid` with `symbol_weights`. `estimate_rtp()` simulates 30,000 trials to compute exact RTP. Presets: `standard`, `conservative`, `high_margin`. Daily stop-loss protection.
- **Game Engine 3: Aviator Crash Game (`src/services/aviator_service.py:1-317`, `src/models/schemas.py:703-784`)**:
  - Provably fair RNG: `secrets.token_hex(32)` generates `server_seed`. `HMAC-SHA256(server_seed, round_id)` computes uniform 52-bit float $r$. Crash point: $\text{max}(1.00, \text{min}(\text{round}((1 - \text{edge}) / (1 - r), 2), \text{max\_cap}))$. `server_seed_hash` is published during waiting; seed revealed after crash.
  - Dual bets supported (`bet_slot` 1 and 2). Auto-cashout processed server-side every 0.1s tick.
- **Game Engine 4: Keno Master (`src/services/keno_service.py:1-492`, `src/models/schemas.py:557-690`)**:
  - 80 numbers, 20 drawn per round. Deterministic time-based round ID: `floor(now_ms / cycle_ms)`. CSPRNG server-side draw upon betting window closure. Exact hypergeometric distribution RTP calculation.
- **Bot Systems (`src/services/bot_service.py:1-110`, `src/repositories/bot_repository.py:1-133`, `aviator-bot/index.js:1-204`)**:
  - 50 pre-seeded Ethiopian bot players in `bot_players` table. Least-recently-played rotation order.
  - Standalone Puppeteer bot in `aviator-bot/` with Conservative, Moderate, Aggressive, and Martingale strategies.
- **Database & Storage Layer (`src/core/db.py:1-116`, `supabase/schema.sql:1-352`, `supabase/migrations/*`)**:
  - Direct `asyncpg` connection pool (2 to 30 connections), custom JSON/JSONB codecs. 14 SQL migration scripts.
  - Azure Blob Storage (`src/services/screenshot_storage.py`) with local fallback (`uploads/deposits/`).
- **Deployment & Configurations (`Dockerfile:1-44`, `docker-compose.production.yml:1-71`, `Caddyfile:1-4`, `cloudflared/config.yml:1-8`, `.env.example:1-120`)**:
  - Docker multi-stage build (Node asset minification + Python runtime).
  - Production topology: `api:8000`, `bot`, `caddy:80/443`, Cloudflare tunnel `safari.yonasgr.me`.

---

## 2. Logic Chain

1. **System Entry & Execution Flow**:
   - `main.py` routes CLI arguments to `run_api()` or `run_bot()`. In production (`docker-compose.production.yml`), the `api` container runs `python main.py api` on port 8000 and the `bot` container runs `python main.py bot`.
2. **Game Loops & State Management**:
   - For Bingo: `RoomService` maintains atomic transitions between `waiting`, `running`, and `ended`. The lobby timer (`lobby_countdown_task`) charges stakes atomically, and `auto_draw_task` streams ball numbers via `manager.broadcast(room_id, ...)` over `/ws/{room_id}`.
   - For Aviator: `aviator_round_task` runs a continuous loop over `/ws/aviator`, computing exponential growth and evaluating auto-cashouts every 100ms.
   - For Slots: `SlotsService.spin` processes individual spin bets atomically (debits real/bonus wallet, draws grid, evaluates 5 paylines, credits payouts).
   - For Keno: Rounds are synchronized to global wall-clock intervals, with server-side CSPRNG draws executed as betting closes.
3. **Financial Security & Anti-Laundering**:
   - The platform strictly enforces a separation between real withdrawable balances (`won_balance` within `wallets.balance`) and promotional credits (`wallets.bonus_balance`, `slots_wallets.bonus_balance`, `keno_wallets.bonus_balance`).
   - Payout calculations for Bingo and Slots scale real vs. bonus winnings in exact proportion to the stake funding mix, guaranteeing that promotional bonuses cannot be converted into withdrawable real money without legitimate gameplay.
4. **Verification & Access Control**:
   - Player identity is verified on every money and gameplay endpoint using HMAC-SHA256 validated Telegram `initData`.
   - Admin access is restricted via RFC 6238 TOTP 2FA, signed 15-minute cookies (`admin_session`), and super-admin privilege checks.

---

## 3. Caveats

- **No Caveats**: All backend components, game engines, bot architectures, repositories, database migrations, configuration files, and deployment descriptors were directly inspected in the repository.

---

## 4. Conclusion

The Safric platform is a multi-game casino architecture featuring four active games (Ethio Bingo, Fruit Reels Slots, Aviator Crash, Keno Master), dual Telegram/Web access, provably-fair cryptography, automated bot simulation, asynchronous PostgreSQL persistence via `asyncpg`, and Docker/Caddy/Cloudflare deployment infrastructure.

Detailed technical analysis, data model schemas, API endpoints, game mathematics, and environment matrices have been compiled in `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_1_gen2/analysis.md`.

---

## 5. Verification Method

To independently verify these findings:

1. **Verify Python test suite execution**:
   ```bash
   pytest
   ```
2. **Inspect Core Game Engine Services**:
   - `src/services/game_service.py` (Cartela generator, draw engine, pattern verifier)
   - `src/services/room_service.py` (Bingo room lifecycle, tracks, proportional prize funding)
   - `src/services/slots_service.py` (Slots paylines, RTP simulation, symbol weights)
   - `src/services/aviator_service.py` (Aviator HMAC-SHA256 provably fair algorithm, dual bets)
   - `src/services/keno_service.py` (Keno hypergeometric RTP, CSPRNG draw)
3. **Inspect Database Migrations & Schemas**:
   - `supabase/schema.sql`
   - `supabase/migrations/`
4. **Inspect Infrastructure & Deployment Configs**:
   - `Dockerfile`
   - `docker-compose.production.yml`
   - `Caddyfile`
   - `cloudflared/config.yml`
   - `.env.example`
