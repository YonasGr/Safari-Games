# Handoff Report: Frontend, Bot UI, Admin Panels, and Game Flow Exploration

**Agent**: Explorer 2 (`teamwork_preview_explorer_survey_2_gen2`)  
**Target Path**: `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/handoff.md`  
**Detailed Analysis**: `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/analysis.md`  
**Date**: 2026-08-24  

---

## 1. Observation

Direct code examination across the codebase established the following facts:

1. **Frontend Applications & Routing**:
   - `src/api/main.py:169-198` serves 6 Jinja2 HTML5 frontend applications:
     - `/app` (`src/templates/index.html`): Game selection lobby, centralized wallet balance, deposit/withdrawal modals, transaction history, referral link manager, profile drawer. Powered by `src/static/js/gameselect.js`.
     - `/bingo` (`src/templates/bingo.html`): 75-ball multiplayer Bingo with 3 rooms (`real_10`, `real_50`, `bonus`), 250 cartela picker, 30s countdown, live ball drawing, auto-daubing & auto-claim. Powered by `src/static/js/app.js`.
     - `/slots` (`src/templates/fruitslots.html`): 3×3 Fruit Reels slot game with 5 active paylines, WILD substitution, partial shell matches, and audio FX. Powered by `src/static/js/fruitslots.js`.
     - `/aviator` (`src/templates/aviator.html`): Real-time crash multiplier game with HTML5 Canvas flight curve, dual betting panels, auto-cashout, live social bets ticker, and provably fair SHA-256 verifier. Powered by `src/static/js/aviator.js`.
     - `/keno` (`src/templates/keno.html`): 80-number Keno game (pick 1-10), 20 drawn numbers, synchronized round clock, live other players' selections, and 4 tab panels. Powered by `src/static/js/keno.js`.
     - `/admin` (`src/templates/admin.html`): Operations control center with overview dashboard, cashier queues (deposits & withdrawals with screenshot review), game manager, player directory, 30-day economy charts, Telegram broadcast tool, payment method editor, and super-admin game configuration with RTP & stop-loss presets. Powered by `src/static/js/admin.js`.

2. **Telegram Bot Integration**:
   - `src/bot/telegram_bot.py:109-136` implements `EthioBingoBot` registering commands `/start`, `/help`, `/play`, `/balance`, `/topup`, `/withdraw`, `/referral`, `/pending`, `/report`, `/admin`, `/broadcast`, `/cancelbroadcast`, `/keno`, `/link`.
   - Contact sharing onboarding (`KeyboardButton(request_contact=True)`) creates player records and awards registration bonuses.
   - Configures native Telegram Mini App Menu button via `MenuButtonWebApp(url="/app")`.
   - Cashier push alerts to admins with inline decision buttons (`topup_approve_*`, `topup_reject_*`, `withdraw_approve_*`, `withdraw_reject_*`).

3. **Authentication & Security Guardrails**:
   - `src/core/telegram_auth.py:42-86`: All player actions require Telegram `initData` validated against `bot_token` via HMAC-SHA256 signature and fresh timestamp check.
   - `src/api/routers/bingo.py:349-359`: WebSocket connections pass base64url-encoded `initData` in `Sec-WebSocket-Protocol` (`tg.<token>`), rejected with code `4003` if missing or invalid.
   - `src/core/admin_auth.py:1-70`: Admin login requires Telegram identity + RFC 6238 TOTP authenticator code, issuing a signed 15-minute HTTP-only session cookie `admin_session`.
   - `src/api/dependencies.py:206-233`: Strict image validation on deposit screenshots checking binary magic bytes (JPEG/PNG/WebP) and 6MB limits.

4. **Game Protocols & Server Authority**:
   - WebSocket broadcast channels in `src/api/dependencies.py:33-62` (`ConnectionManager`) broadcast real-time game events:
     - Bingo: `countdown_started`, `player_joined`, `player_left`, `player_dropped`, `game_started`, `number_drawn`, `winner_announced`.
     - Aviator: `round_waiting`, `round_started`, `tick`, `bet_placed`, `cashed_out`, `crashed`.
   - Background tasks in `src/api/main.py:218-435` manage lobby timers (`lobby_countdown_task`), auto number draws with server-side auto-claim fallback (`auto_draw_task`), and the continuous crash round loop (`aviator_round_task`).

5. **Static Assets & Audio Inventory**:
   - Static audio files in `src/static/audio/`: Aviator lobby loop (`main-lobby.m4a`), crash sound (`flew-away.mp3`), Slot machine SFX (`spin.mp3`, `per-column-stop.mp3`, `per-line-win.mp3`, `jackpot.mp3`, `no-win.mp3`).
   - Web Audio API real-time synthesis: Keno hit oscillator chime and Aviator ascending cashout arpeggio.
   - Visual assets in `src/static/img/`: Payment logos (`telebirr.png`, `cbebirr.png`), Brand marks (`safari-games-logo.png`), Slot symbols (8 nautical sprites).

---

## 2. Logic Chain

1. *From template & router examination (`src/api/main.py`, `src/templates/*`, `src/static/js/*`)*:  
   The platform does not use heavy single-page application frameworks like React or Vue, but rather a performant, dependency-free vanilla JS architecture tailored for mobile Telegram WebViews.
2. *From hub vs. game decoupling*:  
   Wallet management (deposit, withdraw, transactions, profile, referrals) was cleanly decoupled into the central hub (`/app`), while individual game screens (`/bingo`, `/slots`, `/keno`, `/aviator`) focus entirely on gameplay and display balances read-only.
3. *From security & auth analysis (`src/core/telegram_auth.py`, `src/core/admin_auth.py`)*:  
   Client identities are never trusted from client-supplied IDs alone; every money-moving and game-joining request must carry a cryptographically verified Telegram HMAC signature. Admin access is additionally guarded by TOTP 2FA.
4. *From server-side game loops (`src/api/main.py`, `src/services/*`)*:  
   All game outcomes (Bingo ball sequence & win verification, Slot reel generation & paytable matching, Aviator crash multipliers & auto-cashout, Keno ball draws) are strictly server-authoritative. Frontend animations are purely playback of server-decided states.

---

## 3. Caveats

1. **Browser Account Linking (`/api/link/*`)**: This legacy feature is intentionally disabled (`HTTP 410 Gone`) as part of security incident remediation; players must access games exclusively through the official Telegram Mini App.
2. **Standalone Sub-Projects (`slot-game/`, `aviator-bot/`)**: These directories contain standalone Node/TypeScript/PixiJS projects that served as reference implementations or companion automation tools; the active production game engines reside inside `src/`.

---

## 4. Conclusion

The Safari Games frontend ecosystem is complete, modern, robustly secured, and fully operational across all 4 game modes (Bingo, Fruit Reels, Aviator, Keno), the centralized Telegram Hub, the Telegram Bot, and the Admin Operations Center. All findings, API catalogs, event schemas, and UI/UX flows have been thoroughly documented in `analysis.md`.

---

## 5. Verification Method

To independently verify these findings:

1. **Verify Routes & Static Files**:
   ```bash
   python3 -c "import src.api.main as m; print(len(m.app.routes))"
   ```
2. **Inspect HTML Templates & Scripts**:
   - Game Hub: `src/templates/index.html` & `src/static/js/gameselect.js`
   - Bingo: `src/templates/bingo.html` & `src/static/js/app.js`
   - Fruit Reels: `src/templates/fruitslots.html` & `src/static/js/fruitslots.js`
   - Aviator: `src/templates/aviator.html` & `src/static/js/aviator.js`
   - Keno Master: `src/templates/keno.html` & `src/static/js/keno.js`
   - Admin Panel: `src/templates/admin.html` & `src/static/js/admin.js`
   - Bot Handlers: `src/bot/telegram_bot.py`
3. **Run Existing Test Suite**:
   ```bash
   pytest
   ```
