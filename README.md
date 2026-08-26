<div align="center">

# 🦁 Safari Games Platform
### *High-Concurrency Real-Time Multiplayer Gaming, Telegram Mini Apps & Social Casino Suite*

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-4.0.0-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Telegram Bot API](https://img.shields.io/badge/Telegram_Bot_API-v20.x%20%2F%20v21.x-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white)](https://core.telegram.org/bots)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%7C%20asyncpg-336791?style=for-the-badge&logo=postgresql&logoColor=white)](https://supabase.com)
[![Caddy SSL](https://img.shields.io/badge/Caddy_2-Auto--HTTPS%20%2F%20HTTP%2F3-22B573?style=for-the-badge&logo=caddy&logoColor=white)](https://caddyserver.com)
[![Docker](https://img.shields.io/badge/Docker-Multi--Stage%20Build-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://docker.com)
[![Tests](https://img.shields.io/badge/Tests-170%20Passed%20%28100%25%29-4c1?style=for-the-badge&logo=pytest&logoColor=white)](#-testing--quality-assurance)
[![License](https://img.shields.io/badge/License-MIT-F7B93E?style=for-the-badge)](LICENSE)

<p align="center">
  <a href="#-platform-overview">Overview</a> •
  <a href="#-core-game-engines--mechanics-matrix">Game Engines</a> •
  <a href="#-visual-architecture--system-topology">Architecture</a> •
  <a href="#-real-time-event--data-flows">Event Flows</a> •
  <a href="#-security-identity--anti-laundering-governance">Security & Governance</a> •
  <a href="#-frontend-applications--admin-operations-suite">Frontends & Admin</a> •
  <a href="#-complete-documentation-index">Documentation Hub</a> •
  <a href="#-deployment--environment-setup-guide">Deployment Guide</a>
</p>

---

</div>

## 📌 Platform Overview

**Safari Games** (operating *Ethio Bingo*, *Fruit Reels*, *Aviator Crash*, and *Keno Master*) is an enterprise-grade, high-concurrency gaming and social casino ecosystem engineered for **Telegram Mini Apps (TMA)** and modern web browsers. Tailored for the high-growth Ethiopian mobile gaming market, the platform delivers high-frequency multiplayer room games, physics-driven crash multiplier curves, video slots, and synchronized global lotteries backed by an immutable multi-tier financial ledger.

### Architectural Highlights & Platform Value Proposition
- **High-Frequency Real-Time Streaming:** Sub-100ms broadcast reactivity powered by **FastAPI** (`v4.0.0`), **Uvicorn ASGI**, and connection-pooled WebSockets (`/ws/{room_id}` and `/ws/aviator`) with dead-connection auto-pruning.
- **Server-Authoritative Game Loops:** 100% server-side outcome determination, card marking, payline evaluation, multiplier progression, and win validation. Client frontends serve strictly as rendering viewports.
- **Provably Fair Cryptography:** HMAC-SHA256 commit-reveal RNG for Aviator crash points with client-side verification, seeded Fisher-Yates draw sequences for Bingo, and CSPRNG draws for Keno lottery.
- **Intelligent Bot Simulation Engine:** 50 pre-seeded Ethiopian player personas (`bot_players`) that automatically backfill Bingo lobbies on least-recently-played rotation schedules with auto-claim fallback.
- **Dual-Wallet & Anti-Laundering Engine:** Segregated real, withdrawable (`won_balance`), and promotional bonus balances with proportional prize pool funding to prevent promotional credit laundering.
- **Automated Cashier & Payment Security:** Multi-channel cashier supporting Telebirr and CBE Birr, automated SMS confirmation URL parsing with duplicate transaction blocking, and dual-destination receipt screenshot storage (Azure Blob Storage with local disk fallback).
- **11-Module Operator Command Center:** Secured with Telegram cryptographic identity, RFC 6238 TOTP Two-Factor Authentication, live room inspection with emergency refund controls, real-time deposit/withdrawal modals, player directory, 30-day economy metrics, and rate-limited Telegram broadcasts.

---

## 🎮 Core Game Engines & Mechanics Matrix

Safari Games hosts four distinct server-authoritative gaming engines:

| Engine | Game Mode | Math / RNG Model | Key Parameters & Limits | RTP / Payout Dynamics | Real-Time Protocol |
|:---|:---|:---|:---|:---|:---|
| **Ethio / Safric Bingo** | 75-Ball Multiplayer | Seeded Fisher-Yates (`secrets.SystemRandom`) | 3 Tracks (`real_10`, `real_50`, `bonus`); 250 Cartelas; 30s Lobby Timer; 2s Ball Calls | Proportional Real/Bonus Split; 80% default pool payout | WebSocket `/ws/{room_id}` (`Sec-WebSocket-Protocol: tg.<token>`) |
| **Fruit Reels** | 3×3 Video Slot | Weighted Random Cell Selection | 5 Paylines; 8 Nautical Symbols; 5 to 500 ETB / Spin; Daily Stop-Loss Guard | 30k-Trial Monte Carlo Engine; 85.0% to 94.5% RTP Presets | REST API (`POST /api/slots/spin`) with instant JSON response |
| **Aviator** | Multiplier Crash | Provably-Fair HMAC-SHA256 Commit-Reveal | Dual Betting Panels (`bet_slot` 1 & 2); 6s Bet Window; 10 to 1,000 ETB / Bet | $m(t) = e^{0.15 \cdot t}$; Server-side Auto-Cashout on 100ms ticks | WebSocket `/ws/aviator` with 100ms live multiplier broadcast |
| **Keno Master** | 80-Ball Lottery | CSPRNG Server Draw (`secrets.SystemRandom`) | 1–10 Number Picks; 20 Drawn Balls; 106s Wall-Clock Cycle; Max 5 Tickets/User | Hypergeometric Distribution Math; 10,000 ETB max ticket payout | REST API + Synced Global Clock (`/api/keno/round/current`) |

---

### 1. Ethio / Safric Bingo (75-Ball Multiplayer)
- **Deterministic Cartela Generation (`src/services/game_service.py`):** 
  Cartelas (1–250) are generated deterministically using `random.Random(f"cartela-{number}")`. Column ranges strictly follow Ethiopian bingo standards: **B** (1–15), **I** (16–30), **N** (31–45, with free center cell `[2][2]`), **G** (46–60), and **O** (61–75).
- **Three Concurrent Tracks:**
  1. `real_10`: 10 ETB stake, funded exclusively from real player balance.
  2. `real_50`: 50 ETB stake, high-roller room funded from real balance.
  3. `bonus`: 10 ETB stake, funded strictly from promotional `bonus_balance`.
- **Room Lifecycle:**
  - `waiting`: First card reservation starts a 30s countdown timer (`LOBBY_COUNTDOWN_SECONDS`). Cartela selections are locked 5s before start (`LOBBY_LOCK_SECONDS`).
  - `running`: `charge_and_start` debits stakes under PostgreSQL advisory lock (`exclusive_room_lock`). The ball draw loop (`auto_draw_task`) broadcasts drawn numbers every 2.0s over `/ws/{room_id}`.
  - `ended`: Winning claims are validated against drawn balls using `PatternVerifier`.
- **Winning Patterns Supported:** Horizontal line, Vertical line, Diagonal, Four Corners, Any Line / Any Line or Corners, and Full House.
- **Server-Side Auto-Claim & Tie-Breaking:** If a player or bot fails to tap "Bingo", `auto_draw_task` automatically claims valid wins. Ties occurring on the exact same ball call are resolved by deprioritizing players who won within the last 15 minutes (`RECENT_WINNER_DEPRIORITIZE_SECONDS`), followed by a cryptographic shuffle.
- **Proportional Prize Pool Split:**
  $$\text{Prize Pool} = \text{Stake} \times \text{Player Count} \times \text{Payout Ratio}$$
  $$\text{Real Winnings} = \text{round}\left(\text{Prize Pool} \times \frac{\text{Pool}_{\text{real}}}{\text{Pool}_{\text{total}}}\right), \quad \text{Bonus Winnings} = \text{Prize Pool} - \text{Real Winnings}$$

---

### 2. Fruit Reels Slots (3×3 Video Slot)
- **Reel Matrix & Paylines (`src/services/slots_service.py`):**
  3 rows × 3 columns (9 cells, row-major index 0–8) evaluated across 5 active paylines: `top` (0-1-2), `middle` (3-4-5), `bottom` (6-7-8), `down_diagonal` (0-4-8), and `up_diagonal` (6-4-2).
- **Symbol Hierarchy (8 Symbols):** `rope`, `seastar`, `lifebuoy`, `wheel` (Wild), `binocular`, `chest`, `anchor`, and `shell` (Partial Match).
- **Wild & Partial Match Rules:**
  - `wheel` (Wild) substitutes for all symbols. 3 Wilds on a payline award the top 45x jackpot.
  - `shell` features a partial-match mechanic, paying for 1, 2, or 3 consecutive symbols from column 0 (1x, 4x, 18x).
- **Monte Carlo RTP Simulation & Presets:**
  `estimate_rtp()` executes 30,000 Monte Carlo spin simulations to calculate exact mathematical RTP. Three administrative presets are available:
  - `standard` (~94.5% RTP): Balanced engagement and retention.
  - `conservative` (~90.2% RTP): Reduced wild/chest frequencies.
  - `high_margin` (~85.0% RTP): Higher house retention.
- **Stop-Loss Protection:** Integrated rolling 24-hour loss-limit guard (`daily_loss_limit`, default 5,000 ETB) that halts reel spins if the threshold is breached.

---

### 3. Aviator Crash Game (Provably Fair Multiplier)
- **Provably Fair Commit-Reveal RNG (`src/services/aviator_service.py`):**
  1. Server generates a 32-byte cryptographic seed (`secrets.token_hex(32)`).
  2. Public commitment `server_seed_hash = SHA256(server_seed)` is broadcast during the 6.0s betting window.
  3. Multiplier crash point is computed deterministically:

     **Step 1 — HMAC digest:**

     ![digest = HMAC-SHA256(server_seed, round_id)](https://latex.codecogs.com/svg.image?\text{digest}=\text{HMAC-SHA256}(\text{server\_seed},\,\text{round\_id}))

     **Step 2 — Uniform random value r ∈ [0, 1):**

     ![r = int(digest[0:13], 16) / 2^52](https://latex.codecogs.com/svg.image?r=\frac{\text{int}(\text{digest}[0{:}13],\,16)}{2^{52}},\quad{}r\in[0,1))

     **Step 3 — Crash point:**

     ![crash_point = max(1.00, min(round((1 - house_edge) / (1 - r), 2), max_cap))](https://latex.codecogs.com/svg.image?\text{crash\_point}=\max\!\left(1.00,\,\min\!\left(\text{round}\!\left(\frac{1-\text{house\_edge}}{1-r},2\right),\text{max\_cap}\right)\right))

  4. Upon round crash, `server_seed` is revealed via `/api/aviator/round/{round_id}/verify` and WebSocket for instant independent verification.
- **Growth Curve & WebSocket Broadcast:**
  Live multiplier ![m(t) = min(e^(0.15·t), crash_point)](https://latex.codecogs.com/svg.image?m(t)=\min(e^{0.15\cdot{}t},\,\text{crash\_point})) is broadcast to all connected clients over `/ws/aviator` every 100ms (`_AVIATOR_TICK_SECONDS`).
- **Dual Betting Decks:**
  Players can place two simultaneous, independent wagers per round (`bet_slot` 1 and `bet_slot` 2) with independent auto-cashout multipliers.
- **Server-Side Auto-Cashout:**
  `process_auto_cashouts` executes on every 100ms server tick, ensuring payouts are credited immediately when the target multiplier is reached, even if client internet connectivity drops.

---

### 4. Keno Master (80-Number Synchronized Lottery)
- **Deterministic Wall-Clock Cycle (`src/services/keno_service.py`):**
  Global round IDs are synchronized to UTC epoch time:

  ![round_id = floor(now_ms / cycle_ms)](https://latex.codecogs.com/svg.image?\text{round\_id}=\left\lfloor\frac{\text{now\_ms}}{\text{cycle\_ms}}\right\rfloor)

  ![cycle_duration = 60s + 40s + 6s = 106s](https://latex.codecogs.com/svg.image?\text{cycle\_duration}=60\text{s}+40\text{s}+6\text{s}=106\text{s})

  *(60 s Betting Window + 40 s 20-Ball Draw Animation + 6 s Result Display)*
- **Draw Mechanics:**
  Upon betting window closure, 20 unique winning numbers from 1–80 are drawn using `secrets.SystemRandom().sample(range(1, 81), 20)`.
- **Exact Hypergeometric Distribution Math:**
  Paytables are tuned to exact mathematical probabilities using the hypergeometric PMF:

  ![P(hits=k) = C(K,k)*C(80-K,20-k) / C(80,20)](https://latex.codecogs.com/svg.image?P(\text{hits}=k)=\frac{\binom{K}{k}\binom{80-K}{20-k}}{\binom{80}{20}},\quad{}K=\text{player\,picks},\;k=\text{matches})

- **Limits & Safeguards:** Maximum 5 tickets per player per round; 10,000 ETB maximum payout cap per ticket.

---

## 🏗️ Visual Architecture & System Topology

```mermaid
flowchart TB
    subgraph Clients ["Client & Edge Interaction Layer"]
        TMA["Telegram Mini App (TMA)\n(Vanilla ES6+ / HTML5 / Canvas)"]
        WEB["Standard Web Browser\n(Desktop / Mobile)"]
        TG_CHAT["Telegram Bot Chat\n(@safari_bingo_bot)"]
        EXT_BOT["Puppeteer Simulation Bot\n(aviator-bot / Headless Chrome)"]
    end

    subgraph Ingress ["Edge Gateway & Ingress Topology"]
        CF["Cloudflare Zero-Trust Tunnel\n(safari.yonasgr.me)"]
        CADDY["Caddy 2 Reverse Proxy\n(Auto Let's Encrypt TLS / HTTP/3 QUIC)"]
    end

    subgraph CorePlatform ["Safari Application Core (:8000)"]
        FASTAPI["FastAPI ASGI Engine (v4.0.0)\n(lifespan, background tasks, CORS)"]
        
        subgraph Routers ["API Routers & WebSockets"]
            R_AUTH["/api/auth & /api/link"]
            R_BINGO["/api/session & /ws/{room_id}"]
            R_SLOTS["/api/slots"]
            R_AVIATOR["/api/aviator & /ws/aviator"]
            R_KENO["/api/keno"]
            R_WALLET["/api/wallet (Cashier)"]
            R_ADMIN["/admin (Operations API)"]
        end

        subgraph BackgroundLoops ["Asyncio Background Event Loops"]
            LOBBY_TASK["Bingo Lobby Countdown Task\n(30s Timer -> Atomic Charge)"]
            DRAW_TASK["Bingo Auto Draw Task\n(2s Interval -> Auto Claim)"]
            AVIATOR_TASK["Aviator Round Task\n(0.1s Tick -> Auto Cashout)"]
        end

        subgraph ServiceMesh ["Core Business Logic Services"]
            SRV_GAME["Game & Room Service"]
            SRV_SLOTS["Slots Engine Service"]
            SRV_AVIATOR["Aviator Engine Service"]
            SRV_KENO["Keno Engine Service"]
            SRV_WALLET["Wallet & Cashier Service"]
            SRV_BOT["50-Player Bot Rotation Service"]
            SRV_SMS["SMS Receipt Parser"]
            SRV_STORAGE["Screenshot Storage Service"]
        end

        subgraph BotWorker ["Telegram Bot Worker"]
            BOT_ENGINE["python-telegram-bot (v20.x)\n(Long-Polling / WebApp Menu / Cashier Alerts)"]
        end
    end

    subgraph Persistence ["Persistence & External Cloud Services"]
        PG["PostgreSQL 16 Database\n(asyncpg Pool: 2-30 Conns / JSONB Codecs)"]
        AZURE["Azure Blob Storage Container\n(receipts / screenshots)"]
        LOCAL_DISK["Local Disk Fallback\n(/app/uploads/deposits)"]
        TG_API["Telegram Bot API\n(Cashier Decision Push Alerts)"]
    end

    TMA -->|HTTPS / WSS| CADDY
    WEB -->|HTTPS / WSS| CADDY
    TG_CHAT -->|Polling / Webhook| BOT_ENGINE
    EXT_BOT -->|REST / WS| CADDY

    CF -.->|Encrypted Ingress| CADDY
    CADDY -->|reverse_proxy :8000| FASTAPI

    FASTAPI --> Routers
    FASTAPI --> BackgroundLoops
    Routers --> ServiceMesh
    BackgroundLoops --> ServiceMesh
    BOT_ENGINE --> ServiceMesh

    ServiceMesh -->|Direct asyncpg SQL| PG
    SRV_STORAGE -->|Primary Upload| AZURE
    SRV_STORAGE -.->|Fallback| LOCAL_DISK
    BOT_ENGINE -->|Push Notifications| TG_API
```

---

## 🔄 Real-Time Event & Data Flows

```mermaid
sequenceDiagram
    autonumber
    actor Player as Player (Telegram Mini App)
    participant WS as WebSocket Broker (/ws/aviator or /ws/{room_id})
    participant API as FastAPI Game Engine
    participant DB as PostgreSQL (asyncpg Pool)
    participant TG as Telegram Admin Chat (@AdminGroup)

    Note over Player, WS: 1. Authenticated WebSocket Ingress
    Player->>WS: Connect with Sec-WebSocket-Protocol: tg.<base64_init_data>
    WS->>API: Validate HMAC-SHA256(WebAppData, bot_token)
    API-->>WS: Handshake Accepted (Connection Registered)

    Note over Player, DB: 2. Aviator Dual-Bet & Real-Time Flight Loop
    API->>WS: Broadcast `round_waiting` (6s window, SHA256(seed) hash)
    Player->>API: POST /api/aviator/bet (Slot 1: 50 ETB @ 2.00x, Slot 2: 100 ETB)
    API->>DB: Escrow wagers from wallet balance
    API->>WS: Broadcast `round_started` (Takeoff)
    
    loop Every 100ms Server Tick
        API->>API: Calculate m(t) = exp(0.15 * t)
        API->>WS: Broadcast `tick` (Multiplier: 1.25x, 1.50x, 2.00x...)
        alt Multiplier reaches 2.00x Target
            API->>DB: Auto-cashout Slot 1 -> Credit 100 ETB to won_balance
            API->>WS: Broadcast `cashed_out` (Slot 1 Won 100 ETB)
        end
    end

    Player->>API: POST /api/aviator/cashout (Slot 2 @ 2.80x Manual)
    API->>DB: Credit 280 ETB to won_balance
    API->>WS: Broadcast `cashed_out` (Slot 2 Won 280 ETB)

    API->>API: Crash Multiplier Reached (e.g. 3.45x)
    API->>WS: Broadcast `crashed` ("FLEW AWAY!" + Plaintext server_seed)
    Note over Player: Player verifies SHA256(server_seed) == pre-round hash

    Note over Player, TG: 3. Cashier Deposit & Admin Push Workflow
    Player->>API: POST /api/wallet/deposit (Upload Telebirr Screenshot + SMS URL)
    API->>API: Validate image magic bytes & check duplicate SMS URL in DB
    API->>DB: Store pending deposit transaction
    API->>TG: Send Telegram alert with inline buttons [Approve] / [Reject]
    Note over TG: Admin inspects screenshot and clicks [Approve]
    TG->>API: Callback `topup_approve_{tx_id}`
    API->>DB: Atomically credit balance & mark transaction approved
    API->>Player: Push instant balance update notification
```

---

## 🛡️ Security, Identity & Anti-Laundering Governance

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    ZERO-TRUST THREE-TIER SECURITY MODEL                     │
├─────────────────────────┬─────────────────────────┬─────────────────────────┤
│    PLAYER INTEGRITY     │   ADMIN OPERATIONS 2FA  │  FINANCIAL ANTI-LAUNDER │
├─────────────────────────┼─────────────────────────┼─────────────────────────┤
│ • Telegram HMAC-SHA256  │ • RFC 6238 TOTP App     │ • 3-Tier Balance Ledger │
│   initData validation   │   (Google Authenticator)│   (Real / Won / Bonus)  │
│ • 6-Hour freshness TTL  │ • Signed HTTP-only cookie│ • Proportional payouts  │
│ • Subprotocol WSS auth  │   (15-minute expiry)    │ • SMS URL deduplication │
│ • Per-player async lock │ • Super-admin bootstrap │ • Binary magic byte check│
└─────────────────────────┴─────────────────────────┴─────────────────────────┘
```

### 1. Telegram Cryptographic Identity Verification
Every player request (REST or WebSocket) is authenticated via Telegram WebApp `initData` (`src/core/telegram_auth.py`):
$$\text{secret}_{\text{key}} = \text{HMAC-SHA256}(\text{"WebAppData"}, \text{bot}_{\text{token}})$$
$$\text{calculated}_{\text{hash}} = \text{HMAC-SHA256}(\text{secret}_{\text{key}}, \text{data}_{\text{check-string}})$$
- Requests where `calculated_hash != hash` are immediately rejected with `401 Unauthorized`.
- `auth_date` must be within `TELEGRAM_INIT_DATA_MAX_AGE_SECONDS` (default 21,600s / 6 hours) to prevent signature replay attacks.
- WebSockets authenticate via subprotocol header `Sec-WebSocket-Protocol: tg.<base64url_init_data>`.

### 2. Admin Operations 2FA & Session Security
Admin operations (`/admin`) are isolated from standard authentication (`src/core/admin_auth.py`):
- Mandatory **RFC 6238 TOTP Two-Factor Authentication** using Base32 keys configured per administrator (`ADMIN_TOTP_SECRETS`).
- Successful authentication issues an HMAC-SHA256 signed `admin_session` cookie (`HttpOnly; Secure; SameSite=Strict`) with a strict 15-minute lifetime.
- Role-Based Access Control (RBAC) separates standard operators (cashier approvals, game viewing) from Super Administrators (RTP configuration, loss limits, admin creation).

### 3. Dual Real/Bonus Wallet Isolation & Anti-Laundering
To prevent abuse of promotional registration and deposit bonuses, the platform enforces a strict three-tier ledger (`src/services/wallet_service.py`):
- `balance`: Total combined funds available for wagering (`real_balance + won_balance`).
- `won_balance`: Genuine gameplay winnings. **Only `won_balance` is eligible for withdrawal.**
- `bonus_balance`: Non-withdrawable promotional funds usable only for gameplay.
- **Proportional Payout Rules:** In Bingo and Slots, winnings from stakes funded partially or fully with bonus credits are credited back in exact proportion to the stake funding source. Bonus credits can never be converted into cash without legitimate winning gameplay.

### 4. Cashier Deduplication & Image Validation
- **Duplicate Deposit Prevention:** SMS confirmation URLs extracted from payment receipts are indexed with unique constraints in `transactions.payment_verification_url`. Replays of the same transaction code are blocked automatically.
- **Strict Image Validation (`src/api/dependencies.py`):** Receipt uploads are inspected for binary magic bytes (`\xFF\xD8\xFF` for JPEG, `\x89PNG` for PNG, `RIFF....WEBP` for WebP) with strict 6MB size limits.

---

## 📱 Frontend Applications & Admin Operations Suite

```
Safari Games Web & TMA Suite
├── 🎮 Game Selection Hub (/app)          Central casino lobby, unified balance, cashier, referral drawer
├── 🎲 Ethio Bingo Room (/bingo)          75-ball multiplayer room, 250 cartelas, real-time audio & caller
├── 🎰 Fruit Reels Slots (/slots)         3x3 video slot, 5 paylines, decelerating reels, jackpot fanfare
├── ✈️ Aviator Crash (/aviator)           60fps Canvas trajectory, dual betting panels, live social bets
├── 🎱 Keno Master (/keno)                80-ball lottery board, live community picks, 106s synchronized clock
└── 🛠️ Admin Operations Center (/admin)  11-module operator command center & real-time cashier dashboard
```

### 1. Six Jinja2 HTML5 Frontend WebApps
The client suite is built with clean, dependency-free vanilla ES6+ JavaScript, CSS3, and HTML5 templates served directly by FastAPI Jinja2:
1. **`/app` (`src/templates/index.html` & `src/static/js/gameselect.js`):**
   Central gaming lobby displaying active player counts, user balance breakdown (Real / Withdrawable / Bonus), deposit modal with Telebirr/CBE account selectors and receipt uploader, withdrawal request modal, transaction history ledger, and referral link generator.
2. **`/bingo` (`src/templates/bingo.html` & `src/static/js/app.js`):**
   75-ball live multiplayer Bingo room with 250-cartela selection grid, 30s countdown bar, real-time ball caller strip, card auto-daubing, and server-validated winning claim celebrations.
3. **`/slots` (`src/templates/fruitslots.html` & `src/static/js/fruitslots.js`):**
   3×3 video slot machine featuring authentic decelerating reel animations, SVG payline overlays, partial shell match scoring, audio effects, and coin bet selectors (5 to 500 ETB).
4. **`/aviator` (`src/templates/aviator.html` & `src/static/js/aviator.js`):**
   60fps HTML5 Canvas flight curve rendering, live multiplier ticker, dual independent betting decks with auto-cashout switches, live social bets feed, and SHA-256 fairness verifier modal.
5. **`/keno` (`src/templates/keno.html` & `src/static/js/keno.js`):**
   80-number board with 1–10 number selection, quick-pick generator, live community pick counters, 20-ball draw animation, and hypergeometric payout paytable.
6. **`/admin` (`src/templates/admin.html` & `src/static/js/admin.js`):**
   11-module operations suite secured with TOTP 2FA.

### 2. Telegram Bot Concierge (`src/bot/telegram_bot.py`)
- **Commands:** `/start`, `/help`, `/play` (launches Mini App), `/balance`, `/topup`, `/withdraw`, `/referral`, `/pending`, `/report`, `/admin`, `/broadcast`, `/cancelbroadcast`, `/keno`, `/link`.
- **Contact-Sharing Registration:** Seamless phone number onboarding via `KeyboardButton(request_contact=True)` linking Telegram accounts to mobile payment rails.
- **Telegram Cashier Push Alerts:** Instant alert notifications sent to `ADMIN_CHAT_ID` with receipt images and inline action buttons (`topup_approve_*`, `topup_reject_*`, `withdraw_approve_*`, `withdraw_reject_*`).

### 3. Admin Operations Command Center (11 Modules)
- **Overview Dashboard:** Real-time summary of active Bingo rooms, Aviator multipliers, live players, and 24-hour transaction volume.
- **Deposit Review Queue:** Real-time cashier queue featuring receipt screenshot zoom, extracted SMS transaction codes, and 1-click approvals.
- **Withdrawal Processing:** Queue with verified player account names, phone numbers, and payment rail dispatching.
- **Game Operations Manager:** Live inspection of Bingo rooms with emergency round cancellation and automated stake refunding.
- **Player Registry:** Searchable directory with wallet balance inspection (Real / Won / Bonus), manual adjustments, and ban controls.
- **30-Day Economy Analytics:** Revenue charts tracking gross deposits vs. withdrawals vs. net house margin.
- **Broadcast Dispatcher:** Rate-limited Telegram broadcast engine with photo support, custom inline buttons, and real-time delivery telemetry.
- **System Settings & Risk Controls:** Per-game RTP sliders, house edge percentages, stake tiers, and rolling daily loss limits.

---

## 📚 Complete Documentation Index

The repository maintains **23 verified Markdown documentation files** providing comprehensive engineering specifications, mathematical models, operational runbooks, and design systems:

| Document Path | Title | Category | Scope & Key Content | Target Audience |
|:---|:---|:---|:---|:---|
| [`README.md`](README.md) | Safari Games Platform | Portal | Complete root documentation portal, system topology, engine matrices, and deployment guide. | All Developers & Operators |
| [`API_REFERENCE.md`](API_REFERENCE.md) | API Reference Specification | Technical Spec | Full REST API & WebSocket specification for all game sessions, wallets, cartelas, and admin endpoints. | Backend Developers, Integrators |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | Deployment Guide | DevOps | Production hosting workflows covering Docker Compose, AWS EC2, Caddy SSL, and cloud providers. | DevOps, Sysadmins |
| [`ETHIO_BINGO_GUIDE.md`](ETHIO_BINGO_GUIDE.md) | Ethio Bingo Player & Host Guide | Gameplay | Rules for 75-ball Bingo, 250-cartela layout, winning patterns, and game hosting instructions. | Players, Operators |
| [`SAFRIC_BINGO_GUIDE.md`](SAFRIC_BINGO_GUIDE.md) | Safric Bingo Player & Host Manual | Gameplay | Player and operator manual under the Safric Bingo brand identity. | Players, Operators |
| [`PRODUCT.md`](PRODUCT.md) | Product Register & Principles | Strategy | Product requirements, Ethiopian user persona, mobile constraints, and WCAG AA accessibility rules. | Product Managers, Designers |
| [`DESIGN.md`](DESIGN.md) | Safric Design System | UI/UX | Visual design contract: "The Community Board" concept, OKLCH color tokens, and component specifications. | Frontend Engineers, Designers |
| [`GAME_SYSTEM_ANALYSIS.md`](GAME_SYSTEM_ANALYSIS.md) | Game System Architecture | Engineering | Deterministic cartela generation math, seeded Fisher-Yates draw loops, and concurrency locks. | Architects, Security Auditors |
| [`FRUIT_REELS_RTP_GUIDE.md`](FRUIT_REELS_RTP_GUIDE.md) | Fruit Reels RTP & Economics | Math / Economics | Mathematical model for 3x3 slot: paytables, wild substitution, Monte Carlo simulations, and presets. | Economists, Operators |
| [`FRUIT_REELS_TEST_DATA_CLEANUP.md`](FRUIT_REELS_TEST_DATA_CLEANUP.md) | Pre-Launch Data Cleanup Runbook | Runbook | SQL runbook for purging test spins (`slot_spins`), resetting admin wallets, and verifying clean metrics. | DBAs, Operators |
| [`MIGRATING_TO_SUPABASE.md`](MIGRATING_TO_SUPABASE.md) | Supabase / Postgres Migration Guide | Database | Architecture guide detailing the migration from Firestore to PostgreSQL, connection pooling, and JSONB codecs. | DBAs, Backend Developers |
| [`AZURE_STORAGE_SETUP.md`](AZURE_STORAGE_SETUP.md) | Azure Blob Storage Setup Guide | Cloud Storage | Provisioning Azure Blob Storage (`screenshots` container) for persistent cashier receipt uploads. | DevOps, Cloud Engineers |
| [`SECURITY_AUDIT.md`](SECURITY_AUDIT.md) | Security Audit Report | Security | Security audit findings: CORS lockdown, initData replay protection, and rate limiting. | Security Engineers |
| [`INCIDENT_RESPONSE.md`](INCIDENT_RESPONSE.md) | Security Incident Response & 2FA Setup | Security | Emergency containment runbook and mandatory RFC 6238 TOTP 2FA setup guide for admin access. | Sysadmins, Operators |
| [`IMPECCABLE_AUDIT.md`](IMPECCABLE_AUDIT.md) | Impeccable Design & A11y Audit | Quality | Frontend audit covering ARIA attributes, DOM optimization, tactile touch states, and mobile performance. | Frontend Engineers |
| [`PROJECT_SUMMARY.md`](PROJECT_SUMMARY.md) | Project Summary (Historical) | Historical | Summary of the initial development phase describing the original Cloud Firestore prototype. | Historical Reference |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contributing Guidelines | Governance | Contribution guidelines: code standards, PEP 8, Git branching conventions, and test requirements. | Open Source Contributors |
| [`aviator-bot/ReadMe.md`](aviator-bot/ReadMe.md) | Aviator Simulation Bot | Automation | Standalone Puppeteer/Node.js automated betting harness and strategy evaluation tool. | Test Engineers |
| [`slot-game/readme.md`](slot-game/readme.md) | Fruit Reels Slot Prototype | Prototyping | Standalone TypeScript / PixiJS Fruit Reels prototype and Jest testing harness. | Game Developers |
| [`backups/admin-panel-pre-rebuild/README.md`](backups/admin-panel-pre-rebuild/README.md) | Admin Panel Backup | Archival | Commit identifier (`4abb2a32`) preserving legacy admin panel code prior to modernization. | Archival Reference |
| [`design-concepts/admin-panel/README.md`](design-concepts/admin-panel/README.md) | Admin Panel UI Concepts | UI/UX | Visual prototypes exploring operator dashboard layouts and cashier workflows. | UI/UX Designers |
| [`design-concepts/bingo-room-selection/README.md`](design-concepts/bingo-room-selection/README.md) | Bingo Room Concepts (Amharic) | UI/UX | Amharic visual design concepts for mobile Bingo room selection interfaces. | UI/UX Designers |
| [`design-concepts/game-selection/README.md`](design-concepts/game-selection/README.md) | Casino Lobby Concepts | UI/UX | Exploration prototypes for the multi-game social casino selection lobby. | UI/UX Designers |

---

## 🚀 Deployment & Environment Setup Guide

### 1. Local Development Quickstart

#### Prerequisites
- **Python 3.11+**
- **Node.js 20+** (for asset minification via `esbuild`)
- **PostgreSQL 16** (Local instance or hosted [Supabase](https://supabase.com))
- **Telegram Bot Token** from [@BotFather](https://t.me/botfather)

#### Step-by-Step Setup
```bash
# 1. Clone the repository
git clone https://github.com/YonasGr/bingo.git
cd bingo

# 2. Create and activate Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 4. Configure local environment variables
cp .env.example .env
# Edit .env with your TELEGRAM_BOT_TOKEN, DATABASE_URL, and SECRET_KEY

# 5. Apply database baseline schema & incremental migrations
psql "$DATABASE_URL" -f supabase/schema.sql
for file in supabase/migrations/*.sql; do
    psql "$DATABASE_URL" -f "$file"
done

# 6. Verify live database connection & repositories
python scripts/verify_supabase_repositories.py
python scripts/verify_supabase_e2e.py

# 7. Start local development server (Dual Mode: Bot + FastAPI API)
python main.py
```

---

### 2. Production Docker & Caddy Deployment (AWS EC2)

The production stack runs on AWS EC2 orchestrated via `docker-compose.production.yml` and fronted by Caddy 2 for automatic TLS certificate provisioning:

```bash
# 1. SSH into the production server
ssh -i ~/.ssh/your-key.pem ubuntu@your-ec2-ip
cd ~/bingo

# 2. Prepare upload directories and environment file
mkdir -p uploads/deposits
cp .env.example .env
nano .env

# 3. Build and launch production containers in detached mode
docker compose -f docker-compose.production.yml up -d --build --remove-orphans

# 4. Verify container health status
docker compose -f docker-compose.production.yml ps

# 5. Check real-time service logs
docker compose -f docker-compose.production.yml logs -f --tail=100
```

#### Production Architecture Topology:
- **`bingo-api` (`api:8000`):** Multi-stage build running FastAPI via Uvicorn with automated healthchecks on `http://localhost:8000/health`.
- **`bingo-bot` (`bot`):** Independent container running Telegram long-polling worker.
- **`bingo-caddy` (`caddy:80/443`):** Caddy 2 reverse proxy with automatic Let's Encrypt certificates routing `safari.yonasgr.me -> api:8000` with HTTP/3 support.
- **Zero-Downtime Rolling Reload:** Execute `./scripts/rebuild.sh` to inject cache-busting version headers, rebuild images, and restart services cleanly.

---

### 3. Database Operations & Migration Registry

The platform manages database DDL through an idempotent baseline schema and 14 sequential SQL migrations:

```bash
# Export / migrate database from source to target
SOURCE_DB_URL="postgresql://..." LOCAL_URL="postgresql://..." ./scripts/migrate_db.sh

# Run automated compressed backup with 14-day rotation
./scripts/backup_local_db.sh
```

#### Migration Registry (`supabase/migrations/`):
1. `20260721_bonus_withdrawal_guard.sql`: Prevents non-withdrawable bonus balances from being paid out.
2. `20260722_enforce_two_player_minimum.sql`: Enforces check constraint `min_players_to_start >= 2` in `system_settings`.
3. `20260723_add_sms_verification_to_transactions.sql`: Adds SMS receipt verification URL and deduplication indexing.
4. `20260724_add_bot_players_system.sql`: Introduces `bot_players` table and bot flags.
5. `20260725_add_fruit_slots.sql`: Introduces `slots_settings`, `slots_wallets`, and `slot_spins`.
6. `20260726_add_bot_rotation_tracking.sql`: Adds `last_played_at` index on `bot_players` for fair rotation.
7. `20260726_prize_pool_funding_split.sql`: Adds `prize_pool_real` and `prize_pool_bonus` tracking to `game_rooms`.
8. `20260726_slots_ruleset_v2.sql`: Calibrates symbol weights and paytables for Fruit Reels v2 ruleset.
9. `20260727_add_keno.sql`: Adds `keno_settings`, `keno_wallets`, `keno_rounds`, and `keno_tickets`.
10. `20260804_set_keno_bet_window_60_seconds.sql`: Sets standard Keno betting window to 60 seconds.
11. `20260806_add_aviator.sql`: Adds `aviator_settings`, `aviator_rounds`, and `aviator_bets` with SHA-256 hash chains.
12. `20260807_aviator_dual_bets.sql`: Adds `bet_slot` support for dual independent betting panels.
13. `20260810_add_keno_max_payout_and_ticket_limits.sql`: Adds 10,000 ETB payout limit and 5-ticket cap for Keno.
14. `20260811_add_stop_loss_and_presets.sql`: Introduces configurable stop-loss and daily loss limits across games.

---

### 4. Environment Variables Reference

| Variable | Type | Default | Required | Purpose & Production Notes |
|:---|:---|:---|:---|:---|
| `DATABASE_URL` | String | *None* | **Yes** | Standard PostgreSQL connection URI (e.g. Supabase pooler on port `6543`). |
| `TELEGRAM_BOT_TOKEN` | String | *None* | **Yes** | Telegram Bot API token issued by `@BotFather`. |
| `TELEGRAM_BOT_USERNAME` | String | `""` | No | Bot username without `@` (e.g. `safari_bingo_bot`) for deep links. |
| `PUBLIC_BASE_URL` | String | `http://localhost:8000` | **Yes** | Public HTTPS root domain (e.g. `https://safari.yonasgr.me`). |
| `SECRET_KEY` | String | *None* | **Yes** | Cryptographic secret for signing admin cookies and session tokens. |
| `ADMIN_TOTP_SECRETS` | String | `""` | **Yes (Prod)** | Mapping of admin IDs to Base32 seeds (`ID:SEED,ID2:SEED2`) for 2FA. |
| `SUPER_ADMIN_TELEGRAM_ID` | String | `None` | No | Numeric Telegram ID of initial Super Admin bootstrapped on startup. |
| `ADMIN_CHAT_ID` | String | `None` | No | Telegram Chat/Group ID where cashier deposit alerts are sent. |
| `DB_POOL_MIN_SIZE` | Integer | `2` | No | Minimum asyncpg database connections in pool. |
| `DB_POOL_MAX_SIZE` | Integer | `30` | No | Maximum asyncpg database connections in pool. |
| `DB_COMMAND_TIMEOUT_SECONDS`| Float | `15.0` | No | Query execution timeout in seconds. |
| `DB_USE_PREPARED_STATEMENTS`| Boolean | `False` | No | Set `False` for PgBouncer / Supabase pooler; `True` for direct Postgres. |
| `APP_ENV` | String | `"development"` | No | Environment mode (`development` or `production`). |
| `DEBUG` | Boolean | `False` | No | Enables FastAPI auto-reload and verbose logging. |
| `AZURE_STORAGE_CONNECTION_STRING` | String | `None` | No | Azure Blob Storage connection string for payment receipt screenshots. |
| `AZURE_STORAGE_CONTAINER_NAME` | String | `"screenshots"` | No | Blob container name in Azure Storage account. |

---

### 5. Testing & Quality Assurance

```bash
# 1. Run all unit and integration tests (21 test modules, 170 tests)
pytest -v

# 2. Run test coverage analysis
pytest --cov=src --cov-report=term-missing

# 3. Execute live repository integration tests against PostgreSQL
DATABASE_URL="postgresql://user:pass@localhost:5432/bingo_test" \
  python scripts/verify_supabase_repositories.py

# 4. Execute end-to-end game simulation test against PostgreSQL
DATABASE_URL="postgresql://user:pass@localhost:5432/bingo_test" \
  python scripts/verify_supabase_e2e.py

# 5. Execute slot engine tests in standalone submodule
cd slot-game && npm test && cd ..
```

---

<div align="center">

**Safari Games Platform** • *Engineered for Scale, Security, and Fair Play.*  
Licensed under the [MIT License](LICENSE).

</div>
