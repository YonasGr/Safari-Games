# BRIEFING — 2026-08-24T14:32:20Z

## Mission
Deep technical exploration of frontends, admin/cashier/operator panels, Telegram bot UI/Mini Apps, player interaction flows, assets, WebSocket/API protocols, and client-to-backend data flows.

## 🔒 My Identity
- Archetype: Explorer
- Roles: Frontend & UI/UX explorer, bot interface analyst, client-server protocol investigator
- Working directory: /home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/
- Original parent: 912ddac8-e125-46c6-b537-ba67d244c66a
- Milestone: exploration_survey_2

## 🔒 Key Constraints
- Read-only investigation — do NOT implement
- Analyze frontends, bots, admin panels, player flows, assets, and event protocols
- Strict evidence chain (exact files, line numbers, routes, payloads)

## Current Parent
- Conversation ID: 912ddac8-e125-46c6-b537-ba67d244c66a
- Updated: 2026-08-24T14:32:20Z

## Investigation State
- **Explored paths**:
  - `src/api/main.py`, `src/api/dependencies.py`, `src/api/routers/*`
  - `src/core/telegram_auth.py`, `src/core/admin_auth.py`, `src/core/config.py`
  - `src/bot/telegram_bot.py`
  - `src/templates/*` (`index.html`, `bingo.html`, `fruitslots.html`, `aviator.html`, `keno.html`, `admin.html`)
  - `src/static/js/*` (`gameselect.js`, `app.js`, `fruitslots.js`, `aviator.js`, `keno.js`, `admin.js`)
  - `src/static/css/*`, `src/static/audio/*`, `src/static/img/*`
  - `slot-game/`, `aviator-bot/`, `design-concepts/`
- **Key findings**:
  - Unified Jinja2 + Vanilla JS client architecture with Telegram WebApp SDK.
  - Full separation between central account/wallet management at `/app` and individual game runtime routes (`/bingo`, `/slots`, `/keno`, `/aviator`).
  - Strict HMAC-SHA256 Telegram `initData` signature validation across REST and WebSocket subprotocols.
  - Two-factor TOTP and signed session cookies for the Admin Operations Center.
  - Complete server-side authority over all game outcomes and stop-loss guards.
- **Unexplored areas**: None within the exploration survey scope.

## Key Decisions Made
- All technical findings, data flow diagrams, route inventories, and asset maps synthesized into `analysis.md`.
- Structured 5-component `handoff.md` prepared for the orchestrator.

## Artifact Index
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/DISPATCH.md` — Initial dispatch message
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/BRIEFING.md` — Agent briefing and persistent memory
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/progress.md` — Heartbeat & progress tracker
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/analysis.md` — Comprehensive deep technical survey
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2_gen2/handoff.md` — Structured 5-component handoff report
