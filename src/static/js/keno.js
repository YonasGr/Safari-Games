// Keno Master - Mini App frontend
//
// Unlike Fruit Reels (one atomic request/response per spin), Keno is a
// shared, round-based game: every player watching at the same moment is
// in the same round, and that round moves through betting -> drawing ->
// result phases purely as a function of time. This file polls
// /api/keno/state roughly once a second to stay in sync with the phase,
// the countdown, the (server-decided, never client-computed - see
// KenoService) drawn numbers, and this player's own tickets for the
// round. Placing a ticket is still one atomic request: by the time
// /api/keno/ticket returns, the stake is already debited server-side.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

window.addEventListener("error", (e) => {
  console.error("Keno Master error:", e.error || e.message);
  try { toast(`Error: ${e.message || "something went wrong"}`, "error"); } catch (_) { /* toast itself unavailable */ }
});
window.addEventListener("unhandledrejection", (e) => {
  console.error("Keno Master unhandled rejection:", e.reason);
  try { toast(`Error: ${e.reason?.message || "something went wrong"}`, "error"); } catch (_) { /* toast itself unavailable */ }
});

const API = "";
const POLL_MS = 1000;

const state = {
  playerId: null,
  telegramId: null,
  betOptions: [5, 10, 20, 50, 100],
  betIndex: 1,
  maxPicks: 10,
  minPicks: 1,
  totalNumbers: 80,
  payouts: {},
  realBalance: 0,
  wonBalance: 0,
  bonusBalance: 0,
  roundId: null,
  phase: "betting",
  remainingMs: 0,
  betWindowSeconds: 30,
  drawIntervalSeconds: 2,
  resultPauseSeconds: 6,
  drawCount: 20,
  ballsRevealed: 0,
  drawnNumbers: [],
  myTickets: [],
  recentRounds: [],
  activeTab: "game",
  selectedPicks: new Set(),
  ticketLocked: false,
  placing: false,
  loaded: false,
  lastResultRoundShown: null,
  lastCurrentBall: null,
};

function betAmount() { return state.betOptions[state.betIndex]; }
function totalAvailable() { return state.realBalance + state.bonusBalance; }

function initIdentity() {
  const user = tg?.initDataUnsafe?.user;
  if (user) {
    state.telegramId = String(user.id);
    state.playerId = `tg_${user.id}`;
    return;
  }
  throw new Error("For your security, this game must be opened from the official Telegram bot.");
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;
  const res = await fetch(`${API}${path}`, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.detail || `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

function showView(id) {
  document.querySelectorAll(".keno-view").forEach((el) => el.classList.remove("active"));
  document.getElementById(id).classList.add("active");
}

let toastTimer = null;
function toast(message, type = "info") {
  const el = document.getElementById("keno-toast");
  el.textContent = message;
  el.className = `keno-toast ${type === "error" ? "error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
}

// ---------------------------------------------------------------------
// Balances
// ---------------------------------------------------------------------
function renderBalances() {
  document.getElementById("keno-balance-real").textContent = state.realBalance;
  // Bonus balance stays tracked (still spendable, see totalAvailable) but
  // is no longer shown as its own pill here - per-game headers show real
  // balance only; the full picture lives on the hub (/app).
}

// ---------------------------------------------------------------------
// Number board
// ---------------------------------------------------------------------
function buildBoard() {
  const board = document.getElementById("keno-board");
  board.innerHTML = "";
  for (let n = 1; n <= state.totalNumbers; n++) {
    const btn = document.createElement("button");
    btn.className = "keno-cell";
    btn.type = "button";
    btn.textContent = String(n);
    btn.dataset.num = String(n);
    btn.addEventListener("click", () => togglePick(n));
    board.appendChild(btn);
  }
}

function togglePick(n) {
  if (state.phase !== "betting") {
    toast("Betting is closed until the next round.", "error");
    return;
  }
  if (state.ticketLocked) {
    toast("You've already placed a ticket this round - wait for the next round to pick again.", "error");
    return;
  }
  if (state.selectedPicks.has(n)) {
    state.selectedPicks.delete(n);
  } else {
    if (state.selectedPicks.size >= state.maxPicks) {
      toast(`You can pick up to ${state.maxPicks} numbers.`, "error");
      return;
    }
    state.selectedPicks.add(n);
  }
  renderBoard();
  renderControls();
  renderOddsCard();
}

function quickPick() {
  if (state.phase !== "betting" || state.ticketLocked) return;
  state.selectedPicks.clear();
  const pool = Array.from({ length: state.totalNumbers }, (_, i) => i + 1);
  const target = Math.max(state.minPicks, Math.min(state.maxPicks, 5));
  while (state.selectedPicks.size < target && pool.length) {
    const idx = Math.floor(Math.random() * pool.length);
    state.selectedPicks.add(pool.splice(idx, 1)[0]);
  }
  renderBoard();
  renderControls();
  renderOddsCard();
}

function clearPicks() {
  if (state.phase !== "betting" || state.ticketLocked) return;
  state.selectedPicks.clear();
  renderBoard();
  renderControls();
  renderOddsCard();
}

function renderBoard() {
  const drawnSoFar = new Set(state.drawnNumbers.slice(0, state.ballsRevealed));
  const locked = state.phase !== "betting" || state.ticketLocked;
  document.querySelectorAll(".keno-cell").forEach((cell) => {
    const n = Number(cell.dataset.num);
    cell.classList.toggle("picked", state.selectedPicks.has(n));
    cell.classList.toggle("drawn", drawnSoFar.has(n));
    cell.classList.toggle("locked-unpicked", locked && !state.selectedPicks.has(n) && !drawnSoFar.has(n));
    cell.disabled = locked;
  });
}

// On mobile/Telegram Mini App screen space is precious, and once betting
// closes the 80-number board is no longer actionable anyway - so it (and
// the now-inert pick/bet controls) hide entirely, leaving the drawn-call
// card and the "Reserving" panel (which now doubles as the player's own
// numbers tracker, see renderOddsCard) as the sole focus.
function renderPhaseVisibility() {
  const roundInPlay = state.phase !== "betting";
  document.getElementById("keno-board").classList.toggle("hidden", roundInPlay);
  document.querySelector(".keno-picks-row").classList.toggle("hidden", roundInPlay);
  document.querySelector(".keno-bet-row").classList.toggle("hidden", roundInPlay);
}

function renderDrawnStrip() {
  const strip = document.getElementById("keno-drawn-strip");
  const revealed = state.drawnNumbers.slice(0, state.ballsRevealed);
  if (!revealed.length) {
    strip.innerHTML = `<span class="muted small">Draw appears here once betting closes…</span>`;
    return;
  }
  strip.innerHTML = "";
  revealed.forEach((n) => {
    const ball = document.createElement("span");
    ball.className = `keno-drawn-ball ${state.selectedPicks.has(n) ? "hit" : ""}`;
    ball.textContent = String(n);
    strip.appendChild(ball);
  });
}

function renderCurrentBall() {
  const revealed = state.drawnNumbers.slice(0, state.ballsRevealed);
  const badge = document.getElementById("keno-current-ball");
  const latest = revealed.length ? revealed[revealed.length - 1] : null;
  if (latest === null) {
    badge.textContent = "–";
    badge.classList.add("empty");
    badge.classList.remove("pop");
    state.lastCurrentBall = null;
    return;
  }
  badge.classList.remove("empty");
  if (state.lastCurrentBall !== latest) {
    badge.textContent = String(latest);
    state.lastCurrentBall = latest;
    // Retrigger the pop animation even if the class was already present.
    badge.classList.remove("pop");
    void badge.offsetWidth; // force reflow so the animation restarts
    badge.classList.add("pop");
  }
}

// ---------------------------------------------------------------------
// Round phase / countdown
// ---------------------------------------------------------------------
function renderRoundBar() {
  const label = document.getElementById("keno-phase-label");
  const map = { betting: "BETTING OPEN", drawing: "DRAWING…", result: "ROUND RESULTS" };
  label.textContent = map[state.phase] || state.phase.toUpperCase();
  label.className = `keno-phase-label ${state.phase}`;
  document.getElementById("keno-round-id").textContent = `Round #${state.roundId}`;
}

// ---------------------------------------------------------------------
// My tickets (current round)
// ---------------------------------------------------------------------
// A ticket is settled server-side the instant betting closes (see
// KenoService._settle_round) - but showing that result the moment
// drawing STARTS would be jarring ("round just started and it already
// says I lost"). So the client withholds the outcome until every ball
// has actually been revealed, even though the numbers were technically
// decided already.
function isRevealComplete() {
  return state.phase === "result" || state.ballsRevealed >= state.drawCount;
}

function renderMyTickets() {
  const wrap = document.getElementById("keno-my-tickets");
  wrap.innerHTML = "";
  if (!state.myTickets.length) return;
  const revealComplete = isRevealComplete();
  state.myTickets.forEach((t) => {
    const showResult = t.settled && revealComplete;
    const row = document.createElement("div");
    row.className = `keno-ticket-row ${showResult && t.is_win ? "win" : ""}`;
    const picksHtml = t.picks.map((n) => `<span>${n}</span>`).join("");
    const status = showResult ? (t.is_win ? `+${t.payout_amount} ETB` : "No win") : "Awaiting draw…";
    row.innerHTML = `
      <div class="keno-ticket-picks">${picksHtml}</div>
      <div class="keno-ticket-meta">
        <div class="keno-ticket-payout ${showResult && t.is_win ? "positive" : ""}">${t.bet_amount} ETB bet</div>
        <div class="keno-ticket-status">${status}</div>
      </div>
    `;
    wrap.appendChild(row);
  });
}

function setResultBanner(text, type) {
  const banner = document.getElementById("keno-result-banner");
  banner.textContent = text;
  banner.className = `keno-result-banner ${type || ""}`;
  banner.classList.toggle("hidden", !text);
}

function maybeAnnounceResult() {
  if (!isRevealComplete()) return;
  const settled = state.myTickets.filter((t) => t.settled);
  if (!settled.length) return;
  if (state.lastResultRoundShown === state.roundId) return;
  state.lastResultRoundShown = state.roundId;
  const totalPayout = settled.reduce((sum, t) => sum + (t.is_win ? t.payout_amount : 0), 0);
  if (totalPayout > 0) {
    setResultBanner(`🎉 You won ${totalPayout} ETB this round!`, "win");
    tg?.HapticFeedback?.notificationOccurred?.("success");
  } else {
    setResultBanner("No win this round - good luck next time!", "lose");
    tg?.HapticFeedback?.notificationOccurred?.("warning");
  }
}

// ---------------------------------------------------------------------
// Bet + ticket controls
// ---------------------------------------------------------------------
function adjustBet(direction) {
  state.betIndex = Math.max(0, Math.min(state.betOptions.length - 1, state.betIndex + direction));
  renderControls();
  renderOddsCard();
}

function renderControls() {
  document.getElementById("keno-bet-amount").textContent = betAmount();
  document.getElementById("keno-picks-selected").textContent = state.selectedPicks.size;
  document.getElementById("keno-picks-max").textContent = state.maxPicks;

  const bettingOpen = state.phase === "betting";
  const canAfford = totalAvailable() >= betAmount();
  const hasPicks = state.selectedPicks.size >= state.minPicks;

  const playBtn = document.getElementById("keno-play-btn");
  playBtn.disabled = state.placing || !bettingOpen || !canAfford || !hasPicks || state.ticketLocked;
  const label = playBtn.querySelector(".keno-play-btn-label");
  if (state.ticketLocked) label.textContent = "TICKET PLACED ✓";
  else if (!bettingOpen) label.textContent = "BETTING CLOSED";
  else if (!hasPicks) label.textContent = "PICK A NUMBER";
  else if (!canAfford) label.textContent = "NOT ENOUGH BALANCE";
  else label.textContent = "PLACE TICKET";

  document.getElementById("keno-bet-minus").disabled = state.placing || state.betIndex <= 0 || state.ticketLocked;
  document.getElementById("keno-bet-plus").disabled = state.placing || state.betIndex >= state.betOptions.length - 1 || state.ticketLocked;
  document.getElementById("keno-quickpick-btn").disabled = !bettingOpen || state.ticketLocked;
  document.getElementById("keno-clear-btn").disabled = !bettingOpen || state.ticketLocked;
}

async function onPlaceTicket() {
  if (state.placing) return;
  if (state.phase !== "betting") {
    toast("Betting is closed for this round.", "error");
    return;
  }
  if (totalAvailable() < betAmount()) {
    toast("Not enough balance for that bet.", "error");
    return;
  }
  state.placing = true;
  renderControls();
  try {
    const res = await api("/api/keno/ticket", {
      method: "POST",
      body: JSON.stringify({
        player_id: state.playerId,
        picks: Array.from(state.selectedPicks),
        bet_amount: betAmount(),
      }),
    });
    state.realBalance = res.real_balance;
    state.wonBalance = res.won_balance;
    state.bonusBalance = res.bonus_balance;
    renderBalances();
    toast("Ticket placed - good luck! Your numbers stay marked on the board.", "info");
    tg?.HapticFeedback?.impactOccurred?.("light");
    // Keep the picks marked on the board for the whole round instead of
    // clearing them - that's the whole point of watching your numbers
    // light up as they're called. Lock further edits since the ticket
    // is already committed; picks reset automatically at the next round.
    state.ticketLocked = true;
    renderBoard();
    await refreshState();
  } catch (e) {
    toast(e.message || "Couldn't place that ticket.", "error");
  } finally {
    state.placing = false;
    renderControls();
  }
}

// ---------------------------------------------------------------------
// Paytable + history modals
// ---------------------------------------------------------------------
// ---------------------------------------------------------------------
// Live odds / "Reserving" card - exact (not simulated) probabilities,
// computed instantly client-side from the current pick count + bet, the
// same hypergeometric math KenoService.estimate_rtp uses server-side.
// Keno's outcome distribution has a closed form (unlike Fruit Slots'
// line-based reels), so this is both accurate and free of round trips.
// ---------------------------------------------------------------------
function kenoLogComb(n, r) {
  if (r < 0 || r > n) return -Infinity;
  function logFact(x) { let s = 0; for (let i = 2; i <= x; i++) s += Math.log(i); return s; }
  return logFact(n) - logFact(r) - logFact(n - r);
}
function kenoHyperPmf(total, drawn, picks, hits) {
  if (hits < 0 || hits > picks || hits > drawn || (picks - hits) > (total - drawn)) return 0;
  const logP = kenoLogComb(picks, hits) + kenoLogComb(total - picks, drawn - hits) - kenoLogComb(total, drawn);
  return Math.exp(logP);
}

function renderOddsCard() {
  const card = document.getElementById("keno-odds-card");
  const picksCount = state.selectedPicks.size;
  if (!picksCount) {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");
  card.classList.toggle("focus-mode", state.phase !== "betting");

  const drawnSoFar = new Set(state.drawnNumbers.slice(0, state.ballsRevealed));
  const picksSorted = Array.from(state.selectedPicks).sort((a, b) => a - b);
  document.getElementById("keno-odds-picks").innerHTML = picksSorted
    .map((n) => `<span class="${drawnSoFar.has(n) ? "hit" : ""}">${n}</span>`)
    .join("");

  const counts = state.payouts[String(picksCount)] || {};
  const hitsSorted = Object.keys(counts).map(Number).sort((a, b) => b - a);
  const bet = betAmount();
  const rows = document.getElementById("keno-odds-rows");
  if (!hitsSorted.length) {
    rows.innerHTML = `<p class="muted small">No payouts configured for ${picksCount} picks.</p>`;
    return;
  }
  rows.innerHTML = hitsSorted.map((hits) => {
    const p = kenoHyperPmf(state.totalNumbers, state.drawCount, picksCount, hits);
    const chancePct = (p * 100).toFixed(2);
    const payout = counts[hits] * bet;
    return `
      <div class="keno-odds-row">
        <span>${hits}/${picksCount} hits</span>
        <span class="keno-odds-chance">${chancePct}% chance</span>
        <span class="keno-odds-payout">+${payout} ETB</span>
      </div>
    `;
  }).join("");
}

function renderPaytableTabs() {
  const tabs = document.getElementById("keno-paytable-tabs");
  tabs.innerHTML = "";
  for (let n = state.minPicks; n <= state.maxPicks; n++) {
    if (!state.payouts[String(n)]) continue;
    const btn = document.createElement("button");
    btn.className = `keno-paytable-tab ${n === 5 ? "active" : ""}`;
    btn.type = "button";
    btn.textContent = `${n} Pick${n > 1 ? "s" : ""}`;
    btn.dataset.picks = String(n);
    btn.addEventListener("click", () => {
      tabs.querySelectorAll(".keno-paytable-tab").forEach((t) => t.classList.remove("active"));
      btn.classList.add("active");
      renderPaytableList(n);
    });
    tabs.appendChild(btn);
  }
  const firstAvailable = Object.keys(state.payouts).map(Number).sort((a, b) => a - b)[0] || 1;
  const defaultPicks = state.payouts["5"] ? 5 : firstAvailable;
  const activeTab = tabs.querySelector(".keno-paytable-tab.active") || tabs.querySelector(`[data-picks="${defaultPicks}"]`);
  if (activeTab) {
    tabs.querySelectorAll(".keno-paytable-tab").forEach((t) => t.classList.remove("active"));
    activeTab.classList.add("active");
  }
  renderPaytableList(defaultPicks);
}

function renderPaytableList(picksCount) {
  const list = document.getElementById("keno-paytable-list");
  list.innerHTML = "";
  const counts = state.payouts[String(picksCount)] || {};
  const hitsSorted = Object.keys(counts).map(Number).sort((a, b) => b - a);
  if (!hitsSorted.length) {
    list.innerHTML = `<p class="muted small">No payouts configured for this pick count.</p>`;
    return;
  }
  hitsSorted.forEach((hits) => {
    const row = document.createElement("div");
    row.className = "keno-paytable-row";
    row.innerHTML = `
      <span>${hits} of ${picksCount} hit${hits > 1 ? "s" : ""}</span>
      <span class="keno-paytable-multiplier">${counts[hits]}×</span>
    `;
    list.appendChild(row);
  });
}

async function loadHistoryTab() {
  const list = document.getElementById("keno-history-list");
  list.innerHTML = `<p class="muted small">Loading…</p>`;
  try {
    const res = await api(`/api/keno/history?player_id=${state.playerId}&limit=30`);
    state.historyTickets = res.tickets;
    if (!res.tickets.length) {
      list.innerHTML = `<p class="muted small">No tickets yet - good luck!</p>`;
      return;
    }
    list.innerHTML = "";
    res.tickets.forEach((t) => {
      const row = document.createElement("div");
      row.className = `keno-history-row ${t.is_win ? "win" : ""}`;
      const picksHtml = t.picks.map((n) => `<span>${n}</span>`).join("");
      const time = new Date(t.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      const status = t.settled ? (t.is_win ? `+${t.payout_amount}` : "—") : "Pending";
      row.innerHTML = `
        <div>
          <div class="keno-history-picks">${picksHtml}</div>
          <div class="keno-history-time">${time}</div>
        </div>
        <div class="keno-history-meta">
          <div>${t.bet_amount} ETB</div>
          <div class="keno-history-payout ${t.is_win ? "positive" : ""}">${status}</div>
        </div>
      `;
      list.appendChild(row);
    });
  } catch (e) {
    list.innerHTML = `<p class="muted small">Couldn't load history.</p>`;
  }
}

// Recent completed rounds come along for free on every /api/keno/state
// poll (see keno_state in main.py) - the Results tab just renders
// whatever's already in state.recentRounds instead of a separate fetch.
function renderResultsTab() {
  const list = document.getElementById("keno-results-list");
  if (!state.recentRounds.length) {
    list.innerHTML = `<p class="muted small">No completed rounds yet.</p>`;
    return;
  }
  list.innerHTML = state.recentRounds.map((r) => `
    <div class="keno-results-row">
      <div class="keno-results-round">Round #${r.round_id}</div>
      <div class="keno-results-balls">${(r.drawn_numbers || []).map((n) => `<span>${n}</span>`).join("")}</div>
    </div>
  `).join("");
}

async function loadStatisticsTab() {
  const grid = document.getElementById("keno-stats-grid");
  grid.innerHTML = `<p class="muted small">Loading…</p>`;
  try {
    const res = await api(`/api/keno/history?player_id=${state.playerId}&limit=100`);
    const tickets = res.tickets;
    const settled = tickets.filter((t) => t.settled);
    const wins = settled.filter((t) => t.is_win);
    const totalWagered = tickets.reduce((s, t) => s + t.bet_amount, 0);
    const totalWon = settled.reduce((s, t) => s + (t.is_win ? t.payout_amount : 0), 0);
    const net = totalWon - totalWagered;
    const winRate = settled.length ? ((wins.length / settled.length) * 100).toFixed(1) : "0.0";
    const biggestWin = wins.length ? Math.max(...wins.map((t) => t.payout_amount)) : 0;
    grid.innerHTML = `
      <div class="keno-stat-card"><span class="keno-stat-label">Tickets Played</span><span class="keno-stat-value">${tickets.length}</span></div>
      <div class="keno-stat-card"><span class="keno-stat-label">Win Rate</span><span class="keno-stat-value">${winRate}%</span></div>
      <div class="keno-stat-card"><span class="keno-stat-label">Total Wagered</span><span class="keno-stat-value">${totalWagered} ETB</span></div>
      <div class="keno-stat-card"><span class="keno-stat-label">Total Won</span><span class="keno-stat-value positive">${totalWon} ETB</span></div>
      <div class="keno-stat-card"><span class="keno-stat-label">Net Result</span><span class="keno-stat-value ${net >= 0 ? "positive" : "negative"}">${net >= 0 ? "+" : ""}${net} ETB</span></div>
      <div class="keno-stat-card"><span class="keno-stat-label">Biggest Win</span><span class="keno-stat-value positive">${biggestWin} ETB</span></div>
    `;
  } catch (e) {
    grid.innerHTML = `<p class="muted small">Couldn't load statistics.</p>`;
  }
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".keno-tab-btn").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tab));
  document.querySelectorAll(".keno-tabpanel").forEach((panel) => panel.classList.toggle("active", panel.id === `keno-tab-${tab}`));
  if (tab === "history") loadHistoryTab();
  else if (tab === "results") renderResultsTab();
  else if (tab === "statistics") loadStatisticsTab();
}

// ---------------------------------------------------------------------
// Polling loop
// ---------------------------------------------------------------------
async function refreshState() {
  let res;
  try {
    res = await api(`/api/keno/state?player_id=${state.playerId}`);
  } catch (e) {
    if (!state.loaded) {
      document.getElementById("keno-gate-message").textContent = e.message || "Couldn't load Keno Master right now.";
      showView("keno-gate-view");
    }
    return;
  }

  if (!res.allowed) {
    document.getElementById("keno-gate-message").textContent = res.reason || "This game isn't available to your account yet.";
    showView("keno-gate-view");
    return;
  }

  const roundChanged = state.roundId !== null && state.roundId !== res.round_id;
  if (roundChanged) {
    // A new round has begun - clear this player's selection and lock,
    // and last round's result banner, so the board starts fresh.
    state.selectedPicks.clear();
    state.ticketLocked = false;
    state.lastCurrentBall = null;
    setResultBanner("", "");
  }

  state.betOptions = res.bet_options;
  if (state.betIndex >= state.betOptions.length) state.betIndex = 0;
  state.maxPicks = res.max_picks;
  state.minPicks = res.min_picks;
  state.totalNumbers = res.total_numbers;
  state.payouts = res.payouts;
  state.roundId = res.round_id;
  state.phase = res.phase;
  state.remainingMs = res.remaining_ms;
  state.betWindowSeconds = res.bet_window_seconds;
  state.drawIntervalSeconds = res.draw_interval_seconds;
  state.resultPauseSeconds = res.result_pause_seconds;
  state.drawCount = res.draw_count;
  state.ballsRevealed = res.balls_revealed;
  state.drawnNumbers = res.drawn_numbers;
  state.myTickets = res.my_tickets;
  state.recentRounds = res.recent_rounds || [];
  state.realBalance = res.real_balance;
  state.wonBalance = res.won_balance;
  state.bonusBalance = res.bonus_balance;

  // If the page was (re)loaded mid-round and the server already knows
  // about a ticket we placed, restore the picks + lock so the board
  // shows them marked instead of coming up blank.
  if (state.myTickets.length && state.selectedPicks.size === 0 && !state.ticketLocked) {
    state.myTickets[0].picks.forEach((n) => state.selectedPicks.add(n));
    state.ticketLocked = true;
  }

  if (!state.loaded) {
    state.loaded = true;
    if (state.betOptions.indexOf(res.default_bet) >= 0) state.betIndex = state.betOptions.indexOf(res.default_bet);
    buildBoard();
    renderPaytableTabs();
    showView("keno-game-view");
  }

  renderBalances();
  renderRoundBar();
  renderPhaseVisibility();
  renderBoard();
  renderDrawnStrip();
  renderCurrentBall();
  renderMyTickets();
  renderControls();
  renderOddsCard();
  maybeAnnounceResult();
  if (state.activeTab === "results") renderResultsTab();
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
function wireEvents() {
  document.getElementById("keno-game-select-btn").addEventListener("click", () => {
    window.location.href = "/app";
  });
  document.getElementById("keno-gate-back-btn")?.addEventListener("click", () => {
    window.location.href = "/app";
  });
  document.getElementById("keno-bet-minus").addEventListener("click", () => adjustBet(-1));
  document.getElementById("keno-bet-plus").addEventListener("click", () => adjustBet(1));
  document.getElementById("keno-play-btn").addEventListener("click", onPlaceTicket);
  document.getElementById("keno-quickpick-btn").addEventListener("click", quickPick);
  document.getElementById("keno-clear-btn").addEventListener("click", clearPicks);
  document.getElementById("keno-paytable-btn").addEventListener("click", () => {
    document.getElementById("keno-paytable-modal").classList.remove("hidden");
  });
  document.querySelectorAll(".keno-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => document.getElementById(btn.dataset.close).classList.add("hidden"));
  });
}

async function main() {
  try {
    initIdentity();
  } catch (e) {
    document.getElementById("keno-gate-message").textContent = e.message;
    showView("keno-gate-view");
    return;
  }

  wireEvents();
  await refreshState();
  setInterval(refreshState, POLL_MS);
}

main();
