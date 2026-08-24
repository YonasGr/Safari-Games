# Frontend, Bot UI, Admin Panels, and Player Interaction Flows Analysis

**Generated**: 2026-08-24
**Author**: Explorer 2 (`teamwork_preview_explorer_survey_2_gen2`)
**Scope**: Complete technical exploration of all frontends, Telegram bots, admin/cashier consoles, game UI/UX flows, static/audio assets, WebSocket/REST protocols, and authentication mechanisms across Safric Bingo.

---

## 1. Executive Summary & Application Inventory

The Safari Games platform is structured as a unified **FastAPI backend** serving modular REST APIs and WebSocket endpoints, paired with **vanilla JS / Jinja2 template Mini Apps** tailored for Telegram WebApp SDK embedding, and an **async Telegram Bot** powered by `python-telegram-bot`.

### 1.1 Web Applications & Interfaces

| Application / Route | Primary Template | Frontend Scripts & Styles | Tech Stack | Description |
| :--- | :--- | :--- | :--- | :--- |
| **Game Hub / Lobby** (`/app`) | `src/templates/index.html` | `src/static/js/gameselect.js`<br>`src/static/css/gameselect.css`<br>`src/static/css/style.css` | Vanilla JS, Telegram WebApp SDK, CSS3 Flex/Grid | Central game selection portal, unified wallet balance, deposit/withdrawal modals, transaction history, profile drawer, referral manager. |
| **Safari Bingo** (`/bingo`) | `src/templates/bingo.html` | `src/static/js/app.js`<br>`src/static/css/style.css` | Vanilla JS, WebSockets, Audio/TTS, Telegram SDK | Multiplayer 75-ball bingo across 3 rooms (`real_10`, `real_50`, `bonus`), cartela grid selection (1-250), 30s lobby countdown, live ball drawing, auto-daubing & auto-claim. |
| **Fruit Reels (Slots)** (`/slots`) | `src/templates/fruitslots.html` | `src/static/js/fruitslots.js`<br>`src/static/css/fruitslots.css` | Vanilla JS, HTML5 Audio, SVG Paylines, Telegram SDK | 3×3 video slot machine with 5 paylines, 8 nautical/treasure symbols, WILDs, partial scatter matches, bet steppers, paytable & history modals. |
| **Aviator (Crash)** (`/aviator`) | `src/templates/aviator.html` | `src/static/js/aviator.js`<br>`src/static/css/aviator.css` | HTML5 2D Canvas, Web Audio API, WebSockets, Telegram SDK | Live multiplier flight engine with bezier curve animation, dual betting panels, auto-cashout, live social bet ticker, history strip, and provably fair SHA-256 verifier. |
| **Keno Master** (`/keno`) | `src/templates/keno.html` | `src/static/js/keno.js`<br>`src/static/css/keno.css` | Vanilla JS, Web Audio API, REST Polling, Telegram SDK | 80-number grid (pick 1-10), 20 drawn numbers, live other player picks, dynamic odds/payout tables, 4 tab panels (Game, History, Results, Statistics). |
| **Admin Operations Center** (`/admin`) | `src/templates/admin.html` | `src/static/js/admin.js`<br>`src/static/css/admin.css` | Vanilla JS, TOTP 2FA, Signed Session Cookies, CSS Design System | Full operations suite: Overview dashboard, Deposit & Withdrawal cashier queues, Game manager, Player ledger/bans, 30-day Economy analytics, Broadcast tool, Payment methods, Super-Admin Game Config (RTP & stop-loss). |
| **Standalone Slot Engine** (`slot-game/`) | `slot-game/index.html` | `slot-game/src/rng.ts`<br>`slot-game/main.js` | TypeScript, PixiJS, GSAP, Jest | Reference/standalone client-side slot engine prototype with PixiJS canvas rendering and Jest test suite. |
| **Aviator Automated Bot** (`aviator-bot/`) | `aviator-bot/public/index.html` | `aviator-bot/index.js`<br>`aviator-bot/game/*` | Node.js, Puppeteer, Winston | Standalone automated betting bot for Aviator with strategy presets, Martingale progression, and web monitoring UI. |

---

## 2. Authentication, Session Management & Security Model

```mermaid
sequenceDiagram
    autonumber
    participant TG as Telegram Client / Mini App
    participant API as FastAPI Backend
    participant Auth as Telegram Auth Core
    participant DB as Postgres / Supabase
    
    Note over TG,API: Player Identity Verification
    TG->>API: HTTP Request / WS Handshake with initData
    Note right of TG: Headers: X-Telegram-Init-Data or WS Subprotocol tg.<b64>
    API->>Auth: extract_telegram_id(init_data)
    Auth->>Auth: HMAC-SHA256(bot_token, pairs) == hash & check auth_date age
    Auth-->>API: Validated telegram_id ("123456789")
    API->>DB: Fetch/Create Player (`tg_123456789`)
    API-->>TG: Authorized Response / Real-time Data
```

### 2.1 Telegram Mini App Player Authentication
- **Mechanism**: Every money-moving or state-mutating endpoint invokes `_require_player_identity(player_id, x_telegram_init_data)` (`src/api/dependencies.py:175-188`).
- **Signature Validation**: Implemented in `src/core/telegram_auth.py:42-86`:
  - Parses query string pairs from `X-Telegram-Init-Data`.
  - Derives secret key: `HMAC-SHA256("WebAppData", bot_token)`.
  - Reconstructs sorted check string: `\n`.join(`k=v`).
  - Verifies HMAC digest using constant-time comparison `hmac.compare_digest`.
  - Enforces freshness check on `auth_date` (`MAX_INIT_DATA_AGE_SECONDS`, default configurable in settings).
  - Ensures `player_id` matches `tg_{user.id}`.

### 2.2 WebSocket Authentication Protocol
- In browser environments, custom HTTP headers cannot be set in the standard `WebSocket` constructor.
- The platform uses the standard **`Sec-WebSocket-Protocol` subprotocol handshake**:
  - Client encodes Telegram `initData` in base64url and passes `tg.<encoded_string>` as the WebSocket protocol.
  - Server extracts the token in `/ws/{room_id}` (`src/api/routers/bingo.py:349-359`), decodes and validates via `extract_telegram_id`.
  - Connections with missing or invalid tokens are closed with WebSocket status code `4003` (Forbidden).

### 2.3 Admin Authentication & TOTP 2FA
- **Two-Factor Flow**:
  1. Telegram identity verified via `initData`.
  2. Admin status checked via `AdminService.is_admin(telegram_id)`.
  3. RFC 6238 TOTP authenticator code verified against secret mapped in `settings.admin_totp_secrets` (`src/core/admin_auth.py:31-46`).
- **Session Management**:
  - On successful login, creates a signed session token: `base64url(payload).base64url(HMAC-SHA256(secret_key, payload))`.
  - Payload contains `sub` (admin Telegram ID) and `exp` (`ADMIN_SESSION_TTL_SECONDS = 900` = 15 minutes).
  - Stored in an `admin_session` cookie: `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/admin`.
- **Role Hierarchy**:
  - `Admin`: Can review deposits/withdrawals, inspect game history, search player directory, and trigger broadcasts.
  - `Super Admin`: Granted access to `/api/admin/settings` (RTP, bot limits, game toggles) and `/api/admin/admins` (adding/promoting administrators).

---

## 3. Telegram Bot Architecture & User Interfaces

```mermaid
graph TD
    subgraph Telegram Bot Handlers
        CMD_START["/start (Deep links, Onboarding)"]
        CMD_PLAY["/play / Mini App Button"]
        CMD_BALANCE["/balance"]
        CMD_TOPUP["/topup"]
        CMD_WITHDRAW["/withdraw"]
        CMD_REF["/referral"]
        CMD_ADMIN["/admin / /pending / /report"]
        CMD_BROADCAST["/broadcast / /cancelbroadcast"]
        CB_HANDLER["CallbackQueryHandler (Inline Menus)"]
        MSG_CONTACT["Contact Handler (Phone registration)"]
        MSG_PHOTO["Photo Handler (Deposit Screenshot)"]
        MSG_TEXT["Text Handler (SMS Parsing)"]
    end

    CMD_START --> MSG_CONTACT
    MSG_CONTACT --> REG_COMPLETE["Credit Bonus & Set Menu Button"]
    REG_COMPLETE --> MINI_APP["Launch WebApp (/app)"]
    CMD_TOPUP --> MSG_PHOTO
    MSG_PHOTO --> ADMIN_NOTIF["Push Notification to Admins with [Approve/Reject]"]
```

### 3.1 Bot Handlers & Command Registry (`src/bot/telegram_bot.py`)
- `/start [ref_<code> | link_<code>]`: Handles player onboarding and referral binding.
- `/help`: Detailed game guides, RTP rules, and customer service contacts.
- `/play`: Sends WebApp launch button pointing to `/app`.
- `/balance`: Displays real balance, won balance, and bonus credits.
- `/topup`: Initiates deposit flow with payment method selection inline keyboard.
- `/withdraw`: Initiates payout request flow.
- `/referral`: Displays referral code, inviter stats, bonus earnings, and shareable link.
- `/keno`: Quick launcher for Keno Master.
- `/admin`: Admin menu launcher with quick-action inline buttons.
- `/pending`: Cashier review queue showing count of pending deposits and withdrawals.
- `/report`: Daily operational metrics summary.
- `/broadcast <text>`: Multi-channel broadcast tool with rate limiting.
- `/cancelbroadcast`: Immediate cancellation hook for active broadcast job.

### 3.2 Registration & Referral Flow
1. User enters `/start`. If unregistered, bot issues a `ReplyKeyboardMarkup` with `KeyboardButton(text="📱 ስልክ ቁጥርዎን ያጋሩ", request_contact=True)`.
2. Upon receiving contact, phone number is validated (`_is_valid_phone_number` Ethiopian format matching `^(?:\+?251|0)?[97]\d{8}$`).
3. Player registered in `PlayerRepository`, credited initial `registration_bonus` (e.g. 50 ETB bonus balance).
4. If registered via `ref_<code>`, inviter's referral counter is incremented and referral bonus awarded (subject to `referral_cap`).
5. Bot sets the native Telegram WebApp Menu button: `MenuButtonWebApp(text="🎮 Safari Games", web_app=WebAppInfo(url="/app"))`.

### 3.3 Cashier & Notification Workflows
- **Deposit Bot Flow**: Player submits SMS text and/or photo screenshot. Bot saves image, extracts verification URL via `extract_verification_url()`, records `pending` transaction, and sends an alert with photo to all registered admins with inline buttons:
  - `[✅ Approve] (topup_approve_<txn_id>)`
  - `[❌ Reject] (topup_reject_<txn_id>)`
- **Withdrawal Bot Flow**: Player specifies amount and method. Bot verifies available funds, creates `pending` withdrawal transaction, and alerts admins with inline buttons:
  - `[✅ Paid / Approve] (withdraw_approve_<txn_id>)`
  - `[❌ Reject] (withdraw_reject_<txn_id>)`

---

## 4. Detailed UI/UX Player Flows by Game

### 4.1 Game Selection & Account Hub (`/app`)

```mermaid
graph LR
    LOBBY["Game Hub (/app)"]
    LOBBY --> BINGO["Safari Bingo (/bingo)"]
    LOBBY --> SLOTS["Fruit Reels (/slots)"]
    LOBBY --> KENO["Keno Master (/keno)"]
    LOBBY --> AVIATOR["Aviator (/aviator)"]
    
    subgraph Account Actions
        DEP["Deposit Modal (Telebirr/CBE + Screenshot)"]
        WTH["Withdrawal Modal (Account Bind + Payout)"]
        HIST["Transaction History Modal"]
        REF["Referral & Earn Modal"]
        PROF["Profile Drawer"]
    end
    
    LOBBY -.-> DEP
    LOBBY -.-> WTH
    LOBBY -.-> HIST
    LOBBY -.-> REF
    LOBBY -.-> PROF
```

- **Top Bar**: Brand logo, account profile icon, support quick action.
- **Wallet Card**: Live available balance in ETB, quick-deposit button, quick-withdraw button.
- **Game Cards Grid**:
  - *Bingo*: "Live community rounds" -> navigates to `/bingo`.
  - *Fruit Reels*: "Spin and win instantly" -> navigates to `/slots`.
  - *Keno*: "Pick your lucky numbers" (Badge: `New`) -> navigates to `/keno`.
  - *Aviator*: "Cash out before it flies away" (Badge: `New`) -> navigates to `/aviator`.
  - *Coming Soon Card*: Teasers for Mines, Poker, Lucky Wheel, Mega Jackpots.
- **Bottom Navigation Bar**: `Games`, `Deposit (ማስገቢያ)`, `Withdraw (ማውጫ)`, `Refer`, `Profile`.
- **Modals**:
  - *Deposit Modal*: 3-step wizard with payment method selector, account number tap-to-copy, amount field, SMS message textarea, and file drop screenshot preview.
  - *Withdrawal Modal*: Method selector, phone/account binder, legal recipient name, amount input.
  - *Referral Modal*: Shareable link generator with Telegram direct share button and statistics.
  - *Profile Drawer*: Player ID, registration state, balance breakdown (real, won, bonus), total deposited.

---

### 4.2 Safari Bingo (`/bingo`)

```mermaid
stateDiagram-v2
    [*] --> TrackSelection: Player Opens /bingo
    TrackSelection --> RoomLobby: Selects Track (10 ETB / 50 ETB / Bonus)
    
    state RoomLobby {
        [*] --> PickCartela: Select 1 or 2 Cartelas (1-250)
        PickCartela --> Countdown: 30s Lobby Countdown
        Countdown --> Locked: Final Seconds (LOBBY_LOCK)
    }
    
    RoomLobby --> GameRunning: Auto-debit & Start Round
    
    state GameRunning {
        [*] --> BallDraw: Draw Number (B/I/N/G/O)
        BallDraw --> Daubing: Auto-daub / Manual Mark
        Daubing --> CheckPattern: Line / Diagonal / 4 Corners / Full House
        CheckPattern --> ClaimWin: Auto-claim / Tap BINGO
        ClaimWin --> BallDraw: If game continues
    }
    
    GameRunning --> WinnerCelebration: Winner Announced
    WinnerCelebration --> TrackSelection: Advance Round / Go to Lobby
```

1. **Track Selection Screen (Amharic)**:
   - `10 ብር ክፍል` (`real_10`): Standard real money room.
   - `50 ብር ክፍል` (`real_50`): High stakes real money room.
   - `ቦነስ ክፍል` (`bonus`): Free play using registration/referral bonus balance.
   - Real-time indicator of active players and current prize pool in each track.
2. **Lobby & Cartela Reservation**:
   - 250 numbered cartela tiles in responsive grid.
   - Players tap to reserve up to 2 cartelas (`cards_per_player = 2`).
   - 30-second countdown banner triggers as soon as the first cartela is selected.
   - In final countdown seconds (`LOBBY_LOCK_SECONDS`), grid locks to prevent race conditions.
   - Server executes atomic `charge_and_start` across all reserved players.
3. **Live Gameplay View**:
   - Top banner: Derash (Prize pool in ETB).
   - Calling Stage: Current ball display (`B 12`, `I 24`, `N 35`, etc.) + animated history reel of called balls.
   - Player Cartelas (5×5 matrix with center FREE cell):
     - Numbers automatically highlighted when called (auto-daub).
     - Tap-to-mark toggle for manual players.
     - Live progress tracking towards winning patterns.
4. **Pattern & Claim System**:
   - Winning patterns: Any Line (Horizontal/Vertical), Diagonal, 4 Corners, Full House.
   - **Auto-BINGO**: Instant client-side verification and `POST /api/session/{room_id}/claim` dispatch.
   - **Server-Side Fallback**: `auto_draw_task` independently checks all cards for auto-bingo players on every ball draw to guarantee zero lost wins even if the player loses connection.
5. **Winner Celebration Overlay**:
   - Confetti animation, winner name announcement, winning cartela grid display, payout breakdown, and transition back to lobby.

---

### 4.3 Fruit Reels Slots (`/slots`)

```mermaid
graph TD
    BET_CONFIG["Configure Bet: Coin Bet (5-100 ETB) × Active Lines (1-5)"]
    BET_CONFIG --> SPIN_CLICK["Click SPIN Button"]
    SPIN_CLICK --> API_SPIN["POST /api/slots/spin (Server atomic RNG & debit)"]
    API_SPIN --> ANIM_START["Start Reel Animation + Play spin.mp3"]
    ANIM_START --> REEL_STOPS["Staggered Column Stops (Col 1 -> Col 2 -> Col 3)"]
    REEL_STOPS --> EVAL_RESULT{"Win Lines?"}
    EVAL_RESULT -- Yes --> WIN_FX["Draw SVG Paylines + Highlight Cells + Play per-line-win.mp3"]
    WIN_FX --> BANNER["Display Win Banner & Update Balances"]
    EVAL_RESULT -- No --> NOWIN_FX["Play no-win.mp3 & Enable Spin Button"]
```

1. **Reel Grid & Display**:
   - 3×3 matrix with glowing arcade frame.
   - 8 nautical/treasure symbols:
     - `wheel` (Steering Wheel) = WILD (substitutes for any symbol, highest line payout).
     - `shell` (Sea Shell) = Partial match symbol (pays on 1, 2, or 3 consecutive symbols from left).
     - `anchor`, `chest`, `binocular`, `lifebuoy`, `seastar`, `rope`.
2. **Betting Controls**:
   - Coin Bet Stepper: `5`, `10`, `20`, `50`, `100` ETB.
   - Active Lines Stepper: `1` to `5` lines (Top row, Middle row, Bottom row, Down diagonal, Up diagonal).
   - Total Bet calculation: `Total = coin_bet * active_lines`.
3. **Atomic Spin Execution**:
   - Client sends `POST /api/slots/spin`.
   - Server validates balance, calculates RNG grid using symbol weights, applies RTP math, debits wallet, and credits winnings immediately.
   - Response contains grid `[[s0, s1, s2], [s3, s4, s5], [s6, s7, s8]]`, `win_lines`, `payout_amount`, and new balance.
4. **Cosmetic Reel Animation & Sound Pacing**:
   - Columns spin with blur animation and stop sequentially with `per-column-stop.mp3`.
   - Winning lines traced with animated SVG overlay lines matching color schemes.
   - Jackpot fanfare (`jackpot.mp3`) triggered on large wins.
5. **Modals**:
   - *How to Play / Paytable*: Localized Amharic rules guide and dynamic multiplier tables.
   - *My Spins History*: List of previous spins with bet amounts, payouts, and timestamps.

---

### 4.4 Aviator Crash Game (`/aviator`)

```mermaid
sequenceDiagram
    autonumber
    participant UI as Aviator Canvas UI
    participant WS as WebSocket (/ws/aviator)
    participant Engine as Aviator Background Task
    participant API as FastAPI REST Router
    
    Engine->>WS: Broadcast {type: "round_waiting", betting_window_seconds: 6}
    UI->>UI: Show countdown progress bar & enable Green "BET" buttons
    UI->>API: POST /api/aviator/bet (stake, auto_cashout_at, bet_slot)
    API-->>UI: Bet confirmed & balance updated
    
    Engine->>WS: Broadcast {type: "round_started"}
    UI->>UI: Launch airplane canvas animation & change button to Amber "CASH OUT"
    
    loop Every 100ms
        Engine->>WS: Broadcast {type: "tick", multiplier: 1.45, elapsed_seconds: 2.1}
        UI->>UI: Redraw canvas flight curve, update multiplier text & live cashout amount
    end
    
    alt Player Cashes Out Manually
        UI->>API: POST /api/aviator/cashout (bet_slot, bet_id)
        API-->>UI: Payout credited & show cashout banner toast
    else Auto Cashout Reached
        Engine->>Engine: Process auto-cashouts server-side
        Engine->>WS: Broadcast {type: "cashed_out", player_id, multiplier, payout}
    else Airplane Crashes
        Engine->>WS: Broadcast {type: "crashed", crash_point: 3.42, server_seed}
        UI->>UI: Flash red "FLEW AWAY!", play audio, update history strip
    end
```

1. **Flight Stage & Canvas Renderer**:
   - HTML5 2D Canvas renders high-framerate bezier flight path with particle exhaust trails.
   - Airplane sprite climbs dynamically as multiplier scales: $M(t) = 1.0 + \text{growth\_rate} \times t^{1.4}$.
   - Central multiplier HUD with high-contrast font.
2. **Dual Betting Console (Panel 1 & Panel 2)**:
   - Allows placing two independent bets on the same round (e.g. Bet 1 for safe cashout at 1.50x, Bet 2 for high multiplier chase).
   - Quick preset buttons: `10`, `50`, `100`, `500` ETB.
   - Auto Bet toggle + Auto Cash Out threshold input (e.g. `2.00x`).
   - Panel 2 collapsible on mobile screens.
3. **Live Social Leaderboard & Ticker**:
   - Three tab views:
     - `All Bets`: Live list of all participants in the current round with real-time green cashout badges.
     - `My Bets`: Player's personal betting history with round timestamps.
     - `Top Wins`: Hall of fame leaderboard of top multipliers and payouts.
4. **Multiplier History & Provably Fair Verification**:
   - Top horizontal history bar with color-coded multiplier pills (<2x blue/grey, 2x-10x purple, >10x gold).
   - Tapping any past multiplier opens the **Provably Fair Modal**:
     - Displays `Round ID`, `Server Seed`, `SHA-256 Hash`, and `House Edge`.
     - Demonstrates determinism: hash of the revealed seed strictly matches the pre-flight hash commitment.

---

### 4.5 Keno Master (`/keno`)

```mermaid
graph TD
    BOARD["80-Number Board: Select 1 to 10 Numbers"]
    BOARD --> QP["🎲 Quick Pick / Clear Buttons"]
    BOARD --> STEPPER["Bet Amount Stepper (5, 10, 20, 50, 100 ETB)"]
    STEPPER --> PLACE["Place Ticket (POST /api/keno/ticket)"]
    
    subgraph Round Lifecycle (Server Time Synced)
        PHASE_BET["Betting Open (60s countdown)"]
        PHASE_DRAW["Drawing Balls (20 balls drawn, 1 every 2s)"]
        PHASE_RESULT["Result Pause (6s settlement)"]
        PHASE_BET --> PHASE_DRAW --> PHASE_RESULT --> PHASE_BET
    end
    
    PLACE --> PHASE_BET
    PHASE_DRAW --> MATCH["Highlight Hits on Board & Play Hit Chime"]
    PHASE_RESULT --> SETTLE["Calculate Multiplier by Hit Count & Credit Payout"]
```

1. **Number Board**:
   - 80 interactive circular cells arranged in an 8×10 grid.
   - Select between 1 and 10 lucky numbers.
   - Quick Pick button for instant random selection; Clear button to reset.
2. **Synchronized Global Clock**:
   - All players share synchronized rounds: `betting` (60s) -> `drawing` (40s) -> `result` (6s).
   - Real-time countdown clock in header.
3. **Draw Animation & Match Highlights**:
   - During the draw phase, 20 numbers are revealed sequentially in the top drawn strip.
   - Matching numbers on the player's active ticket glow green with synthetic audio cues (`playConfirmedHitSound`).
4. **Tabs**:
   - `Game`: Active board and controls.
   - `History`: My settled and pending tickets.
   - `Results`: Last 10 round drawn numbers.
   - `Statistics`: Win rate and hit frequency breakdown.

---

## 5. Admin Panel, Cashier & Operator Workspaces (`/admin`)

```mermaid
graph TD
    ADMIN["Admin Operations Center (/admin)"]
    
    subgraph Workspace
        DASH["Operations Dashboard (Portfolio Health & Live Rooms)"]
    end
    
    subgraph Operations
        DEP_Q["Deposit Review Queue (Screenshot & SMS Audit)"]
        WTH_Q["Withdrawal Review Queue (Payout Approval)"]
        GAME_MGR["Game Operations (Kill Switch / Terminate / Spin Logs)"]
        PLAYER_DIR["Player Directory (Bans, Balance Reset, Ledger)"]
    end
    
    subgraph Insights
        ECON["30-Day Economy Chart & Liabilities"]
        REFS["Referral Program Tracking"]
    end
    
    subgraph Platform (Super Admin)
        BCAST["Broadcast Center (Telegram Mass Messaging)"]
        PAY_CFG["Payment Methods Config"]
        GAME_CFG["Game Configuration (RTP, Stop-Loss, Presets)"]
        ADMIN_MGR["Admin Access & Role Management"]
    end
    
    ADMIN --> Workspace
    ADMIN --> Operations
    ADMIN --> Insights
    ADMIN --> Platform
```

### 5.1 Overview Dashboard (`tab-dashboard`)
- **Key Metric Tiles**: Real-time stats for Total Deposits, Total Withdrawals, Active Rooms, Active Players, Gross Gaming Yield.
- **Product Health Cards**: Safari Bingo (Live), Fruit Slots (Beta), Keno Master (Beta), Aviator (Beta).
- **Live Game Banner**: Shows currently running Bingo room and quick-actions.

### 5.2 Cashier Operations (`tab-deposits` & `tab-withdrawals`)
- **Deposit Review**:
  - Filter tabs: `Pending`, `Approved`, `Rejected`, `All history`.
  - Transaction inspection: Attached payment screenshot modal viewer, pasted SMS text, automated payment verification URL check.
  - One-click `Approve` (credits wallet) or `Reject` (with note).
- **Withdrawal Review**:
  - Filter tabs: `Pending`, `Approved (Paid)`, `Rejected`, `All history`.
  - Payout details: Recipient phone/account number, registered legal name, requested amount.
  - Approval marks transaction as paid; Rejection refunds the requested amount back to the player's wallet.

### 5.3 Player Management & Directory (`tab-users`)
- Real-time search across player names, phone numbers, and Telegram IDs.
- User management modal:
  - Account overview & registration state.
  - Ban / Unban account switch.
  - Balance reset / manual ledger adjustments with mandatory audit note.
  - Complete personal deposit and withdrawal transaction history.

### 5.4 30-Day Economy & Product Analytics (`tab-economy`)
- **Wallet Liabilities Overview**: Total real balances, won balances, and bonus balances held by players.
- **Interactive Financial Chart**: 30-day money movement tracking daily deposits, game stakes, and payouts.
- **Individual Game Economy Breakdown**:
  - *Fruit Slots*: Total spins, total wagered, total paid out, actual RTP %.
  - *Keno Master*: Total tickets, total wagered, total paid out, actual RTP %.
  - *Aviator*: Total bets, total wagered, total paid out, house edge achieved.
- **Leaderboards**: Top depositors and top winners.

### 5.5 Broadcast Center (`tab-broadcast`)
- Rich broadcast composer supporting text (up to 4,096 chars) or photo + caption (up to 1,024 chars).
- Image upload (JPEG/PNG/WebP up to 5MB).
- Up to 3 custom inline URL buttons.
- **Live Delivery Monitor**: Real-time progress bar, delivery count, failure count, and rate-limited dispatch.
- **Cancel Button**: Invokes `POST /api/admin/broadcasts/cancel` to immediately halt background job.

### 5.6 Super-Admin Game Configuration & Stop-Loss Engine (`tab-settings`)
- **Safari Bingo Config**: Bot automation toggles for each room, max bots per room, ticket prices (10, 50, 10 ETB), registration bonus, referral bonus, referral cap, payout ratio (e.g. 0.90), lobby countdown (30s), draw interval (4s), cartela range (1-250), support Telegram handle.
- **Fruit Slots Config**: Master enable switch, Admin-only beta switch, 1-click Margin Presets (Standard ~90% RTP, Conservative ~86% RTP, High Margin ~82% RTP), **Automated Stop-Loss Guard** (daily net house loss limit in ETB), welcome deposit bonus %, symbol weights & paytable multiplier matrix with live estimated RTP calculator.
- **Keno Master Config**: Master enable switch, Admin-only switch, 1-click Margin Presets (Standard ~50% RTP, Conservative ~40% RTP, High Margin ~30% RTP), Automated Stop-Loss Guard, betting window / draw interval timing, ticket limits, dynamic paytable editor.
- **Aviator Config**: Master enable switch, Admin-only switch, 1-click Margin Presets (Standard 4% edge/1000x cap, Conservative 7% edge/200x cap, High Margin 10% edge/100x cap), Automated Stop-Loss Guard, min/max bet, curve growth rate, betting window, crashed pause duration.

---

## 6. Static Assets, Audio Files, & Media Inventory

### 6.1 Audio Assets

| File Path | Duration / Type | Used By | Description / Sound Event |
| :--- | :--- | :--- | :--- |
| `src/static/audio/aviator/main-lobby.m4a` | Continuous loop | Aviator | Ambient background flight music in lobby / game stage |
| `src/static/audio/aviator/flew-away.mp3` | ~1.5s MP3 | Aviator | Sound played on airplane crash ("Flew Away!") |
| `src/static/audio/slots/spin.mp3` | 3,683ms MP3 | Fruit Reels | Reel whirling / spinning audio loop |
| `src/static/audio/slots/per-column-stop.mp3` | 1,097ms MP3 | Fruit Reels | Mechanical column brake / stop thud |
| `src/static/audio/slots/per-line-win.mp3` | 1,097ms MP3 | Fruit Reels | Winning payline celebration chime |
| `src/static/audio/slots/jackpot.mp3` | 2,112ms MP3 | Fruit Reels | High multiplier / 3 WILDs jackpot fanfare |
| `src/static/audio/slots/no-win.mp3` | 1,752ms MP3 | Fruit Reels | Soft losing spin resolution cue |
| *Web Audio API Synthesizer* | Dynamic Sine Oscillator | Keno Master | Synthesized clean frequency drop (960Hz -> 360Hz) on number hit |
| *Web Audio API SoundEngine* | Dynamic Triangle Arpeggio | Aviator | 4-note ascending chord chime on cashout (C5, E5, G5, C6) |

### 6.2 Visual & Brand Assets

| File Path | Category | Description |
| :--- | :--- | :--- |
| `src/static/img/safari-games-logo.png` | Brand | Primary platform header logo |
| `src/static/img/safari-brand-logo.png` | Brand | Safari Games full wordmark |
| `src/static/img/safari-brand-logo-icon.png` | Brand | Compact square favicon/icon |
| `src/static/img/payment/telebirr.png` | Payments | Telebirr official payment logo |
| `src/static/img/payment/cbebirr.png` | Payments | Commercial Bank of Ethiopia (CBE Birr) logo |
| `src/static/img/bingo.png` | Game Thumbnails | Safari Bingo game card cover |
| `src/static/img/fruit-reels.png` | Game Thumbnails | Fruit Reels slot cover |
| `src/static/img/keno.png` | Game Thumbnails | Keno Master game card cover |
| `src/static/img/aviator.png` | Game Thumbnails | Aviator crash game card cover |
| `src/static/img/slots/anchor.png` | Slot Symbols | Anchor pixel-art symbol |
| `src/static/img/slots/binocular.png` | Slot Symbols | Binocular pixel-art symbol |
| `src/static/img/slots/chest.png` | Slot Symbols | Treasure chest symbol |
| `src/static/img/slots/lifebuoy.png` | Slot Symbols | Lifebuoy symbol |
| `src/static/img/slots/logo.png` | Slot Symbols | Fruit Reels badge logo |
| `src/static/img/slots/rope.png` | Slot Symbols | Nautical rope symbol |
| `src/static/img/slots/seastar.png` | Slot Symbols | Sea star symbol |
| `src/static/img/slots/shell.png` | Slot Symbols | Sea shell (partial match) symbol |
| `src/static/img/slots/steeringwheel.png`| Slot Symbols | Ship steering wheel (WILD) symbol |

---

## 7. Complete Client-to-Backend Event Protocols & API Catalog

### 7.1 WebSocket Protocols

#### 1. Bingo WebSocket (`/ws/{room_id}`)
- **Connection**: `wss://<domain>/ws/{room_id}` with `Sec-WebSocket-Protocol: tg.<base64url(initData)>`.
- **Heartbeat**: Client sends `{"type": "ping"}`; Server responds `{"type": "pong"}`.
- **Server-to-Client Broadcast Events**:
  - `countdown_started`: `{"type": "countdown_started", "seconds": 30}`
  - `player_joined`: `{"type": "player_joined", "player": {"id": "tg_123", "name": "Abebe", "cartela_number": 42}, "taken_cartelas": [42]}`
  - `player_left`: `{"type": "player_left", "player_id": "tg_123", "taken_cartelas": []}`
  - `player_dropped`: `{"type": "player_dropped", "player_id": "tg_123", "message": "Removed due to insufficient balance."}`
  - `round_cancelled`: `{"type": "round_cancelled", "message": "Nobody could be charged."}`
  - `game_started`: `{"type": "game_started", "room_id": "...", "taken_cartelas": [...], "prize_pool": 180}`
  - `number_drawn`: `{"type": "number_drawn", "number": 42, "sequence": 7}`
  - `winner_announced`: `{"type": "winner_announced", "player_id": "tg_123", "player_name": "Abebe", "card": {"cartela_number": 42, "grid": [[...]]}, "pattern_name": "a Horizontal Line", "payout": 180, "prize_pool": 180, "auto_claimed": true}`

#### 2. Aviator WebSocket (`/ws/aviator`)
- **Connection**: `wss://<domain>/ws/aviator`.
- **Server-to-Client Broadcast Events**:
  - `round_waiting`: `{"type": "round_waiting", "id": "round_123", "betting_window_seconds": 6.0, "status": "waiting"}`
  - `round_started`: `{"type": "round_started"}`
  - `tick`: `{"type": "tick", "multiplier": 1.74, "elapsed_seconds": 3.2}`
  - `bet_placed`: `{"type": "bet_placed", "bet_id": "...", "player_id": "tg_123", "player_name": "Abebe", "stake": 50, "bet_slot": 1, "auto_cashout_at": 2.5}`
  - `cashed_out`: `{"type": "cashed_out", "bet_id": "...", "player_id": "tg_123", "player_name": "Abebe", "multiplier": 1.74, "payout": 87.0, "bet_slot": 1}`
  - `crashed`: `{"type": "crashed", "id": "round_123", "crash_point": 2.14, "status": "crashed", "server_seed": "...", "server_seed_hash": "..."}`

---

### 7.2 REST API Endpoint Catalog

```text
========================================================================================
METHOD  ENDPOINT                                        AUTH / ROLES       PURPOSE
========================================================================================
[HTML & Template Routes]
GET     /                                               Public             API info & version
GET     /health                                         Public             Health check status
GET     /app                                            Public/Telegram    Game Selection & Wallet Hub
GET     /bingo                                          Public/Telegram    Safari Bingo Mini App
GET     /slots                                          Public/Telegram    Fruit Reels Slots Mini App
GET     /keno                                           Public/Telegram    Keno Master Mini App
GET     /aviator                                        Public/Telegram    Aviator Crash Mini App
GET     /admin                                          Public/Telegram    Admin Operations Center

[Authentication & Profile APIs]
POST    /api/link/create                                Disabled (410)     Browser linking (deprecated)
GET     /api/link/status/{code}                         Disabled (410)     Browser linking polling
GET     /api/player/{player_id}                         Telegram Player    Fetch auto-bingo & display name
POST    /api/player/{player_id}/auto-bingo              Telegram Player    Toggle auto-bingo preference
GET     /api/profile/{player_id}                        Telegram Player    Full profile, balances, referrals
GET     /api/referral-link/{player_id}                  Telegram Player    Referral link & earnings stats

[Wallet & Payment APIs]
GET     /api/wallet/{player_id}                         Telegram Player    Wallet balance breakdown
GET     /api/payment-methods                            Public             List active payment providers
GET     /api/wallet/{player_id}/limits                  Public             Deposit/withdrawal limits & support
POST    /api/wallet/{player_id}/deposit                 Telegram Player    Submit deposit with SMS & screenshot
GET     /api/wallet/{player_id}/withdrawal-accounts     Telegram Player    Get saved withdrawal accounts
POST    /api/wallet/{player_id}/withdrawal-accounts     Telegram Player    Save withdrawal account number
POST    /api/wallet/{player_id}/withdraw                Telegram Player    Submit withdrawal request
GET     /api/wallet/{player_id}/transactions            Telegram Player    Player transaction history

[Bingo Game APIs]
GET     /api/lobby                                      Public             Live summary of all 3 tracks
GET     /api/session?track=real_10                      Public             Get or create waiting room for track
GET     /api/session/{room_id}                          Public             Get room state & player count
GET     /api/session/{room_id}/my-card                  Telegram Player    Get primary reserved card
GET     /api/session/{room_id}/my-cards                 Telegram Player    Get all player cards in room
GET     /api/session/{room_id}/card/{card_id}           Public             Inspect specific card grid
POST    /api/session/{room_id}/select-cartela           Telegram Player    Reserve cartela number (1-250)
POST    /api/session/{room_id}/release-cartela          Telegram Player    Release reserved cartela
POST    /api/session/{room_id}/claim                    Telegram Player    Claim Bingo win on completed pattern
POST    /api/session/{room_id}/advance                  Telegram Player    Advance ended room to next session
GET     /api/session/recent                             Public             Recent completed games history

[Fruit Reels Slots APIs]
GET     /api/slots/state                                Telegram Player    Coin bets, paytable, user balances
POST    /api/slots/spin                                 Telegram Player    Execute atomic spin with stake & lines
GET     /api/slots/history                              Telegram Player    List player's past 30-100 spins

[Keno Master APIs]
GET     /api/keno/state                                 Telegram Player    Round info, drawn balls, active tickets
POST    /api/keno/ticket                                Telegram Player    Place ticket with numbers & bet amount
GET     /api/keno/history                               Telegram Player    List player's ticket history

[Aviator Crash APIs]
GET     /api/aviator/state                              Telegram Player    Live round state, bets, history, top wins
POST    /api/aviator/bet                                Telegram Player    Place bet on current waiting round
POST    /api/aviator/cashout                            Telegram Player    Cash out active bet at live multiplier
GET     /api/aviator/my-bets                            Telegram Player    List personal recent Aviator bets
GET     /api/aviator/top-wins                           Public             Leaderboard of top multiplier wins
GET     /api/aviator/history                            Public             Recent crash multipliers history
GET     /api/aviator/round/{round_id}/verify            Public             Provably fair seed & hash verification

[Admin Operations & Cashier APIs]
POST    /api/admin/login                                Telegram + TOTP    Authenticate admin & set cookie
POST    /api/admin/logout                               Admin              Clear admin session cookie
GET     /api/admin/me                                   Admin              Verify admin status & super-admin flag
GET     /api/admin/uploads/{filename}                   Admin              Securely serve deposit screenshots
POST    /api/admin/broadcasts                           Admin              Dispatch Telegram mass broadcast
POST    /api/admin/broadcasts/cancel                    Admin              Cancel active broadcast
GET     /api/admin/broadcasts/status                    Admin              Poll broadcast execution progress
GET     /api/admin/deposits/pending                     Admin              List pending deposit requests
GET     /api/admin/deposits/history                     Admin              List processed deposit transactions
POST    /api/admin/deposits/{txn_id}/approve            Admin              Approve deposit and credit wallet
POST    /api/admin/deposits/{txn_id}/reject             Admin              Reject deposit with note
GET     /api/admin/withdrawals/pending                  Admin              List pending withdrawal requests
GET     /api/admin/withdrawals/history                  Admin              List processed withdrawals
POST    /api/admin/withdrawals/{txn_id}/approve         Admin              Approve withdrawal (mark as paid)
POST    /api/admin/withdrawals/{txn_id}/reject          Admin              Reject withdrawal (refunds balance)
GET     /api/admin/users                                Admin              Search player directory
POST    /api/admin/users/{player_id}/ban                Admin              Suspend player account
POST    /api/admin/users/{player_id}/unban              Admin              Unban player account
POST    /api/admin/users/{player_id}/reset-balance      Admin              Manual balance correction
GET     /api/admin/referrals                            Admin              Referral program stats & graph
GET     /api/admin/games                                Admin              Inspect all game rooms & states
POST    /api/admin/games/{room_id}/terminate            Admin              Emergency kill switch for room
DELETE  /api/admin/games/{room_id}                      Admin              Delete inactive game room
GET     /api/admin/report                               Admin              Daily financial report summary
GET     /api/admin/economy                              Admin              30-day economy totals & chart
GET     /api/admin/economy/user/{player_id}             Admin              Complete player ledger trail
GET     /api/admin/slots/spins                          Admin              Audit list of all slot spins
GET     /api/admin/slots/stats                          Admin              Fruit Reels revenue & RTP stats
GET     /api/admin/keno/tickets                         Admin              Audit list of all keno tickets
GET     /api/admin/keno/stats                           Admin              Keno Master revenue & RTP stats
GET     /api/admin/aviator/bets                         Admin              Audit list of all aviator bets
GET     /api/admin/aviator/stats                        Admin              Aviator revenue & multiplier stats
GET     /api/admin/payment-methods                      Admin              List all configured payment methods
POST    /api/admin/payment-methods                      Admin              Create/update payment method
DELETE  /api/admin/payment-methods/{method_id}          Admin              Delete payment method

[Super-Admin Configuration APIs]
GET     /api/admin/admins                               Super Admin        List admin accounts
POST    /api/admin/admins                               Super Admin        Add new admin by Telegram ID
DELETE  /api/admin/admins/{telegram_id}                 Super Admin        Revoke admin access
POST    /api/admin/admins/promote                       Super Admin        Promote admin to Super Admin
GET     /api/admin/settings                             Super Admin        Get Safari Bingo settings
PUT     /api/admin/settings                             Super Admin        Update Safari Bingo settings
POST    /api/admin/bot-system/toggle                    Super Admin        Toggle room bot fills
POST    /api/admin/deposits/toggle                      Super Admin        Master toggle for player deposits
GET     /api/admin/slots/settings                       Super Admin        Get Fruit Reels settings
POST    /api/admin/slots/preset                         Super Admin        Apply 1-click slot margin preset
PUT     /api/admin/slots/settings                       Super Admin        Update slot RTP, symbols & stop-loss
GET     /api/admin/keno/settings                        Super Admin        Get Keno Master settings
POST    /api/admin/keno/preset                          Super Admin        Apply 1-click keno margin preset
PUT     /api/admin/keno/settings                        Super Admin        Update keno payouts & stop-loss
GET     /api/admin/aviator/settings                     Super Admin        Get Aviator settings
POST    /api/admin/aviator/preset                       Super Admin        Apply 1-click aviator margin preset
PUT     /api/admin/aviator/settings                     Super Admin        Update aviator edge & stop-loss
========================================================================================
```

---

## 8. Conclusion & Architecture Verification

All frontends, bot components, cashier dashboards, and event protocols are verified directly against the active Python backend, templates, JavaScript controllers, and configuration files. The system exhibits clear separation between:
1. **Account & Identity Boundary**: Enforced server-side using Telegram HMAC signatures and TOTP.
2. **Game Logic Authority**: All financial calculations, RNG outcomes, cartela checks, spin results, crash multipliers, and keno draws remain strictly server-authoritative.
3. **Responsive Client Layer**: Lightweight, dependency-free vanilla JS optimized for fast loading and seamless operation inside Telegram's in-app webview.
