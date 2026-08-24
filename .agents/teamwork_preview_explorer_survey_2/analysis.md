# Technical Analysis: Frontend Applications, Telegram Bots, Admin Dashboards, and UI/UX Player Interaction Flows

## Executive Summary
This report provides a complete architectural and technical survey of the client-side applications, Telegram bots, admin consoles, and real-time interaction flows in the Safric Bingo / Safari Games repository. The platform consists of a unified multi-game ecosystem deployed as Telegram Mini Apps (HTML5/CSS3/Vanilla ES6+ JS) served by FastAPI/Jinja2, supported by a Python long-polling Telegram bot (`python-telegram-bot`), a 50-bot simulation engine, an Aviator automated browser testing bot, and an operations command center.

---

## 1. Frontend Application Inventory

The frontend architecture uses a Single-Page / Multi-Page hybrid model served by FastAPI templates (`src/templates/`) and static assets (`src/static/`):

| Application | Entry Route | Jinja Template | Client Script | Stylesheet | Description |
|---|---|---|---|---|---|
| **Safari Games Hub / Lobby** | `/app` | `src/templates/index.html` | `src/static/js/gameselect.js` | `src/static/css/gameselect.css`, `style.css` | Central game selection portal, global wallet balances (Real/Won/Bonus), quick deposit/withdraw modals, transaction history, referral drawer, and profile manager. |
| **Safric Bingo** | `/bingo` | `src/templates/bingo.html` | `src/static/js/app.js` | `src/static/css/style.css` | 75-ball live multiplayer Bingo with 3 room tiers (`real_10`, `real_50`, `bonus`), cartela grid selection (1–250), 30s countdown, real-time ball caller, auto-bingo engine, and winner celebration overlay. |
| **Fruit Reels Slots** | `/slots` | `src/templates/fruitslots.html` | `src/static/js/fruitslots.js` | `src/static/css/fruitslots.css` | 3×3 classic video slot machine with 5 active paylines, coin bet & line steppers, animated reel deceleration, payline SVG overlays, paytable, and spin history. |
| **Aviator Crash Game** | `/aviator` | `src/templates/aviator.html` | `src/static/js/aviator.js` | `src/static/css/aviator.css` | Real-time crash multiplier game powered by HTML5 Canvas (60fps curve render), dual independent betting decks (Slot 1 & Slot 2), auto-cashout, live social bets stream, and provably fair SHA-256 verification. |
| **Keno Master** | `/keno` | `src/templates/keno.html` | `src/static/js/keno.js` | `src/static/css/keno.css` | 80-ball round-based lottery game (1–10 picks, 20 drawn balls), quick-pick generator, shared 60s round clock, multi-ticket tracker, and history/stats panels. |
| **Operations Command Center** | `/admin` | `src/templates/admin.html` | `src/static/js/admin.js` | `src/static/css/admin.css` | Full-stack management console featuring 11 operational tabs (Dashboard, Deposits, Withdrawals, Games, Players, Economy, Referrals, Broadcasts, Payment Methods, Settings, Admins) with TOTP + Telegram auth. |
| **Aviator Bot Dashboard (Standalone)** | `http://localhost:3000` | `aviator-bot/public/index.html` | `aviator-bot/public/script.js` | (inline / bundled) | Standalone Node.js / Puppeteer monitoring and automated betting tool with strategy configuration and live logs. |
| **Design Concept Prototypes** | `file://...` | `design-concepts/*/index.html` | `shared.js` | `shared.css` | Static mockups and UX exploratory prototypes for Admin Panel (5 concepts), Bingo Room Selection (5 concepts), and Game Selection (5 concepts). |

---

## 2. Telegram Bot & Integrations

### 2.1 Bot Engine Architecture
- **Implementation**: `src/bot/telegram_bot.py` (`EthioBingoBot`) utilizing `python-telegram-bot` (v20+ async architecture running a custom event loop compatible with Python 3.12–3.14).
- **Process Entry**: Initialized via `python main.py bot` or `python main.py` (multiprocessing spawn alongside Uvicorn).
- **Persistent Menu Button**: Sets chat menu button to `MenuButtonWebApp(text="Play", web_app=WebAppInfo(url="<PUBLIC_BASE_URL>/app"))`.

### 2.2 Bot Command & Interaction Matrix
| Command / Trigger | Target Audience | Handler Function | Purpose & Workflow |
|---|---|---|---|
| `/start [ref_<tg_id>\|link_<code>]` | Players | `start_command` | Registers/retrieves user, processes deep-linked referral clicks, initiates contact sharing request, awards welcome bonus upon contact receipt, and provides invite sharing link. |
| `/play` | Players | `play_command` | Validates active account standing & minimum stake balance, returns an inline button with `WebAppInfo(url="/app")`. |
| `/balance` | Players | `balance_command` | Displays Real Balance (withdrawable) and Bonus Balance (playable only). |
| `/topup` | Players | `topup_command` | Interactive deposit flow: select payment provider -> amount -> full SMS text pasted -> payment receipt screenshot photo upload -> queue for admin approval. |
| `/withdraw` | Players | `withdraw_command` | Interactive payout flow: select provider -> amount -> payout phone/account -> legal name verification -> queue for admin processing. |
| `/pending` | Admins | `pending_command` | Displays pending deposit screenshots/SMS and withdrawal requests with inline `✅ Approve` / `❌ Reject` buttons. |
| `/report` | Admins | `report_command` | Outputs real-time session telemetry: room states, active players, prize pools, and pending cashier queue lengths. |
| `/admin` | Admins | `admin_command` | Delivers an inline `WebAppInfo(url="/admin")` button to launch the Admin Panel with signed Telegram `initData`. |
| `/keno` | Admins | `keno_command` | Private testing launcher for Keno Master while in `admin_only_mode`. |
| `/broadcast <text> [\| Button \| URL]` | Admins | `broadcast_command` | Sends broadcast messages with optional photo attachments and up to 3 inline URL buttons across all registered users with background rate-limiting and progress tracking. |
| `/cancelbroadcast` | Admins | `cancel_broadcast_command` | Cancels any in-flight broadcast task and resets the progress state. |
| `/link <code>` | Players | `link_command` | Account-linking fallback for browser sessions. |

### 2.3 Simulated Bot Players System
- **Services**: `src/services/bot_service.py` (`BotService`) & `src/repositories/bot_repository.py`.
- **Pool**: 50 pre-seeded Ethiopian persona profiles (realistic Amharic names and Telegram IDs).
- **Behavior**:
  - Automatically joins waiting Bingo rooms (`real_10`, `real_50`, `bonus`) when enabled.
  - Staggered join intervals (1.5s to 6.0s per bot) to simulate natural community arrival.
  - Fair rotation algorithm: prioritizes bots that have not played recently.
  - Automatic pattern verification & claiming when a bot completes a winning cartela line.

---

## 3. UI/UX Game Player Interaction Flows

### 3.1 Safric Bingo (75-Ball Multiplayer)
```
[Game Select /app]
       │
       ▼
[Track Select Screen (/bingo)] ── Select Track: Real 10 ETB / High Stakes 50 ETB / Bonus Room
       │
       ▼
[Lobby View: Cartela Picker] ── Grid of 250 numbers (Available, Taken by other, Selected by me)
       │                        └── Max 2 cartelas per player. 30s Countdown triggered on 1st pick.
       ▼
[Lobby Lock Window] ── Last 5s before start: Cartela selection/release locked.
       │
       ▼
[Charge & Start Game] ── Backend debits stake ({10, 50} ETB real or 10 ETB bonus)
       │                 └── If balance insufficient, player is dropped; if 0 players, room resets.
       ▼
[Live Game Running View]
  ├── Caller Display: Ball call animation (e.g., "B12", "I25", "N38", "G55", "O72") every 4 seconds.
  ├── Ball History Strip: Last 20 drawn numbers in reverse chronological order.
  ├── Player Cards Grid: 5x5 Bingo matrix (B-I-N-G-O columns, center ★ FREE space).
  ├── Manual Dabbing / Auto-Bingo:
  │     ├── Manual: Tap called cell to mark (validates against server called list).
  │     └── Auto-Bingo: System auto-claims immediately upon valid pattern completion.
  └── Claim Verification: Pattern verified (Horizontal, Vertical, Diagonal, 4 Corners, Full House).
       │
       ▼
[Winner Celebration Overlay]
  ├── Confetti animation, winner name, winning cartela grid display, and payout amount.
  └── "Go to Lobby" button advances player to the next waiting room session.
```

### 3.2 Fruit Reels Slots (3×3 Video Slot)
```
[Fruit Slots Screen (/slots)]
       │
       ▼
[Bet Control Deck]
  ├── Coin Bet Selector: Stepper toggles between [5, 10, 20, 50, 100] ETB.
  ├── Active Lines Selector: 1 to 5 paylines (Top, Middle, Bottom, Diagonal Down, Diagonal Up).
  └── Total Bet Display = Coin Bet × Active Lines (e.g. 10 ETB × 3 lines = 30 ETB).
       │
       ▼
[SPIN Button Pressed]
  ├── Optimistic UI lock & Spin sound (`spin.mp3`) triggered.
  ├── Atomic POST `/api/slots/spin` calculates server-side RNG grid & debits wallet.
  ├── Staggered 3-Column Deceleration Animation:
  │     ├── Column 1 stops at ~1.15s (Plays `per-column-stop.mp3` + Light Haptic)
  │     ├── Column 2 stops at ~2.30s (Plays `per-column-stop.mp3` + Light Haptic)
  │     └── Column 3 stops at ~3.45s (Plays `per-column-stop.mp3` + Cuts spin audio)
  │
  ├── Outcome Handling:
  │     ├── WIN: Sequential SVG line highlights (`per-line-win.mp3`), Wild pulses, Jackpot audio (`jackpot.mp3`).
  │     └── NO WIN: Result banner (`no-win.mp3`) with 1.75s recovery window.
  └── Instant balance update (Real/Won/Bonus balances).
```

### 3.3 Aviator (Real-Time Crash Game)
```
[Aviator Flight Arena (/aviator)]
       │
       ├── Phase: WAITING (Betting Window, e.g., 6 seconds)
       │     ├── Animated horizontal progress bar filling up.
       │     ├── Dual Bet Cards (Panel 1 & Panel 2) accept bets independently.
       │     ├── Options: Manual Bet / Auto Bet / Auto Cashout Multiplier (e.g., 2.00x).
       │     └── Preset buttons (+10, +50, +100, +500 ETB) or custom stepper.
       │
       ├── Phase: RUNNING (Plane Takeoff & Curve Rendering)
       │     ├── 60fps HTML5 Canvas rendering plane trajectory and particle exhaust.
       │     ├── Live multiplier counter: M(t) = exp(growth_rate * t).
       │     ├── Live WebSocket tick updates every 100ms.
       │     ├── Dual "Cash Out" buttons glow gold with live payout amount: (Stake × M).
       │     ├── Real-time Auto-Cashout trigger when M >= Target Multiplier.
       │     └── Social Bets Stream updates live with community bets and cashout events.
       │
       └── Phase: CRASHED ("FLEW AWAY!")
             ├── Plane accelerates off screen (`flew-away.mp3` sound + screen shake).
             ├── "FLEW AWAY at X.XXx" banner displayed.
             ├── Multiplier appended to top History Strip.
             ├── Pauses for crashed duration (3s) before transitioning to next WAITING phase.
             └── Provably Fair modal enables cryptographic seed hash verification.
```

### 3.4 Keno Master (80-Ball Lottery)
```
[Keno Screen (/keno)]
       │
       ├── Betting Open (60s Window)
       │     ├── 80-number grid: Player selects 1 to 10 numbers (or taps "Quick Pick").
       │     ├── Live odds and dynamic potential multiplier table based on pick count.
       │     ├── Bet per ticket stepper -> Tap "BET" to generate ticket.
       │     └── "Other Players This Round" shows live community picks in real time.
       │
       ├── Drawing Phase (20 Numbers Drawn)
       │     ├── 20 balls revealed sequentially with countdown intervals.
       │     ├── Number cells illuminate on the 80-board (Green = Match/Hit, Gray = Drawn).
       │     └── Active tickets calculate hit count in real time.
       │
       └── Result Pause (6s)
             ├── Winning tickets credited according to paytable multiplier.
             └── Automatic transition to next round.
```

---

## 4. Cashier, Wallet, and Admin Operations

### 4.1 Cashier Deposit & Withdrawal Workflows
- **Deposit Flow**:
  1. User selects active payment method (Telebirr, CBE Birr, etc.) in `/app` or via Telegram bot `/topup`.
  2. Copies account number using tap-to-copy element.
  3. Enters amount, pastes incoming provider SMS confirmation text, and attaches a screenshot.
  4. Server extracts transaction verification URLs (e.g. Telebirr receipt links), validates deduplication, saves screenshot (`/api/admin/uploads/{uuid}.jpg`), and sets status to `pending`.
  5. Admin reviews deposit via Admin Panel (`/admin`) or Telegram `/pending` and approves/rejects with a single click.
  6. On approval, real wallet balance is credited and player receives instant Telegram notification.
- **Withdrawal Flow**:
  1. User requests withdrawal from `won_balance` only (deposited funds are playable, not directly withdrawable to prevent laundering).
  2. Enters amount (within min/max limits), saved account address/phone number, and legal recipient name.
  3. Admin inspects request in the withdrawal queue, executes manual bank transfer, and marks "Paid".
  4. On rejection, requested funds are refunded back to player's `won_balance`.

### 4.2 Admin Panel Modules (`/admin`)
1. **Overview / Dashboard**: Live game room state, player counts, prize pools, pending deposit/withdrawal queues, and 3-game performance snapshots.
2. **Deposit Review**: Filterable queue (`pending`, `approved`, `rejected`), screenshot preview modal, SMS verification link inspector, and single-click approval.
3. **Withdrawal Review**: Player payout queue with recipient legal names, phone numbers, and approve/reject actions.
4. **Game Operations**: Multi-game audit panels for Bingo rooms (with instant termination & refund button), Fruit Slots spin ledger, Keno tickets, and Aviator bets.
5. **Player Directory**: Searchable user table with wallet breakdown (Real, Won, Bonus, Lifetime In), ban/unban controls, and manual balance adjustment.
6. **Economy & Analytics**: 30-day revenue charts (deposits vs. withdrawals vs. payouts), net house margin, top depositors, and top winners.
7. **Referral Programme**: Track inviter networks, referral caps, and bonus distribution statistics.
8. **Broadcast Center**: Live Telegram broadcast composer with photo uploads, custom inline buttons, rate-limited background dispatch, and real-time delivery progress bars.
9. **Payment Methods Management**: CRUD interface for deposit/withdrawal accounts, instructions, active toggles, and display ordering.
10. **System Settings**: Per-game configuration tabs for Safari Bingo, Fruit Reels, Keno Master, and Aviator (bet options, bot automation, RTP presets, house edge %, loss limits).
11. **Admin Access**: Multi-admin RBAC management, promoting super admins, and Telegram ID whitelist.

---

## 5. Client-to-Backend Data Flows & Event Protocols

### 5.1 Authentication & Security Architecture
- **Telegram Mini App Security**: Client requests pass raw Telegram `initData` string via `X-Telegram-Init-Data` header. Backend verifies cryptographic signature (`HMAC-SHA256`) against `TELEGRAM_BOT_TOKEN` in `src/core/telegram_auth.py`.
- **WebSocket Authentication**: Initialized via subprotocol header: `sec-websocket-protocol: tg.<base64url(initData)>`.
- **Admin Authentication**: Two-Factor Authentication combining valid Telegram `initData` + TOTP code (`pyotp`), creating an HTTP-only, secure, `SameSite=Strict` cookie (`admin_session`).

### 5.2 WebSocket Event Protocol Specifications

#### A. Bingo WebSocket (`/ws/{room_id}`)
| Direction | Event Name | Payload Structure | Trigger / Meaning |
|---|---|---|---|
| Client -> Server | `ping` | `{"type": "ping"}` | Client heartbeat check. |
| Server -> Client | `pong` | `{"type": "pong"}` | Heartbeat response. |
| Server -> Client | `countdown_started` | `{"type": "countdown_started", "seconds": 30}` | Fired when the 1st cartela in a waiting room is reserved. |
| Server -> Client | `player_joined` | `{"type": "player_joined", "player": {"id": "...", "name": "..."}, "taken_cartelas": [12, 45]}` | Broadcast whenever a cartela is picked. |
| Server -> Client | `player_left` | `{"type": "player_left", "player_id": "...", "taken_cartelas": [...]}` | Broadcast when a cartela is released. |
| Server -> Client | `game_started` | `{"type": "game_started", "room_id": "...", "taken_cartelas": [...], "prize_pool": 180}` | Countdown ended; players charged; draw loop begins. |
| Server -> Client | `number_drawn` | `{"type": "number_drawn", "number": 42, "sequence": 14}` | New Bingo ball called every 4 seconds. |
| Server -> Client | `winner_announced`| `{"type": "winner_announced", "player_id": "...", "player_name": "...", "card": {...}, "pattern_name": "a Line", "payout": 180}` | Valid Bingo claimed; prize credited; round concludes. |
| Server -> Client | `round_terminated`| `{"type": "round_terminated", "message": "...", "reason": "Admin termination"}` | Super admin stopped running round; stakes refunded. |

#### B. Aviator WebSocket (`/ws/aviator`)
| Direction | Event Name | Payload Structure | Trigger / Meaning |
|---|---|---|---|
| Server -> Client | `round_waiting` | `{"type": "round_waiting", "round_id": "...", "betting_window_seconds": 6}` | New round created; accepting bets. |
| Server -> Client | `round_started` | `{"type": "round_started"}` | Betting window closed; flight begins. |
| Server -> Client | `tick` | `{"type": "tick", "multiplier": 1.45, "elapsed_seconds": 2.4}` | Broadcast every 100ms during flight. |
| Server -> Client | `bet_placed` | `{"type": "bet_placed", "bet_id": "...", "player_id": "...", "player_name": "...", "stake": 50, "bet_slot": 1}` | Broadcast when any player places a bet. |
| Server -> Client | `cashed_out` | `{"type": "cashed_out", "bet_id": "...", "player_id": "...", "player_name": "...", "multiplier": 2.10, "payout": 105}` | Broadcast when any player successfully cashes out. |
| Server -> Client | `crashed` | `{"type": "crashed", "round_id": "...", "crash_point": 3.42, "server_seed": "..."}` | Flight ended; seed revealed for verification. |

---

## 6. Static Media & Asset Catalog

### 6.1 Audio Assets (`src/static/audio/`)
- `aviator/main-lobby.m4a` — Ambient background synthesizer track for Aviator arena.
- `aviator/flew-away.mp3` — High-velocity whoosh / flew-away sound effect on crash.
- `slots/spin.mp3` — Ambient mechanical reel rolling sound (3.68s duration).
- `slots/per-column-stop.mp3` — Mechanical reel column landing click/thunk (1.09s duration).
- `slots/per-line-win.mp3` — Winning payline chime / coin cascade (1.09s duration).
- `slots/jackpot.mp3` — Celebration fanfare for 3 Wilds / top multiplier (2.11s duration).
- `slots/no-win.mp3` — Soft buzzer for non-winning spins (1.75s duration).

### 6.2 Visual & Graphic Assets (`src/static/img/`)
- **Brand Identity**: `safari-brand-logo.png`, `safari-games-logo.png`, `safari-brand-logo-icon.png`, `safari-brand-logo-trim.png`.
- **Game Logos**: `aviator.png`, `bingo.png`, `fruit-reels.png`, `keno.png`.
- **Payment Providers**: `payment/telebirr.png`, `payment/cbebirr.png`.
- **Slot Reel Symbols** (Nautical / Treasure pixel art): `slots/anchor.png`, `slots/binocular.png`, `slots/chest.png`, `slots/lifebuoy.png`, `slots/logo.png`, `slots/rope.png`, `slots/seastar.png`, `slots/shell.png`, `slots/steeringwheel.png`.

---

## 7. Conclusions & Strategic Synthesis for Root Documentation

1. **Service Topology**: The client architecture is 100% unified under FastAPI at `/app`, with modular standalone game routes (`/bingo`, `/slots`, `/aviator`, `/keno`, `/admin`) sharing a single wallet ledger and authenticated via Telegram `initData`.
2. **Multi-Game Real-Time Delivery**: The platform uses dual-channel communication: WebSockets for sub-second reactive events (`/ws/{room_id}` and `/ws/aviator`) coupled with HTTP polling fallbacks to ensure zero-glitch recovery inside Telegram in-app WebViews.
3. **Operational Robustness**: The repository features an enterprise-grade administration suite with multi-tiered RBAC, automatic stop-loss guards, one-click margin RTP presets, and a background Telegram broadcast engine.
