## 2026-08-27T09:53:55Z
You are worker_m2.
Your working directory is: /home/jonah/Github/bingo/.agents/worker_m2
Your original user request file is: /home/jonah/Github/bingo/.agents/ORIGINAL_REQUEST.md

You MUST read /home/jonah/Github/bingo/.agents/ORIGINAL_REQUEST.md first.

You are assigned Milestone M2: Frontend Logic, Settings, Error Remediation & Session Resume (Requirements R3, R4, R5).
You exclusively own these files:
- `src/static/js/admin.js`
- `src/api/main.py`

Review findings and exact code proposals in:
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_2/handoff.md` (R3 & R4 findings)
- `/home/jonah/Github/bingo/.agents/teamwork_preview_explorer_survey_3/handoff.md` (R5 findings)

Tasks:
1. In `src/api/main.py`:
   - Bump `APP_VERSION = "12"` at line 135 to invalidate static asset cache in all templates.
2. In `src/static/js/admin.js`:
   - **R3. Economy Tab Data Loading & Chart Rendering**:
     - Make `loadAviatorEconomy()`, `loadSlotsEconomy()`, `loadKenoEconomy()` completely null-safe: guard object access (`stats?.lifetime`, `stats?.today`), handle missing metrics with safe defaults, and ensure catch blocks guard element existence `if (el)`.
     - In `loadEconomy()`, use concurrent `await Promise.allSettled([loadSlotsEconomy(), loadKenoEconomy(), loadAviatorEconomy()])`.
     - In `renderEconomyMoneyFlowChart(timeSeries)`, guard day slicing: `const dayLabel = (d && d.day) ? String(d.day).slice(5) : \`D\${idx + 1}\`;`.
     - In `renderLeaderList(kind, rows)`, guard `if (!rows || !rows.length)`.
   - **R4. Configuration & Settings Tab Error Remediation & Permissions**:
     - Implement safe form getters (`getVal`, `getChk`, `getStr`) and use them in settings form submission handlers.
     - In `loadSettings()`, `loadSlotsSettings()`, `loadKenoSettings()`, `loadAviatorSettings()`, catch errors cleanly without triggering multiple cascading error toast storms.
     - In paytable editors and RTP calculations (`renderSlotsPaytableEditor`, `readSlotsPaytableEditor`, `updateEstimatedRtp`, `renderKenoPaytableTabs`, `renderKenoPaytableRows`, `kenoExactRtp`), add complete null checks for DOM containers and dictionary parameters.
     - Fix UI naming: `"Fruit Slots settings saved"` instead of `"Fruit Reels settings saved"`.
     - Fix receipt lightbox event listeners to match `admin.html` IDs: `#receipt-modal-close`, `#receipt-approve-btn`, `#receipt-reject-btn`.
   - **R5. Cache-Busting & Automatic Session Resume**:
     - Extract `establishAdminSession(me)` helper from `login()`.
     - In `main()`, probe `GET /api/admin/me` on startup. If valid, call `establishAdminSession(me)` immediately; if missing, expired, or 403, catch and call `renderModernMfaLogin()`.
3. Run `./.venv/bin/pytest` and verify that all 170+ tests pass with 100% success rate.
