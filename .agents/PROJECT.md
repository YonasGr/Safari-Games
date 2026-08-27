# Project: Safric Admin Panel Overhaul

## Architecture
The Safric Admin Panel is a FastAPI and Jinja2-backed administrative application embedded in Telegram Mini App (and accessible via desktop browser).
- **Backend**: FastAPI (`src/api/main.py`), Admin router (`src/api/routers/admin.py`), services (`src/services/`), repositories (`src/repositories/`).
- **Frontend Template**: `src/templates/admin.html` with Bankio layout structure.
- **Frontend Stylesheet**: `src/static/css/admin.css` with responsive breakpoints (`>860px` desktop, `<=860px` tablet/mobile, `<=600px` small mobile).
- **Frontend Script**: `src/static/js/admin.js` managing tab routing, live data polling, charts, paytables, modals, and MFA login.

## Feature Inventory
| # | Feature | Description | Milestone | Source | Status |
|---|---------|-------------|-----------|--------|--------|
| 1 | Topbar & Brand Collision Fix | Truncate title/context, hide global search on <=600px, prevent overlap with "SB" brand tile | M1 | R1 | DONE |
| 2 | Sidebar & Workspace Partitioning | Fixed solid-background sidebar (#ffffff) on desktop (>860px), hidden on <=860px | M1 | R1 | DONE |
| 3 | Bankio Surface Primitives | Add .record-card, .stat-card, .super-admin-card, .ledger-row, .empty-state CSS rules | M1 | R1, R2 | DONE |
| 4 | Bankio Color Palette & Aliases | Define :root aliases (--pos, --neg, --warn, --info, --gold, --text, etc.) and high contrast slate/charcoal | M1 | R2 | DONE |
| 5 | MFA Login Styling & Lightbox Modal Alignment | Add styles for .otp-inputs, .otp-box, .otp-submit-btn, and align receipt lightbox IDs | M1 | R1, R2 | DONE |
| 6 | Economy Tab Null Safety & Chart Rendering | Guard sub-game stats, concurrent Promise.allSettled, safe SVG chart rendering, leaderboards null guard | M2 | R3 | DONE |
| 7 | Configuration & Settings Remediation | Safe getters, paytable editor null guards, RTP calculators null safety, controlled error toasts | M2 | R4 | DONE |
| 8 | Cache-Busting & Session Resume | Bump APP_VERSION to "12" in main.py, check /api/admin/me on startup in admin.js | M2 | R5 | DONE |
| 9 | Full Regression & E2E Verification | 100% pass across 170+ pytest tests (208 passed), visual integrity and layout verification, forensic audit | M3 | Acceptance Criteria | DONE |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Layout & Bankio Styling Overhaul | `src/static/css/admin.css`, `src/templates/admin.html` | none | DONE |
| M2 | Frontend Logic, Settings & Session Resume | `src/static/js/admin.js`, `src/api/main.py` | M1 | DONE |
| M3 | Full Verification, E2E & Forensic Audit | Full test suite, viewports, forensic integrity checks | M1, M2 | DONE |

## Code Layout
- `src/static/css/admin.css` — Modified in M1
- `src/templates/admin.html` — Modified in M1
- `src/static/js/admin.js` — Modified in M2
- `src/api/main.py` — Modified in M2
