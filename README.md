<div align="center">

<img src="src/static/img/safari-games-logo.png" alt="Safari Games Platform" width="360"/>

# Safari Games Platform

### High-Concurrency Real-Time Multiplayer Gaming, Telegram Mini Apps & Social Casino Suite

<em>Ethio Bingo · Fruit Reels · Aviator Crash · Keno Master</em>

<br/>

[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-4.0.0-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?style=for-the-badge&logo=postgresql&logoColor=white)](https://supabase.com)
[![Telegram](https://img.shields.io/badge/Telegram_Bot_API-v20%2Fv21-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white)](https://core.telegram.org/bots)
[![Docker](https://img.shields.io/badge/Docker-Multi--Stage-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://docker.com)
[![Caddy](https://img.shields.io/badge/Caddy_2-Auto--HTTPS-22B573?style=for-the-badge&logo=caddy&logoColor=white)](https://caddyserver.com)

[![Tests](https://img.shields.io/badge/tests-170%20passed-4c1?style=flat-square&logo=pytest&logoColor=white)](#-testing--quality-assurance)
[![Coverage](https://img.shields.io/badge/coverage-tracked-4c1?style=flat-square&logo=codecov&logoColor=white)](#-testing--quality-assurance)
[![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000?style=flat-square)](https://github.com/psf/black)
[![Linting: flake8](https://img.shields.io/badge/linting-flake8-yellow?style=flat-square)](https://flake8.pycqa.org/)
[![Type Checked: mypy](https://img.shields.io/badge/types-mypy-blue?style=flat-square)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-F7B93E?style=flat-square)](LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen?style=flat-square)](CONTRIBUTING.md)

</div>

<div align="center">

**[Overview](#-platform-overview)** &nbsp;·&nbsp;
**[Game Engines](#-core-game-engines--mechanics-matrix)** &nbsp;·&nbsp;
**[Architecture](#-visual-architecture--system-topology)** &nbsp;·&nbsp;
**[Event Flows](#-real-time-event--data-flows)** &nbsp;·&nbsp;
**[Security](#-security-identity--anti-laundering-governance)** &nbsp;·&nbsp;
**[Frontends & Admin](#-frontend-applications--admin-operations-suite)** &nbsp;·&nbsp;
**[Docs Hub](#-complete-documentation-index)** &nbsp;·&nbsp;
**[Deployment](#-deployment--environment-setup-guide)** &nbsp;·&nbsp;
**[Testing](#-testing--quality-assurance)**

</div>

<br/>

## 📌 Platform Overview

**Safari Games** — operating *Ethio Bingo*, *Fruit Reels*, *Aviator Crash*, and *Keno Master* — is an enterprise-grade, high-concurrency gaming and social casino ecosystem engineered for **Telegram Mini Apps (TMA)** and modern web browsers. Built for the fast-growing Ethiopian mobile gaming market, the platform delivers high-frequency multiplayer room games, physics-driven crash multiplier curves, video slots, and synchronized global lotteries — all backed by an immutable, multi-tier financial ledger.

<table>
<tr>
<td width="50%" valign="top">

**⚡ Real-Time Streaming**
Sub-100ms broadcast reactivity powered by **FastAPI `4.0.0`**, **Uvicorn ASGI**, and connection-pooled WebSockets (`/ws/{room_id}`, `/ws/aviator`) with dead-connection auto-pruning.

**🎯 Server-Authoritative Game Loops**
100% server-side outcome determination — card marking, payline evaluation, multiplier progression, and win validation. Clients are rendering viewports only.

**🔐 Provably Fair Cryptography**
HMAC-SHA256 commit-reveal RNG for Aviator crash points with client-side verification, seeded Fisher-Yates draws for Bingo, and CSPRNG draws for Keno.

</td>
<td width="50%" valign="top">

**🤖 Intelligent Bot Simulation**
50 pre-seeded Ethiopian player personas (`bot_players`) auto-backfill Bingo lobbies on a least-recently-played rotation, with auto-claim fallback.

**💰 Dual-Wallet Anti-Laundering Engine**
Segregated real, withdrawable (`won_balance`), and bonus balances, with proportional prize-pool funding to prevent promotional-credit laundering.

**🛠️ 11-Module Operator Command Center**
Telegram cryptographic identity + RFC 6238 TOTP 2FA, live room inspection with emergency refunds, real-time deposit/withdrawal review, and rate-limited broadcasts.

</td>
</tr>
</table>

---

## 🎮 Core Game Engines & Mechanics Matrix

Safari Games hosts four distinct, server-authoritative gaming engines:

| Engine | Game Mode | Math / RNG Model | Key Parameters & Limits | RTP / Payout Dynamics | Real-Time Protocol |
|:--|:--|:--|:--|:--|:--|
| 🎲 **Ethio / Safric Bingo** | 75-Ball Multiplayer | Seeded Fisher-Yates (`secrets.SystemRandom`) | 3 tracks (`real_10`, `real_50`, `bonus`) · 250 cartelas · 30s lobby timer · 2s ball calls | Proportional real/bonus split · 80% default pool payout | WebSocket `/ws/{room_id}` (`Sec-WebSocket-Protocol: tg.<token>`) |
| 🎰 **Fruit Reels** | 3×3 Video Slot | Weighted random cell selection | 5 paylines · 8 symbols · 5–500 ETB/spin · daily stop-loss guard | 30k-trial Monte Carlo engine · 85.0–94.5% RTP presets | REST `POST /api/slots/spin` (instant JSON response) |
| ✈️ **Aviator** | Multiplier Crash | Provably fair HMAC-SHA256 commit-reveal | Dual betting panels (`bet_slot` 1 & 2) · 6s bet window · 10–1,000 ETB/bet | $m(t) = e^{0.15t}$ · server-side auto-cashout on 100ms ticks | WebSocket `/ws/aviator` (100ms live multiplier broadcast) |
| 🎱 **Keno Master** | 80-Ball Lottery | CSPRNG server draw (`secrets.SystemRandom`) | 1–10 number picks · 20 drawn balls · 106s wall-clock cycle · max 5 tickets/user | Hypergeometric distribution math · 10,000 ETB max ticket payout | REST + synced global clock (`/api/keno/round/current`) |

<br/>

<details open>
<summary><b>1. Ethio / Safric Bingo — 75-Ball Multiplayer</b></summary>

<br/>

- **Deterministic cartela generation** (`src/services/game_service.py`) — cartelas `1–250` are generated deterministically via `random.Random(f"cartela-{number}")`. Column ranges follow the standard Ethiopian bingo layout: **B** (1–15) · **I** (16–30) · **N** (31–45, free center cell `[2][2]`) · **G** (46–60) · **O** (61–75).

- **Three concurrent tracks**

  | Track | Stake | Funding Source |
  |:--|:--|:--|
  | `real_10` | 10 ETB | Real player balance |
  | `real_50` | 50 ETB | Real player balance (high roller) |
  | `bonus` | 10 ETB | Promotional `bonus_balance` only |

- **Room lifecycle**
  - `waiting` — first card reservation starts a 30s countdown (`LOBBY_COUNTDOWN_SECONDS`); selections lock 5s before start (`LOBBY_LOCK_SECONDS`).
  - `running` — `charge_and_start` debits stakes under a PostgreSQL advisory lock (`exclusive_room_lock`); `auto_draw_task` broadcasts drawn numbers every 2.0s over `/ws/{room_id}`.
  - `ended` — winning claims are validated against drawn balls via `PatternVerifier`.

- **Supported winning patterns** — Horizontal Line · Vertical Line · Diagonal · Four Corners · Any Line / Any Line-or-Corners · Full House.

- **Auto-claim & tie-breaking** — if a player or bot fails to tap "Bingo", `auto_draw_task` automatically claims valid wins. Ties on the same ball call are resolved by first deprioritizing players who won within the last 15 minutes (`RECENT_WINNER_DEPRIORITIZE_SECONDS`), then by cryptographic shuffle.

- **Proportional prize-pool split**

$$
\text{Prize Pool} = \text{Stake} \times \text{Player Count} \times \text{Payout Ratio}
$$

$$
\text{Real Winnings} = \text{round}\!\left(\text{Prize Pool} \times \frac{\text{Pool}_{\text{real}}}{\text{Pool}_{\text{total}}}\right)
\qquad
\text{Bonus Winnings} = \text{Prize Pool} - \text{Real Winnings}
$$

</details>

<details>
<summary><b>2. Fruit Reels Slots — 3×3 Video Slot</b></summary>

<br/>

- **Reel matrix & paylines** (`src/services/slots_service.py`) — 3 rows × 3 columns (9 cells, row-major index `0–8`) evaluated across 5 active paylines: `top` (0-1-2), `middle` (3-4-5), `bottom` (6-7-8), `down_diagonal` (0-4-8), `up_diagonal` (6-4-2).

- **Symbol hierarchy (8 symbols)** — `rope`, `seastar`, `lifebuoy`, `wheel` (Wild), `binocular`, `chest`, `anchor`, `shell` (Partial Match).

- **Wild & partial-match rules**
  - `wheel` (Wild) substitutes for all symbols — 3 wilds on a payline award the top **45×** jackpot.
  - `shell` pays on a partial match: 1, 2, or 3 consecutive symbols from column 0 → **1× / 4× / 18×**.

- **Monte Carlo RTP simulation** — `estimate_rtp()` runs 30,000 spin simulations to compute exact mathematical RTP:

  | Preset | Approx. RTP | Description |
  |:--|:--|:--|
  | `standard` | ~94.5% | Balanced engagement and retention |
  | `conservative` | ~90.2% | Reduced wild / chest frequencies |
  | `high_margin` | ~85.0% | Higher house retention |

- **Stop-loss protection** — rolling 24-hour loss-limit guard (`daily_loss_limit`, default 5,000 ETB) halts reel spins once the threshold is breached.

</details>

<details>
<summary><b>3. Aviator Crash Game — Provably Fair Multiplier</b></summary>

<br/>

**Provably fair commit-reveal RNG** (`src/services/aviator_service.py`):

1. The server generates a 32-byte cryptographic seed — `secrets.token_hex(32)`.
2. A public commitment `server_seed_hash = SHA256(server_seed)` is broadcast during the 6.0s betting window.
3. The crash multiplier is computed deterministically in three steps.

**Step 1 — HMAC digest**

$$
\text{digest} = \text{HMAC-SHA256}(\text{server\_seed},\ \text{round\_id})
$$

**Step 2 — Uniform random value** $r \in [0, 1)$

$$
r = \frac{\text{int}(\text{digest}[0:13],\ 16)}{2^{52}}
$$

**Step 3 — Crash point**

$$
\text{crash\_point} = \max\!\left(1.00,\ \min\!\left(\text{round}\!\left(\frac{1 - \text{house\_edge}}{1 - r},\ 2\right),\ \text{max\_cap}\right)\right)
$$

4. On crash, `server_seed` is revealed via `GET /api/aviator/round/{round_id}/verify` and over WebSocket, enabling instant independent verification.

**Growth curve & broadcast** — the live multiplier

$$
m(t) = \min\!\left(e^{0.15t},\ \text{crash\_point}\right)
$$

is broadcast to all connected clients over `/ws/aviator` every 100ms (`_AVIATOR_TICK_SECONDS`).

**Dual betting decks** — players place two simultaneous, independent wagers per round (`bet_slot` 1 and `bet_slot` 2), each with its own auto-cashout target.

**Server-side auto-cashout** — `process_auto_cashouts` runs on every 100ms server tick, crediting payouts the instant a target multiplier is reached — even if the client's connection drops.

</details>

<details>
<summary><b>4. Keno Master — 80-Number Synchronized Lottery</b></summary>

<br/>

- **Deterministic wall-clock cycle** (`src/services/keno_service.py`) — global round IDs are synchronized to UTC epoch time:

$$
\text{round\_id} = \left\lfloor \frac{\text{now\_ms}}{\text{cycle\_ms}} \right\rfloor
$$

$$
\text{cycle\_duration} = \underbrace{60\text{s}}_{\text{Betting}} + \underbrace{40\text{s}}_{\text{Draw}} + \underbrace{6\text{s}}_{\text{Result}} = 106\text{s}
$$

- **Draw mechanics** — once the betting window closes, 20 unique winning numbers from 1–80 are drawn via `secrets.SystemRandom().sample(range(1, 81), 20)`.

- **Exact hypergeometric distribution math** — paytables are tuned to exact probabilities using the hypergeometric PMF:

$$
P(\text{hits} = k) = \frac{\dbinom{K}{k}\dbinom{80-K}{20-k}}{\dbinom{80}{20}}
\qquad K = \text{player picks}, \quad k = \text{matches}
$$

- **Limits & safeguards** — maximum 5 tickets per player per round; 10,000 ETB maximum payout per ticket.

</details>

---

## 🏗️ Visual Architecture & System Topology

```mermaid
flowchart TB
    subgraph Clients["Client & Edge Interaction Layer"]
        TMA["Telegram Mini App<br/>Vanilla ES6+ / HTML5 / Canvas"]
        WEB["Standard Web Browser<br/>Desktop / Mobile"]
        TG_CHAT["Telegram Bot Chat<br/>@safari_bingo_bot"]
        EXT_BOT["Puppeteer Simulation Bot<br/>aviator-bot / Headless Chrome"]
    end

    subgraph Ingress["Edge Gateway & Ingress Topology"]
        CF["Cloudflare Zero-Trust Tunnel<br/>safari.yonasgr.me"]
        CADDY["Caddy 2 Reverse Proxy<br/>Auto Let's Encrypt TLS / HTTP-3 QUIC"]
    end

    subgraph CorePlatform["Safari Application Core — :8000"]
        FASTAPI["FastAPI ASGI Engine v4.0.0<br/>lifespan · background tasks · CORS"]

        subgraph Routers["API Routers & WebSockets"]
            R_AUTH["/api/auth & /api/link"]
            R_BINGO["/api/session & /ws/{room_id}"]
            R_SLOTS["/api/slots"]
            R_AVIATOR["/api/aviator & /ws/aviator"]
            R_KENO["/api/keno"]
            R_WALLET["/api/wallet — Cashier"]
            R_ADMIN["/admin — Operations API"]
        end

        subgraph BackgroundLoops["Asyncio Background Event Loops"]
            LOBBY_TASK["Bingo Lobby Countdown<br/>30s Timer → Atomic Charge"]
            DRAW_TASK["Bingo Auto-Draw Task<br/>2s Interval → Auto Claim"]
            AVIATOR_TASK["Aviator Round Task<br/>0.1s Tick → Auto Cashout"]
        end

        subgraph ServiceMesh["Core Business Logic Services"]
            SRV_GAME["Game & Room Service"]
            SRV_SLOTS["Slots Engine Service"]
            SRV_AVIATOR["Aviator Engine Service"]
            SRV_KENO["Keno Engine Service"]
            SRV_WALLET["Wallet & Cashier Service"]
            SRV_BOT["50-Player Bot Rotation Service"]
            SRV_SMS["SMS Receipt Parser"]
            SRV_STORAGE["Screenshot Storage Service"]
        end

        subgraph BotWorker["Telegram Bot Worker"]
            BOT_ENGINE["python-telegram-bot v20.x<br/>Long-Polling / WebApp Menu / Cashier Alerts"]
        end
    end

    subgraph Persistence["Persistence & External Cloud Services"]
        PG[("PostgreSQL 16<br/>asyncpg Pool: 2-30 conns / JSONB")]
        AZURE[("Azure Blob Storage<br/>receipts / screenshots")]
        LOCAL_DISK[("Local Disk Fallback<br/>/app/uploads/deposits")]
        TG_API["Telegram Bot API<br/>Cashier Decision Push Alerts"]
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
    participant TG as Telegram Admin Chat

    Note over Player, WS: 1. Authenticated WebSocket Ingress
    Player->>WS: Connect (Sec-WebSocket-Protocol: tg.<base64_init_data>)
    WS->>API: Validate HMAC-SHA256(WebAppData, bot_token)
    API-->>WS: Handshake accepted — connection registered

    Note over Player, DB: 2. Aviator Dual-Bet & Real-Time Flight Loop
    API->>WS: Broadcast round_waiting (6s window, SHA256(seed) hash)
    Player->>API: POST /api/aviator/bet (Slot 1: 50 ETB @ 2.00x · Slot 2: 100 ETB)
    API->>DB: Escrow wagers from wallet balance
    API->>WS: Broadcast round_started (takeoff)

    loop Every 100ms server tick
        API->>API: Calculate m(t) = exp(0.15 * t)
        API->>WS: Broadcast tick (multiplier: 1.25x, 1.50x, 2.00x ...)
        alt Multiplier reaches 2.00x target
            API->>DB: Auto-cashout Slot 1 → credit 100 ETB to won_balance
            API->>WS: Broadcast cashed_out (Slot 1 won 100 ETB)
        end
    end

    Player->>API: POST /api/aviator/cashout (Slot 2 @ 2.80x, manual)
    API->>DB: Credit 280 ETB to won_balance
    API->>WS: Broadcast cashed_out (Slot 2 won 280 ETB)

    API->>API: Crash multiplier reached (e.g. 3.45x)
    API->>WS: Broadcast crashed ("Flew away!" + plaintext server_seed)
    Note over Player: Player verifies SHA256(server_seed) == pre-round hash

    Note over Player, TG: 3. Cashier Deposit & Admin Push Workflow
    Player->>API: POST /api/wallet/deposit (Telebirr screenshot + SMS URL)
    API->>API: Validate image magic bytes & check duplicate SMS URL
    API->>DB: Store pending deposit transaction
    API->>TG: Send Telegram alert with inline buttons [Approve] / [Reject]
    Note over TG: Admin inspects screenshot and taps Approve
    TG->>API: Callback topup_approve_{tx_id}
    API->>DB: Atomically credit balance & mark transaction approved
    API->>Player: Push instant balance update notification
```

---

## 🛡️ Security, Identity & Anti-Laundering Governance

```mermaid
flowchart LR
    subgraph T1["🔑 Player Integrity"]
        direction TB
        A1["Telegram HMAC-SHA256<br/>initData validation"]
        A2["6-hour freshness TTL"]
        A3["Subprotocol WSS auth"]
        A4["Per-player async lock"]
    end

    subgraph T2["🛡️ Admin Operations 2FA"]
        direction TB
        B1["RFC 6238 TOTP<br/>Google Authenticator"]
        B2["Signed HTTP-only cookie<br/>15-minute expiry"]
        B3["Super-admin bootstrap"]
    end

    subgraph T3["💰 Financial Anti-Laundering"]
        direction TB
        C1["3-tier balance ledger<br/>Real / Won / Bonus"]
        C2["Proportional payouts"]
        C3["SMS URL deduplication"]
        C4["Binary magic-byte check"]
    end

    T1 -.Zero-Trust.- T2 -.Zero-Trust.- T3
```

<details open>
<summary><b>1. Telegram Cryptographic Identity Verification</b></summary>

<br/>

Every player request (REST or WebSocket) is authenticated via Telegram WebApp `initData` (`src/core/telegram_auth.py`):

$$
\text{secret}_{\text{key}} = \text{HMAC-SHA256}(\text{"WebAppData"},\ \text{bot}_{\text{token}})
$$

$$
\text{calculated}_{\text{hash}} = \text{HMAC-SHA256}(\text{secret}_{\text{key}},\ \text{data}_{\text{check-string}})
$$

- Requests where `calculated_hash != hash` are immediately rejected with `401 Unauthorized`.
- `auth_date` must be within `TELEGRAM_INIT_DATA_MAX_AGE_SECONDS` (default 21,600s / 6 hours) to prevent signature replay attacks.
- WebSockets authenticate via the subprotocol header `Sec-WebSocket-Protocol: tg.<base64url_init_data>`.

</details>

<details>
<summary><b>2. Admin Operations 2FA & Session Security</b></summary>

<br/>

Admin operations (`/admin`) are isolated from standard authentication (`src/core/admin_auth.py`):

- Mandatory **RFC 6238 TOTP Two-Factor Authentication** using per-administrator Base32 keys (`ADMIN_TOTP_SECRETS`).
- Successful authentication issues an HMAC-SHA256-signed `admin_session` cookie (`HttpOnly; Secure; SameSite=Strict`) with a strict 15-minute lifetime.
- Role-Based Access Control (RBAC) separates standard operators (cashier approvals, game viewing) from Super Administrators (RTP configuration, loss limits, admin creation).

</details>

<details>
<summary><b>3. Dual Real/Bonus Wallet Isolation & Anti-Laundering</b></summary>

<br/>

To prevent abuse of promotional registration and deposit bonuses, the platform enforces a strict three-tier ledger (`src/services/wallet_service.py`):

| Balance | Meaning |
|:--|:--|
| `balance` | Total combined funds available for wagering (`real_balance + won_balance`) |
| `won_balance` | Genuine gameplay winnings — **the only balance eligible for withdrawal** |
| `bonus_balance` | Non-withdrawable promotional funds, usable only for gameplay |

**Proportional payout rule** — in Bingo and Slots, winnings from stakes funded partially or fully with bonus credits are credited back in exact proportion to the stake's funding source. Bonus credits can never be converted into cash without legitimate winning gameplay.

</details>

<details>
<summary><b>4. Cashier Deduplication & Image Validation</b></summary>

<br/>

- **Duplicate deposit prevention** — SMS confirmation URLs extracted from payment receipts are indexed with a unique constraint on `transactions.payment_verification_url`; replays of the same transaction code are blocked automatically.
- **Strict image validation** (`src/api/dependencies.py`) — receipt uploads are inspected for binary magic bytes (`\xFF\xD8\xFF` for JPEG, `\x89PNG` for PNG, `RIFF....WEBP` for WebP) with a strict 6MB size limit.

</details>

---

## 📱 Frontend Applications & Admin Operations Suite

| Route | Application | Description |
|:--|:--|:--|
| 🎮 `/app` | Game Selection Hub | Central casino lobby, unified balance, cashier, referral drawer |
| 🎲 `/bingo` | Ethio Bingo Room | 75-ball multiplayer room, 250 cartelas, real-time audio & caller |
| 🎰 `/slots` | Fruit Reels Slots | 3×3 video slot, 5 paylines, decelerating reels, jackpot fanfare |
| ✈️ `/aviator` | Aviator Crash | 60fps Canvas trajectory, dual betting panels, live social bets |
| 🎱 `/keno` | Keno Master | 80-ball lottery board, live community picks, 106s synced clock |
| 🛠️ `/admin` | Admin Operations Center | 11-module operator command center & real-time cashier dashboard |

<br/>

<details open>
<summary><b>1. Six Jinja2 HTML5 Frontend WebApps</b></summary>

<br/>

The client suite is built with clean, dependency-free vanilla ES6+ JavaScript, CSS3, and HTML5 templates served directly by FastAPI's Jinja2 engine:

1. **`/app`** — `src/templates/index.html` + `src/static/js/gameselect.js`
   Central gaming lobby with active player counts, user balance breakdown (Real / Withdrawable / Bonus), a deposit modal with Telebirr/CBE account selectors and receipt uploader, a withdrawal request modal, transaction history ledger, and a referral link generator.

2. **`/bingo`** — `src/templates/bingo.html` + `src/static/js/app.js`
   75-ball live multiplayer Bingo room with a 250-cartela selection grid, 30s countdown bar, real-time ball-caller strip, card auto-daubing, and server-validated winning-claim celebrations.

3. **`/slots`** — `src/templates/fruitslots.html` + `src/static/js/fruitslots.js`
   3×3 video slot machine with authentic decelerating reel animations, SVG payline overlays, partial shell-match scoring, audio effects, and coin bet selectors (5–500 ETB).

4. **`/aviator`** — `src/templates/aviator.html` + `src/static/js/aviator.js`
   60fps HTML5 Canvas flight-curve rendering, a live multiplier ticker, dual independent betting decks with auto-cashout switches, a live social bets feed, and a SHA-256 fairness verifier modal.

5. **`/keno`** — `src/templates/keno.html` + `src/static/js/keno.js`
   80-number board with 1–10 number selection, quick-pick generator, live community pick counters, 20-ball draw animation, and a hypergeometric payout paytable.

6. **`/admin`** — `src/templates/admin.html` + `src/static/js/admin.js`
   11-module operations suite secured with TOTP 2FA.

</details>

<details>
<summary><b>2. Telegram Bot Concierge</b> — <code>src/bot/telegram_bot.py</code></summary>

<br/>

- **Commands** — `/start` `/help` `/play` (launches Mini App) `/balance` `/topup` `/withdraw` `/referral` `/pending` `/report` `/admin` `/broadcast` `/cancelbroadcast` `/keno` `/link`
- **Contact-sharing registration** — seamless phone-number onboarding via `KeyboardButton(request_contact=True)`, linking Telegram accounts to mobile payment rails.
- **Telegram cashier push alerts** — instant notifications to `ADMIN_CHAT_ID` with receipt images and inline action buttons (`topup_approve_*`, `topup_reject_*`, `withdraw_approve_*`, `withdraw_reject_*`).

</details>

<details>
<summary><b>3. Admin Operations Command Center (11 Modules)</b></summary>

<br/>

| Module | Capability |
|:--|:--|
| Overview Dashboard | Real-time summary of active Bingo rooms, Aviator multipliers, live players, 24h transaction volume |
| Deposit Review Queue | Receipt screenshot zoom, extracted SMS transaction codes, 1-click approvals |
| Withdrawal Processing | Verified player names, phone numbers, and payment-rail dispatching |
| Game Operations Manager | Live Bingo room inspection with emergency cancellation and automated stake refunding |
| Player Registry | Searchable directory with wallet inspection (Real / Won / Bonus), manual adjustments, ban controls |
| 30-Day Economy Analytics | Revenue charts — gross deposits vs. withdrawals vs. net house margin |
| Broadcast Dispatcher | Rate-limited Telegram broadcasts with photo support, inline buttons, delivery telemetry |
| System Settings & Risk Controls | Per-game RTP sliders, house-edge percentages, stake tiers, rolling daily loss limits |

</details>

---

## 📚 Complete Documentation Index

The repository maintains **23 verified Markdown documents** covering engineering specifications, mathematical models, operational runbooks, and design systems.

<details open>
<summary><b>Show the full documentation index</b></summary>

<br/>

| Document | Category | Scope & Key Content | Audience |
|:--|:--|:--|:--|
| [`README.md`](README.md) | Portal | Root documentation portal, system topology, engine matrices, deployment guide | All Developers & Operators |
| [`API_REFERENCE.md`](API_REFERENCE.md) | Technical Spec | Full REST API & WebSocket specification for sessions, wallets, cartelas, admin endpoints | Backend Developers, Integrators |
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | DevOps | Production hosting: Docker Compose, AWS EC2, Caddy SSL, cloud providers | DevOps, Sysadmins |
| [`ETHIO_BINGO_GUIDE.md`](ETHIO_BINGO_GUIDE.md) | Gameplay | 75-ball rules, 250-cartela layout, winning patterns, hosting instructions | Players, Operators |
| [`SAFRIC_BINGO_GUIDE.md`](SAFRIC_BINGO_GUIDE.md) | Gameplay | Player/operator manual under the Safric Bingo brand identity | Players, Operators |
| [`PRODUCT.md`](PRODUCT.md) | Strategy | Product requirements, Ethiopian user persona, mobile constraints, WCAG AA rules | Product Managers, Designers |
| [`DESIGN.md`](DESIGN.md) | UI/UX | "The Community Board" visual concept, OKLCH color tokens, component specs | Frontend Engineers, Designers |
| [`GAME_SYSTEM_ANALYSIS.md`](GAME_SYSTEM_ANALYSIS.md) | Engineering | Deterministic cartela generation math, seeded Fisher-Yates draw loops, concurrency locks | Architects, Security Auditors |
| [`FRUIT_REELS_RTP_GUIDE.md`](FRUIT_REELS_RTP_GUIDE.md) | Math / Economics | 3×3 slot model: paytables, wild substitution, Monte Carlo simulations, presets | Economists, Operators |
| [`FRUIT_REELS_TEST_DATA_CLEANUP.md`](FRUIT_REELS_TEST_DATA_CLEANUP.md) | Runbook | SQL runbook for purging test spins, resetting admin wallets, verifying clean metrics | DBAs, Operators |
| [`MIGRATING_TO_SUPABASE.md`](MIGRATING_TO_SUPABASE.md) | Database | Firestore → PostgreSQL migration architecture, connection pooling, JSONB codecs | DBAs, Backend Developers |
| [`AZURE_STORAGE_SETUP.md`](AZURE_STORAGE_SETUP.md) | Cloud Storage | Provisioning Azure Blob Storage for persistent cashier receipt uploads | DevOps, Cloud Engineers |
| [`SECURITY_AUDIT.md`](SECURITY_AUDIT.md) | Security | Audit findings: CORS lockdown, initData replay protection, rate limiting | Security Engineers |
| [`INCIDENT_RESPONSE.md`](INCIDENT_RESPONSE.md) | Security | Emergency containment runbook and mandatory TOTP 2FA setup guide | Sysadmins, Operators |
| [`IMPECCABLE_AUDIT.md`](IMPECCABLE_AUDIT.md) | Quality | Frontend audit: ARIA attributes, DOM optimization, tactile touch states, performance | Frontend Engineers |
| [`PROJECT_SUMMARY.md`](PROJECT_SUMMARY.md) | Historical | Summary of the initial development phase and original Firestore prototype | Historical Reference |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Governance | Contribution guidelines, code standards, PEP 8, Git branching, test requirements | Open Source Contributors |
| [`aviator-bot/ReadMe.md`](aviator-bot/ReadMe.md) | Automation | Standalone Puppeteer/Node.js automated betting harness and strategy evaluator | Test Engineers |
| [`slot-game/readme.md`](slot-game/readme.md) | Prototyping | Standalone TypeScript / PixiJS Fruit Reels prototype and Jest test harness | Game Developers |
| [`backups/admin-panel-pre-rebuild/README.md`](backups/admin-panel-pre-rebuild/README.md) | Archival | Legacy admin panel code preserved prior to modernization (`4abb2a32`) | Archival Reference |
| [`design-concepts/admin-panel/README.md`](design-concepts/admin-panel/README.md) | UI/UX | Visual prototypes for operator dashboard layouts and cashier workflows | UI/UX Designers |
| [`design-concepts/bingo-room-selection/README.md`](design-concepts/bingo-room-selection/README.md) | UI/UX | Amharic visual design concepts for mobile Bingo room selection | UI/UX Designers |
| [`design-concepts/game-selection/README.md`](design-concepts/game-selection/README.md) | UI/UX | Exploration prototypes for the multi-game social casino lobby | UI/UX Designers |

</details>

---

## 🚀 Deployment & Environment Setup Guide

<details open>
<summary><b>1. Local Development Quickstart</b></summary>

<br/>

**Prerequisites**

| Requirement | Notes |
|:--|:--|
| 🐍 Python 3.11+ | Core application runtime |
| 🟢 Node.js 20+ | Asset minification via `esbuild` |
| 🐘 PostgreSQL 16 | Local instance or hosted [Supabase](https://supabase.com) |
| 🤖 Telegram Bot Token | Issued by [@BotFather](https://t.me/botfather) |

**Setup**

```bash
# 1. Clone the repository
git clone https://github.com/YonasGr/bingo.git
cd bingo

# 2. Create and activate a Python virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 4. Configure local environment variables
cp .env.example .env
# Edit .env with your TELEGRAM_BOT_TOKEN, DATABASE_URL, and SECRET_KEY

# 5. Apply the baseline schema and incremental migrations
psql "$DATABASE_URL" -f supabase/schema.sql
for file in supabase/migrations/*.sql; do
    psql "$DATABASE_URL" -f "$file"
done

# 6. Verify the live database connection & repositories
python scripts/verify_supabase_repositories.py
python scripts/verify_supabase_e2e.py

# 7. Start the local development server (dual mode: bot + FastAPI)
python main.py
```

</details>

<details>
<summary><b>2. Production Docker & Caddy Deployment (AWS EC2)</b></summary>

<br/>

The production stack runs on AWS EC2, orchestrated via `docker-compose.production.yml` and fronted by Caddy 2 for automatic TLS certificate provisioning:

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

**Production architecture topology**

| Container | Role |
|:--|:--|
| `bingo-api` (`api:8000`) | Multi-stage build running FastAPI via Uvicorn with automated healthchecks on `http://localhost:8000/health` |
| `bingo-bot` (`bot`) | Independent container running the Telegram long-polling worker |
| `bingo-caddy` (`caddy:80/443`) | Caddy 2 reverse proxy with automatic Let's Encrypt certificates, routing `safari.yonasgr.me → api:8000` with HTTP/3 support |

Run `./scripts/rebuild.sh` for a **zero-downtime rolling reload** — it injects cache-busting version headers, rebuilds images, and restarts services cleanly.

</details>

<details>
<summary><b>3. Database Operations & Migration Registry</b></summary>

<br/>

The platform manages database DDL through an idempotent baseline schema and 14 sequential SQL migrations:

```bash
# Export / migrate database from source to target
SOURCE_DB_URL="postgresql://..." LOCAL_URL="postgresql://..." ./scripts/migrate_db.sh

# Run an automated compressed backup with 14-day rotation
./scripts/backup_local_db.sh
```

**Migration registry** — `supabase/migrations/`

| # | Migration | Purpose |
|:--|:--|:--|
| 1 | `20260721_bonus_withdrawal_guard.sql` | Prevents non-withdrawable bonus balances from being paid out |
| 2 | `20260722_enforce_two_player_minimum.sql` | Enforces `min_players_to_start >= 2` in `system_settings` |
| 3 | `20260723_add_sms_verification_to_transactions.sql` | Adds SMS receipt verification URL and deduplication indexing |
| 4 | `20260724_add_bot_players_system.sql` | Introduces the `bot_players` table and bot flags |
| 5 | `20260725_add_fruit_slots.sql` | Introduces `slots_settings`, `slots_wallets`, `slot_spins` |
| 6 | `20260726_add_bot_rotation_tracking.sql` | Adds a `last_played_at` index on `bot_players` for fair rotation |
| 7 | `20260726_prize_pool_funding_split.sql` | Adds `prize_pool_real` / `prize_pool_bonus` tracking to `game_rooms` |
| 8 | `20260726_slots_ruleset_v2.sql` | Calibrates symbol weights and paytables for Fruit Reels v2 |
| 9 | `20260727_add_keno.sql` | Adds `keno_settings`, `keno_wallets`, `keno_rounds`, `keno_tickets` |
| 10 | `20260804_set_keno_bet_window_60_seconds.sql` | Sets the standard Keno betting window to 60 seconds |
| 11 | `20260806_add_aviator.sql` | Adds `aviator_settings`, `aviator_rounds`, `aviator_bets` with SHA-256 hash chains |
| 12 | `20260807_aviator_dual_bets.sql` | Adds `bet_slot` support for dual independent betting panels |
| 13 | `20260810_add_keno_max_payout_and_ticket_limits.sql` | Adds a 10,000 ETB payout limit and 5-ticket cap for Keno |
| 14 | `20260811_add_stop_loss_and_presets.sql` | Introduces configurable stop-loss and daily loss limits across games |

</details>

<details>
<summary><b>4. Environment Variables Reference</b></summary>

<br/>

| Variable | Type | Default | Required | Purpose & Production Notes |
|:--|:--|:--|:--|:--|
| `DATABASE_URL` | String | *none* | **Yes** | PostgreSQL connection URI (e.g. Supabase pooler on port `6543`) |
| `TELEGRAM_BOT_TOKEN` | String | *none* | **Yes** | Telegram Bot API token issued by `@BotFather` |
| `TELEGRAM_BOT_USERNAME` | String | `""` | No | Bot username without `@` (e.g. `safari_bingo_bot`) for deep links |
| `PUBLIC_BASE_URL` | String | `http://localhost:8000` | **Yes** | Public HTTPS root domain (e.g. `https://safari.yonasgr.me`) |
| `SECRET_KEY` | String | *none* | **Yes** | Cryptographic secret for signing admin cookies and session tokens |
| `ADMIN_TOTP_SECRETS` | String | `""` | **Yes** (prod) | Mapping of admin IDs to Base32 seeds (`ID:SEED,ID2:SEED2`) for 2FA |
| `SUPER_ADMIN_TELEGRAM_ID` | String | `None` | No | Numeric Telegram ID of the initial Super Admin bootstrapped on startup |
| `ADMIN_CHAT_ID` | String | `None` | No | Telegram Chat/Group ID for cashier deposit alerts |
| `DB_POOL_MIN_SIZE` | Integer | `2` | No | Minimum asyncpg database connections in the pool |
| `DB_POOL_MAX_SIZE` | Integer | `30` | No | Maximum asyncpg database connections in the pool |
| `DB_COMMAND_TIMEOUT_SECONDS` | Float | `15.0` | No | Query execution timeout, in seconds |
| `DB_USE_PREPARED_STATEMENTS` | Boolean | `False` | No | `False` for PgBouncer / Supabase pooler; `True` for direct Postgres |
| `APP_ENV` | String | `"development"` | No | Environment mode (`development` or `production`) |
| `DEBUG` | Boolean | `False` | No | Enables FastAPI auto-reload and verbose logging |
| `AZURE_STORAGE_CONNECTION_STRING` | String | `None` | No | Azure Blob Storage connection string for payment receipt screenshots |
| `AZURE_STORAGE_CONTAINER_NAME` | String | `"screenshots"` | No | Blob container name in the Azure Storage account |

</details>

---

## 🧪 Testing & Quality Assurance

```bash
# 1. Run all unit and integration tests (21 test modules, 170 tests)
pytest -v

# 2. Run test coverage analysis
pytest --cov=src --cov-report=term-missing

# 3. Execute live repository integration tests against PostgreSQL
DATABASE_URL="postgresql://user:pass@localhost:5432/bingo_test" \
  python scripts/verify_supabase_repositories.py

# 4. Execute an end-to-end game simulation test against PostgreSQL
DATABASE_URL="postgresql://user:pass@localhost:5432/bingo_test" \
  python scripts/verify_supabase_e2e.py

# 5. Execute the slot engine tests in the standalone submodule
cd slot-game && npm test && cd ..
```

<div align="center">

[![Tests](https://img.shields.io/badge/tests-170%20passed%20(100%25)-4c1?style=flat-square&logo=pytest&logoColor=white)](#)
[![Modules](https://img.shields.io/badge/test%20modules-21-informational?style=flat-square)](#)

</div>

---

## 🤝 Contributing

Contributions are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) for code standards (PEP 8, `black`, `flake8`, `mypy`), Git branching conventions, and test requirements before opening a pull request.

---

<div align="center">

**Safari Games Platform** — *Engineered for Scale, Security, and Fair Play.*

Licensed under the [MIT License](LICENSE).

<sub>Made with 🦁 for the Ethiopian mobile gaming community.</sub>

</div>
