# Investigation & Survey Report: R3 (Economy Tab) & R4 (Settings & Configuration Tab)

**Agent**: `teamwork_preview_explorer_survey_2`  
**Date**: 2026-08-27  
**Scope**: 
- **R3**: Economy Tab Data Loading, Chart Rendering, and Null Safety.
- **R4**: Configuration & Settings Tab Error Remediation, Paytable Editors, and Permissions.

---

## 1. Observation

### 1.1 Exact File Paths and Line Ranges Examined

1. **`src/static/js/admin.js`**:
   - `LOADERS` map and `LIVE_TABS` registry: Lines 161–185
   - Tab routing and navigation (`goToTab`, `setActiveTab`, `startLiveTabPolling`): Lines 187–250
   - Settings view switching (`wireCommandCenter`): Lines 283–298
   - Utilities (`escapeHtml`, `money`, `timeAgo`, `api`, `toast`): Lines 44–88
   - Safari Bingo settings loading (`loadSettings`): Lines 1651–1688
   - Safari Bingo settings form submission: Lines 1690–1730
   - Fruit Slots paytable editor, simulation RTP, and presets: Lines 1749–1860
   - Fruit Slots settings loading (`loadSlotsSettings`): Lines 1861–1890
   - Fruit Slots presets and form submission: Lines 1892–1937
   - Keno Master paytable editor, exact hypergeometric RTP, and tabs: Lines 1942–2021
   - Keno Master settings loading (`loadKenoSettings`): Lines 2022–2054
   - Keno Master presets and form submission: Lines 2056–2103
   - Aviator settings loading (`loadAviatorSettings`): Lines 2105–2129
   - Aviator presets and form submission: Lines 2131–2170
   - Bot tracks toggle and max bot configuration: Lines 2172–2200
   - Economy tab master loader (`loadEconomy`): Lines 2459–2523
   - 30-Day SVG Money Flow Bar Chart (`renderEconomyMoneyFlowChart`): Lines 2525–2588
   - Sub-game economy loaders (`loadAviatorEconomy`, `loadSlotsEconomy`, `loadKenoEconomy`): Lines 2590–2676
   - Economy leaderboards (`renderLeaderList`, `wireLeaderToggle`): Lines 2678–2707
   - Player ledger drilldown (`wireEconomySearch`, `loadUserEconomy`): Lines 2709–2776

2. **`src/templates/admin.html`**:
   - Tab 4: Economy & Platform Balances (`#tab-economy`): Lines 376–480
     - `#economy-wallets` (Live wallet liabilities grid: Real cash, bonus, won reserves)
     - `#economy-chart` (30-day SVG money flow chart container)
     - `#economy-summary` (12 lifetime transactional metric cards)
     - `#economy-slots-stats`, `#economy-keno-stats`, `#economy-aviator-stats` (sub-game breakdowns)
     - `#economy-user-search`, `#economy-user-load-btn`, `#economy-user-history` (player ledger)
     - `#economy-top-depositors`, `#economy-top-winners` (leaderboards)
   - Tab 10: System & Game Configuration (`#tab-settings`): Lines 834–1174
     - `.settings-workspace`, `.settings-nav` (sidebar with Bingo, Slots, Keno, Aviator view buttons)
     - `#settings-form` (`[data-settings-panel="bingo"]`)
     - `#slots-settings-form` (`[data-settings-panel="slots"]`) with `#slots-paytable-editor-rows`, `#ss-estimated-rtp`
     - `#keno-settings-form` (`[data-settings-panel="keno"]`) with `#keno-settings-paytable-tabs`, `#keno-paytable-editor-rows`, `#keno-estimated-rtp-help`
     - `#aviator-settings-form` (`[data-settings-panel="aviator"]`)
   - Role-based UI visibility: `.super-only` on settings and admin nav items (Lines 101, 105, 1274, 1278)

3. **`src/static/css/admin.css`**:
   - Economy tab layout and SVG chart styling: Lines 872–980
   - Settings workspace, navigation buttons, form sections, and savebar: Lines 1514–1630
   - Responsive breakpoints (desktop 2-column grid vs mobile 1-column layout): Lines 1812–1818

4. **Backend API Endpoints & Repositories**:
   - `src/api/routers/admin.py`:
     - `GET /api/admin/economy` (Lines 738–818)
     - `GET /api/admin/economy/user/{player_id}` (Lines 821–848)
     - `GET /api/admin/settings` (Lines 297–300), `PUT /api/admin/settings` (Lines 303–311)
     - `GET /api/admin/slots/settings` (Lines 855–865), `PUT /api/admin/slots/settings` (Lines 887–950), `GET /api/admin/slots/stats` (Lines 980–986)
     - `GET /api/admin/keno/settings` (Lines 992–1002), `PUT /api/admin/keno/settings` (Lines 1024–1080), `GET /api/admin/keno/stats` (Lines 1112–1118)
     - `GET /api/admin/aviator/settings` (Lines 1166–1177), `PUT /api/admin/aviator/settings` (Lines 1198–1235), `GET /api/admin/aviator/stats` (Lines 1160–1164)
   - `src/repositories/transaction_repository.py`: Lines 120–224 (`get_economy_summary`, `get_economy_time_series`, `get_top_depositors`, `get_top_winners`, `list_by_player_full`)
   - `src/repositories/player_repository.py`: Lines 88–99 (`get_wallet_totals`)
   - `src/services/slots_service.py`, `src/services/keno_service.py`, `src/services/aviator_service.py` (`admin_stats`, `estimate_rtp`, `apply_preset`)

5. **Test Suite Execution**:
   - Command `./.venv/bin/pytest src/tests` executed: 170 tests collected and **170 passed (100%)** in 110.75s.

---

## 2. Logic Chain

### 2.1 Analysis of R3: Economy Tab Data Loading & Chart Rendering

```
┌─────────────────────────┐     GET /api/admin/economy     ┌────────────────────────────────┐
│   admin.js:loadEconomy   ├───────────────────────────────►│  admin.py:admin_economy_summary│
└────────────┬────────────┘                                └───────────────┬────────────────┘
             │                                                             │
             ├─► #economy-wallets (Real, Bonus, Won) ◄─────────────────────┤ (wallet_totals)
             ├─► renderEconomyMoneyFlowChart (SVG)   ◄─────────────────────┤ (time_series)
             ├─► #economy-summary (12 lifetime KPIs) ◄─────────────────────┤ (summary)
             ├─► renderLeaderList (Depositors/Winners) ◄───────────────────┤ (top_depositors/winners)
             │
             ├─► loadSlotsEconomy()   ─► GET /api/admin/slots/stats   ─► #economy-slots-stats
             ├─► loadKenoEconomy()    ─► GET /api/admin/keno/stats    ─► #economy-keno-stats
             └─► loadAviatorEconomy() ─► GET /api/admin/aviator/stats ─► #economy-aviator-stats
```

1. **API Response & Contract Mapping**:
   - `GET /api/admin/economy` aggregates data from `TransactionRepository` and `PlayerRepository`.
   - The response payload contains:
     - `summary`: All integer-coerced fields (`total_deposited`, `total_withdrawn`, `total_stakes_collected`, `total_payouts`, `total_refunds`, `net_house_margin`, `total_free_credit_issued`, `total_referral_bonuses`, `active_wallets`, `deposit_count`, `withdrawal_count`, `stake_count`, `total_real_balance`, `total_bonus_balance`, `total_won_balance`).
     - `time_series`: Array of daily objects (`day`, `deposited`, `withdrawn`, `stakes`, `payouts`, `refunds`, `net`).
     - `top_depositors` & `top_winners`: Arrays with `player_id`, `display_name`, `telegram_id`, `total_deposited` / `total_won`, `deposit_count` / `win_count`.
2. **Identified Flaws & Error Vulnerabilities in Economy Tab**:
   - **Vulnerability 1: Unhandled DOM queries in sub-game catch blocks**:
     In `loadAviatorEconomy()` (line 2614), `loadSlotsEconomy()` (line 2644), and `loadKenoEconomy()` (line 2674):
     ```javascript
     } catch (e) {
       document.getElementById("economy-aviator-stats").innerHTML = emptyState("✈️", "Couldn't load Aviator stats.");
     }
     ```
     If `#economy-aviator-stats` does not exist or was renamed, `document.getElementById(...)` returns `null`. Accessing `.innerHTML` throws `TypeError: Cannot set properties of null (reading 'innerHTML')`. This unhandled exception escapes the sub-function, caught by `loadEconomy()`'s outer catch block, and triggers a user-facing error toast: `"Failed to load economy data: Cannot set properties of null"`.
   - **Vulnerability 2: Undefined / Null Object Properties in Sub-Game Stats**:
     In `loadSlotsEconomy()` / `loadKenoEconomy()` / `loadAviatorEconomy()`:
     `const life = stats.lifetime, today = stats.today;`
     `const netMargin = Number(life.total_wagered) - Number(life.total_paid_out);`
     If the backend returns an empty object or omitted sub-objects when stats have no entries, `life.total_wagered` causes `TypeError: Cannot read properties of undefined (reading 'total_wagered')`.
   - **Vulnerability 3: Sequential Await Bottleneck**:
     In `loadEconomy()` lines 2517–2519:
     ```javascript
     await loadSlotsEconomy();
     await loadKenoEconomy();
     await loadAviatorEconomy();
     ```
     These three sub-game stats calls are made serially. Using `await Promise.allSettled([loadSlotsEconomy(), loadKenoEconomy(), loadAviatorEconomy()])` ensures parallel execution and fault isolation.
   - **Vulnerability 4: 30-Day SVG Money Flow Chart Robustness**:
     In `renderEconomyMoneyFlowChart(timeSeries)` (lines 2525–2588):
     - Correctly computes dynamic SVG width `Math.max(timeSeries.length * 32, 600)`, 24px column width, and 3 sub-bars (Deposits `#0f3e36`, Stakes `#3b82f6`, Payouts `#f59e0b`).
     - If `timeSeries` contains a null element or `d.day` is undefined/null, `d.day.slice(5)` throws `TypeError`. A safe slice `(d?.day ? String(d.day).slice(5) : \`D\${idx + 1}\`)` avoids this.
   - **Vulnerability 5: Leaderboards and User Economy Drilldown Null Safety**:
     In `renderLeaderList(kind, rows)` (line 2681), `if (!rows.length)` throws `TypeError` if `rows` is passed as `undefined` or `null`. Guarding `if (!rows || !rows.length)` provides complete defensive coverage.

---

### 2.2 Analysis of R4: Configuration & Settings Tab Error Remediation & Permissions

```
┌───────────────────────────┐     goToTab("settings")     ┌────────────────────────────────────────┐
│   LOADERS.settings        ├────────────────────────────►│ Promise.allSettled([                   │
└───────────────────────────┘                             │   loadSettings(),                      │
                                                          │   loadSlotsSettings(),                 │
                                                          │   loadKenoSettings(),                  │
                                                          │   loadAviatorSettings()                │
                                                          │ ])                                     │
                                                          └────────────────────────────────────────┘
```

1. **Form Loading & Control Population**:
   - `loadSettings()`: Uses helper functions `setChk` and `setVal` to safely set values in form controls.
   - `loadSlotsSettings()`: Loads bet options, default bet, active lines, stop-loss limit, and calls `renderSlotsPaytableEditor(s.symbol_weights, s.payouts)`.
   - `loadKenoSettings()`: Loads bet options, default bet, max payout per ticket, tickets per player, timings, and calls `renderKenoPaytableTabs()` and `renderKenoPaytableRows()`.
   - `loadAviatorSettings()`: Loads min bet, max bet, house edge, growth rate, betting window, crashed pause, max cap.
2. **Identified Flaws & Error Vulnerabilities in Settings Tab**:
   - **Vulnerability 1: Cascading Error Toast Storm**:
     In `loadSettings()`, `loadSlotsSettings()`, `loadKenoSettings()`, `loadAviatorSettings()`:
     Each function catches errors independently and calls `toast("Failed to load ...", "error")`. If permissions fail (e.g. 403 Forbidden) or network drops, 4 separate error toasts fire simultaneously, overwhelming the UI.
     *Remediation*: Catch errors cleanly without spamming multiple toasts, and render informative empty/error states within the specific setting panels.
   - **Vulnerability 2: Paytable Editor Missing Null Guards**:
     - `renderSlotsPaytableEditor(weights, payouts)` (line 1759): `const container = document.getElementById("slots-paytable-editor-rows");` is accessed without a null check before `.innerHTML`. If `weights` or `payouts` is undefined, `weights[sym]` throws.
     - `readSlotsPaytableEditor()` (line 1790): Direct query selector `.querySelector(".spe-weight").value` throws if an input element is not in DOM.
     - `updateEstimatedRtp()` (line 1812): `const rtpEl = document.getElementById("ss-estimated-rtp");` is accessed without a null check before `.textContent`.
     - `renderKenoPaytableTabs()` and `renderKenoPaytableRows()` (lines 1968, 1986): `tabs` and `container` elements accessed without null checks before `.innerHTML`.
     - `kenoExactRtp(payouts, picksCount)` (line 1958): `const counts = payouts[String(picksCount)] || {};` throws `TypeError` if `payouts` is null/undefined.
   - **Vulnerability 3: Direct DOM Element Access in Form Submit Handlers**:
     In form submit handlers for Bingo (lines 1696–1723), Slots (lines 1919–1930), Keno (lines 2082–2095), and Aviator (lines 2151–2162):
     Values are read via `Number(document.getElementById("...").value)` or `.checked` without verifying that the element exists. If any input is not rendered or removed, submission throws `TypeError`.
     *Remediation*: Standardize on safe getter utilities (`getVal`, `getChk`, `getStr`).
   - **Vulnerability 4: Super Admin vs Regular Admin Permissions**:
     - In backend `src/api/routers/admin.py`:
       - `GET /api/admin/settings`, `GET /api/admin/slots/settings`, `GET /api/admin/keno/settings`, `GET /api/admin/aviator/settings` use `require_admin_dep` (accessible to all authenticated admins).
       - `PUT /api/admin/settings` enforces Super Admin check in `AdminService.update_settings()`, returning 403 Forbidden (`NotSuperAdminError`) for regular admins.
       - Other mutation endpoints (`/api/admin/admins`, `/api/admin/users/.../ban`, etc.) enforce `require_super_admin_dep`.
     - In frontend `admin.js`:
       - Nav items for Settings and Admins have `.super-only` class and are hidden for regular admins.
       - However, if a regular admin accesses settings or submits changes, 403 error must be caught gracefully and displayed with a clear permission message rather than crashing the page or throwing uncaught exceptions.
   - **Vulnerability 5: Naming Inconsistency**:
     In `slots-settings-form` submit handler (line 1932):
     `toast("Fruit Reels settings saved", "success");`
     In `admin.html` and UI branding, the title is "Fruit Slots" (`toast("Fruit Slots settings saved", "success");`).

---

## 3. Caveats

1. **Read-Only Scope**: This report is strictly an analytical investigation without direct source code modification.
2. **Live Runtime Dependency**: In live production, `/api/admin/economy` queries database tables (`transactions`, `wallets`, `players`). In staging or offline environments with empty tables, the API gracefully returns zeroed summaries, but the UI must remain 100% null-safe.
3. **Telegram WebApp Context**: The admin panel runs inside Telegram Mini App and desktop browsers; all clipboard actions and input focus handlers must account for mobile virtual keyboards.

---

## 4. Conclusion

Both the Economy Tab and Configuration Tab have strong architectural foundations matching the Bankio design system. However, several specific null-safety gaps, potential `TypeError` triggers, unchecked DOM lookups in catch handlers, and multi-toast error storms exist.

### Precise Proposed Code Fixes

#### Fix 1: Hardened Sub-Game Economy Loaders in `src/static/js/admin.js`
Replace lines 2590–2676 with defensive implementations:

```javascript
async function loadAviatorEconomy() {
  const el = document.getElementById("economy-aviator-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/aviator/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const betCount = Number(life.bet_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = betCount > 0 ? `${((winCount / betCount) * 100).toFixed(1)}%` : "—";
    
    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Lifetime bets", value: `${betCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "House Edge", value: `${stats?.house_edge_percent ?? 4}%`, accent: "var(--gold)" },
      { label: "Bets today", value: `${today.bet_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("✈️", "Couldn't load Aviator stats.");
  }
}

async function loadSlotsEconomy() {
  const el = document.getElementById("economy-slots-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/slots/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const spinCount = Number(life.spin_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = spinCount > 0 ? `${((winCount / spinCount) * 100).toFixed(1)}%` : "—";

    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Outstanding bonus liability", value: money(stats?.total_bonus_liability || 0), accent: "var(--accent)" },
      { label: "Lifetime spins", value: `${spinCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "Estimated RTP", value: `${stats?.estimated_rtp ?? "—"}%`, accent: "var(--gold)" },
      { label: "Spins today", value: `${today.spin_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("🎰", "Couldn't load Fruit Slots stats.");
  }
}

async function loadKenoEconomy() {
  const el = document.getElementById("economy-keno-stats");
  if (!el) return;
  try {
    const stats = await api("/api/admin/keno/stats");
    const life = (stats && stats.lifetime) || {};
    const today = (stats && stats.today) || {};
    const netMargin = Number(life.total_wagered || 0) - Number(life.total_paid_out || 0);
    const ticketCount = Number(life.ticket_count || 0);
    const winCount = Number(life.win_count || 0);
    const winRate = ticketCount > 0 ? `${((winCount / ticketCount) * 100).toFixed(1)}%` : "—";
    const avgRtp = kenoAverageRtp(stats?.estimated_rtp);

    el.innerHTML = [
      { label: "Total wagered", value: money(life.total_wagered || 0), accent: "var(--info)" },
      { label: "Total paid out", value: money(life.total_paid_out || 0), accent: "var(--gold)" },
      { label: "Net house margin", value: money(netMargin), accent: netMargin >= 0 ? "var(--pos)" : "var(--neg)" },
      { label: "Outstanding bonus liability", value: money(stats?.total_bonus_liability || 0), accent: "var(--accent)" },
      { label: "Lifetime tickets", value: `${ticketCount}`, accent: "var(--text)" },
      { label: "Win rate", value: winRate, accent: "var(--pos)" },
      { label: "Unique players", value: `${life.unique_players || 0}`, accent: "var(--text)" },
      { label: "Avg. estimated RTP", value: `${avgRtp}%`, accent: "var(--gold)" },
      { label: "Tickets today", value: `${today.ticket_count || 0}`, accent: "var(--info)" },
      { label: "Wagered today", value: money(today.total_wagered || 0), accent: "var(--info)" },
      { label: "Access", value: stats?.admin_only_mode ? "Admin-only" : "Public", accent: stats?.admin_only_mode ? "var(--warn)" : "var(--pos)" },
      { label: "Status", value: stats?.enabled !== false ? "Enabled" : "Disabled", accent: stats?.enabled !== false ? "var(--pos)" : "var(--neg)" },
    ].map((k) => `
      <div class="stat-card" style="border-left-color:${k.accent};">
        <div class="stat-label">${k.label}</div>
        <div class="stat-value" style="color:${k.accent};font-size:1rem;">${k.value}</div>
      </div>
    `).join("");
  } catch (e) {
    if (el) el.innerHTML = emptyState("🎱", "Couldn't load Keno Master stats.");
  }
}
```

#### Fix 2: Concurrent Sub-Game Loading in `loadEconomy()`
In `loadEconomy()`, replace lines 2517–2519 with:
```javascript
    await Promise.allSettled([
      loadSlotsEconomy(),
      loadKenoEconomy(),
      loadAviatorEconomy(),
    ]);
```

#### Fix 3: Null Safety in `renderEconomyMoneyFlowChart()` and `renderLeaderList()`
- In `renderEconomyMoneyFlowChart(timeSeries)`:
  Safely handle date slice: `const dayLabel = (d && d.day) ? String(d.day).slice(5) : \`D\${idx + 1}\`;`
- In `renderLeaderList(kind, rows)`:
  Change line 2681 from `if (!rows.length)` to `if (!rows || !rows.length)`.

#### Fix 4: Paytable Editor Null Guards in `src/static/js/admin.js`
- In `renderSlotsPaytableEditor(weights = {}, payouts = {})`:
  Add `const container = document.getElementById("slots-paytable-editor-rows"); if (!container) return;`
  Use safe indexing `(weights && weights[sym]) ?? 0` and `(payouts && payouts[sym]) || {}`.
- In `readSlotsPaytableEditor()`:
  Use optional chaining: `Number(row.querySelector(".spe-weight")?.value) || 0`.
- In `updateEstimatedRtp()`:
  Add `const rtpEl = document.getElementById("ss-estimated-rtp"); if (!rtpEl) return;`.
- In `renderKenoPaytableTabs()`:
  Add `const tabs = document.getElementById("keno-settings-paytable-tabs"); if (!tabs) return;`.
- In `renderKenoPaytableRows()`:
  Add `const container = document.getElementById("keno-paytable-editor-rows"); if (!container) return;`.
- In `kenoExactRtp(payouts, picksCount)`:
  Add `const counts = (payouts && payouts[String(picksCount)]) || {};`.

#### Fix 5: Safe Form Getters & Controlled Error Toasting in Settings
Add safe DOM getters:
```javascript
const getVal = (id, def = 0) => { const el = document.getElementById(id); return el ? Number(el.value) : def; };
const getChk = (id, def = false) => { const el = document.getElementById(id); return el ? el.checked : def; };
const getStr = (id, def = "") => { const el = document.getElementById(id); return el ? el.value.trim() : def; };
```
Update all settings form submissions to use these safe getters. In `loadSettings()`, `loadSlotsSettings()`, `loadKenoSettings()`, and `loadAviatorSettings()`, log errors with `console.error` and prevent multiple cascading toasts when opening the Configuration tab.

---

## 5. Verification Method

To independently verify the implementation and findings:

1. **Automated Test Suite**:
   Execute the full test suite to ensure no backend regressions:
   ```bash
   ./.venv/bin/pytest src/tests
   ```
   *Expected outcome*: 170 passed (100%).

2. **Frontend Static Inspection**:
   - Verify `admin.js` has zero references to `.value` or `.checked` on unchecked DOM element lookups.
   - Verify all `document.getElementById(...)` inside `catch` blocks are guarded with `if (el)`.
   - Verify `LOADERS.economy` and `LOADERS.settings` execute without uncaught promise rejections.

3. **Browser Console & UI Tab Verification**:
   - In browser developer tools, switch between Overview, Economy, and Configuration tabs.
   - Verify that switching to the Economy tab renders wallet liabilities, 30-day SVG money flow chart, 12 lifetime metrics, and 3 sub-game breakdown panels cleanly with zero console errors.
   - In the Configuration tab, switch between Safari Bingo, Fruit Slots, Keno Master, and Aviator subtabs (`[data-settings-view]`), adjust paytable multipliers and weights, and verify that RTP estimates calculate and update live without throwing DOM exceptions.

4. **Invalidation Conditions**:
   - If any `TypeError: Cannot read properties of undefined` appears in the browser console when opening Economy or Settings tabs.
   - If any paytable tab button fails to update the row multiplier inputs.
   - If a non-super admin login triggers multiple cascading error toasts upon tab switching.
