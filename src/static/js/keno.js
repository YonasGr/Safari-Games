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
  betWindowSeconds: 60,
  drawIntervalSeconds: 2,
  resultPauseSeconds: 6,
  drawCount: 20,
  ballsRevealed: 0,
  drawnNumbers: [],
  myTickets: [],
  recentRounds: [],
  activeTab: "game",
  selectedPicks: new Set(),
  placing: false,
  loaded: false,
  lastResultRoundShown: null,
  lastCurrentBall: null,
  otherPlayersPicks: [],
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
  el.className = `keno-toast ${type === "error" ? "error" : type === "success" ? "success" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
}

// Short synthesized hit cue. Web Audio keeps the game lightweight and
// avoids shipping or licensing another media asset. The context is armed
// by the player's first tap to comply with mobile autoplay restrictions.
let kenoAudioContext = null;
function armKenoAudio() {
  const AudioContext = window.AudioContext || window.webkitAudioContext;
  if (!AudioContext) return;
  if (!kenoAudioContext) kenoAudioContext = new AudioContext();
  if (kenoAudioContext.state === "suspended") kenoAudioContext.resume().catch(() => {});
}

function playConfirmedHitSound() {
  if (!kenoAudioContext || kenoAudioContext.state !== "running") return;
  const now = kenoAudioContext.currentTime;
  const oscillator = kenoAudioContext.createOscillator();
  const gain = kenoAudioContext.createGain();
  oscillator.type = "sine";
  oscillator.frequency.setValueAtTime(960, now);
  oscillator.frequency.exponentialRampToValueAtTime(360, now + 0.18);
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.exponentialRampToValueAtTime(0.14, now + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.2);
  oscillator.connect(gain);
  gain.connect(kenoAudioContext.destination);
  oscillator.start(now);
  oscillator.stop(now + 0.21);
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
  if (state.phase !== "betting") return;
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
  if (state.phase !== "betting") return;
  state.selectedPicks.clear();
  renderBoard();
  renderControls();
  renderOddsCard();
}

function renderBoard() {
  const drawnSoFar = new Set(state.drawnNumbers.slice(0, state.ballsRevealed));
  const locked = state.phase !== "betting";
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
  document.getElementById("keno-draw-card").classList.toggle("hidden", !roundInPlay);
  document.getElementById("keno-board").classList.toggle("hidden", roundInPlay);
  document.querySelector(".keno-picks-row").classList.toggle("hidden", roundInPlay);
  document.querySelector(".keno-bet-row").classList.toggle("hidden", roundInPlay);
  // Other players panel: only visible during betting
  document.getElementById("keno-other-players").classList.toggle("hidden", roundInPlay);
}

function renderDrawnStrip() {
  const strip = document.getElementById("keno-drawn-strip");
  const revealed = state.drawnNumbers.slice(0, state.ballsRevealed);
  const confirmedPicks = confirmedTicketPicks();
  if (!revealed.length) {
    strip.innerHTML = `<span class="muted small">Draw appears here once betting closes…</span>`;
    return;
  }
  strip.innerHTML = "";
  revealed.forEach((n) => {
    const ball = document.createElement("span");
    ball.className = `keno-drawn-ball ${confirmedPicks.has(n) ? "hit" : ""}`;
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
  const seconds = Math.max(0, Math.ceil(state.remainingMs / 1000));
  const timer = document.getElementById("keno-round-timer");
  const bettingOpen = state.phase === "betting";
  timer.classList.toggle("hidden", !bettingOpen);
  if (bettingOpen) {
    timer.textContent = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    timer.setAttribute("aria-label", `${seconds} seconds remaining to place a bet`);
  } else {
    timer.removeAttribute("aria-label");
  }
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
  const drawnSoFar = new Set(state.drawnNumbers.slice(0, state.ballsRevealed));
  state.myTickets.forEach((t) => {
    const showResult = t.settled && revealComplete;
    const row = document.createElement("div");
    row.className = `keno-ticket-row ${showResult && t.is_win ? "win" : ""}`;
    const picksHtml = t.picks
      .map((n) => `<span class="${drawnSoFar.has(n) ? "hit" : ""}">${n}</span>`)
      .join("");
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

let kenoCashoutBannerTimer = null;
function showKenoCashoutBanner(mult, payout) {
  const banner = document.getElementById("keno-cashout-banner");
  const multEl = document.getElementById("keno-cashout-banner-mult");
  const payoutEl = document.getElementById("keno-cashout-banner-payout");
  if (!banner || !multEl || !payoutEl) return;

  if (kenoCashoutBannerTimer) clearTimeout(kenoCashoutBannerTimer);

  multEl.textContent = `${Number(mult).toFixed(2)}x`;
  payoutEl.textContent = `${Number(payout).toFixed(2)} ETB`;

  banner.classList.remove("hidden");

  kenoCashoutBannerTimer = setTimeout(() => {
    banner.classList.add("hidden");
  }, 3000);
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

  const winningTickets = settled.filter((t) => t.is_win && t.payout_amount > 0);
  const totalPayout = winningTickets.reduce((sum, t) => sum + t.payout_amount, 0);
  const totalStake = winningTickets.reduce((sum, t) => sum + t.bet_amount, 0);

  if (totalPayout > 0) {
    const effectiveMult = totalStake > 0 ? (totalPayout / totalStake) : 1.0;
    showKenoCashoutBanner(effectiveMult, totalPayout);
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
  const canAfford = state.realBalance >= betAmount();
  const hasPicks = state.selectedPicks.size >= state.minPicks;

  const playBtn = document.getElementById("keno-play-btn");
  playBtn.disabled = state.placing || !bettingOpen || !canAfford || !hasPicks;
  const label = playBtn.querySelector(".keno-play-btn-label");
  if (!bettingOpen) label.textContent = "BETTING CLOSED";
  else if (!hasPicks) label.textContent = "BET";
  else if (!canAfford) label.textContent = "NOT ENOUGH BALANCE";
  else label.textContent = "BET";

  document.getElementById("keno-bet-minus").disabled = state.placing || state.betIndex <= 0;
  document.getElementById("keno-bet-plus").disabled = state.placing || state.betIndex >= state.betOptions.length - 1;
  document.getElementById("keno-quickpick-btn").disabled = !bettingOpen || state.placing;
  document.getElementById("keno-clear-btn").disabled = !bettingOpen || state.placing;
}

async function onPlaceTicket() {
  if (state.placing) return;
  if (state.phase !== "betting") {
    toast("Betting is closed for this round.", "error");
    return;
  }
  if (state.realBalance < betAmount()) {
    toast("Not enough real balance for that bet.", "error");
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
    toast("Ticket placed ✓", "success");
    tg?.HapticFeedback?.impactOccurred?.("light");
    // This selection is now an independent ticket. Clear the draft so the
    // player can immediately build another ticket before betting closes.
    state.selectedPicks.clear();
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
// Concise reserved-number tracker. During the draw, only the player's
// called picks change state; payout details remain in the paytable.
// ---------------------------------------------------------------------
function confirmedTicketPicks() {
  return new Set(state.myTickets.flatMap((ticket) => ticket.picks || []));
}

function renderOddsCard() {
  const card = document.getElementById("keno-odds-card");
  const bettingOpen = state.phase === "betting";
  // The odds/selecting card is ONLY shown during the betting phase as a
  // draft-pick preview. Once betting closes the board hides and this card
  // hides too — the per-ticket rows (keno-my-tickets) are the sole
  // reference during drawing and result phases.
  if (!bettingOpen || !state.selectedPicks.size) {
    card.classList.add("hidden");
    document.getElementById("keno-odds-picks").replaceChildren();
    return;
  }
  card.classList.remove("hidden");
  card.classList.remove("focus-mode");
  document.querySelector(".keno-odds-reserving-label").textContent = "Selecting:";

  const picksSorted = Array.from(state.selectedPicks).sort((a, b) => a - b);
  document.getElementById("keno-odds-picks").innerHTML = picksSorted
    .map((n) => `<span>${n}</span>`)
    .join("");
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[m]));
}

// ---------------------------------------------------------------------
// Other players' picks panel (betting phase only)
// ---------------------------------------------------------------------
const KENO_FIRST_NAMES = [
  "Abebe", "Tigist", "Dawit", "Bethlehem", "Solomon", "Helen", "Kassahun", "Yonas",
  "Saba", "Fikru", "Genet", "Ermias", "Mulugeta", "Tsion", "Henok", "Liya", "Natan",
  "Rahel", "Biniyam", "Selam", "Tadesse", "Meskerem", "Tewodros", "Hana", "Kidist",
  "Berhanu", "Fitsum", "Almaz", "Yared", "Hiwot", "Amanuel", "Eden", "Kaleb", "Marta",
  "Tariku", "Winta", "Samuel", "Ruth", "Girma", "Beti", "Eyob", "Zenebe", "Yohannes"
];

const KENO_LAST_INITIALS = ["A.", "B.", "D.", "E.", "F.", "G.", "H.", "K.", "L.", "M.", "N.", "P.", "R.", "S.", "T.", "W.", "Y.", "Z."];

function getKenoRandomPlayerName() {
  const f = KENO_FIRST_NAMES[Math.floor(Math.random() * KENO_FIRST_NAMES.length)];
  const l = KENO_LAST_INITIALS[Math.floor(Math.random() * KENO_LAST_INITIALS.length)];
  return `${f} ${l}`;
}

let kenoDummyPlayers = [];
let kenoDummyHeadcount = Math.floor(Math.random() * 1980) + 20;
let kenoLastDummyRoundId = null;

function generateKenoDummyPlayers() {
  kenoDummyHeadcount = Math.floor(Math.random() * 1980) + 20; // Ranging between 2000 and 20!
  kenoDummyPlayers = [];
  const count = Math.floor(Math.random() * 15) + 18;
  const usedNames = new Set();

  for (let i = 0; i < count; i++) {
    let name = getKenoRandomPlayerName();
    while (usedNames.has(name) && usedNames.size < KENO_FIRST_NAMES.length * KENO_LAST_INITIALS.length) {
      name = getKenoRandomPlayerName();
    }
    usedNames.add(name);

    const picksCount = Math.floor(Math.random() * 7) + 2; // 2 to 8 picks
    const pool = Array.from({ length: 80 }, (_, k) => k + 1);
    const picks = [];
    for (let p = 0; p < picksCount; p++) {
      const idx = Math.floor(Math.random() * pool.length);
      picks.push(pool.splice(idx, 1)[0]);
    }
    kenoDummyPlayers.push({
      pid: name,
      picks: picks,
    });
  }
}

function renderOtherPlayers() {
  const container = document.getElementById("keno-other-players");
  const list = document.getElementById("keno-other-players-list");
  const countEl = document.getElementById("keno-other-players-count");

  if (state.phase !== "betting") {
    container.classList.add("hidden");
    list.innerHTML = "";
    return;
  }

  if (!kenoDummyPlayers.length || kenoLastDummyRoundId !== state.roundId) {
    kenoLastDummyRoundId = state.roundId;
    generateKenoDummyPlayers();
  }

  const entries = state.otherPlayersPicks.length > 0 ? state.otherPlayersPicks : kenoDummyPlayers;
  const count = state.otherPlayersPicks.length > 0 ? state.otherPlayersPicks.length : kenoDummyHeadcount;

  container.classList.remove("hidden");
  countEl.textContent = count.toLocaleString();

  const drawnSoFar = new Set(state.drawnNumbers.slice(0, state.ballsRevealed));

  list.innerHTML = entries.map((entry) => {
    const picksHtml = entry.picks
      .slice()
      .sort((a, b) => a - b)
      .map((n) => `<span class="keno-oplayer-pick ${drawnSoFar.has(n) ? "hit" : ""}">${n}</span>`)
      .join("");
    return `
      <div class="keno-oplayer-row">
        <span class="keno-oplayer-id">${escapeHtml(entry.pid || entry.name || "Player")}</span>
        <div class="keno-oplayer-picks">${picksHtml}</div>
      </div>`;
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
    const res = await api(`/api/keno/history?player_id=${state.playerId}&limit=100`);
    state.historyTickets = res.tickets;
    if (!res.tickets.length) {
      list.innerHTML = `<p class="muted small">No tickets yet - good luck!</p>`;
      return;
    }
    list.innerHTML = "";
    const rounds = new Map();
    res.tickets.forEach((ticket) => {
      if (!rounds.has(ticket.round_id)) rounds.set(ticket.round_id, []);
      rounds.get(ticket.round_id).push(ticket);
    });

    rounds.forEach((tickets, roundId) => {
      const card = document.createElement("section");
      card.className = `keno-history-row ${tickets.some((ticket) => ticket.is_win) ? "win" : ""}`;
      const time = new Date(tickets[0].created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      const ticketRows = tickets.map((ticket, index) => {
        const picksHtml = ticket.picks.map((n) => `<span>${n}</span>`).join("");
        const status = ticket.settled ? (ticket.is_win ? `Won +${ticket.payout_amount} ETB` : "No win") : "Pending";
        return `
          <div class="keno-history-ticket">
            <div class="keno-history-ticket-label">Ticket ${index + 1}</div>
            <div class="keno-history-picks">${picksHtml}</div>
            <div class="keno-history-meta">
              <span>${ticket.bet_amount} ETB bet</span>
              <span class="keno-history-payout ${ticket.is_win ? "positive" : ""}">${status}</span>
            </div>
          </div>`;
      }).join("");
      card.innerHTML = `
        <div class="keno-history-round-header">
          <strong>Round #${roundId}</strong>
          <span class="keno-history-time">${time}</span>
        </div>
        <div class="keno-history-tickets">${ticketRows}</div>`;
      list.appendChild(card);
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

  const wasLoaded = state.loaded;
  const previousRoundId = state.roundId;
  const previousBallsRevealed = state.ballsRevealed;
  const roundChanged = previousRoundId !== null && previousRoundId !== res.round_id;
  if (roundChanged) {
    // A new round has begun - clear this player's draft selection,
    // and last round's result banner, so the board starts fresh.
    state.selectedPicks.clear();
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
  state.otherPlayersPicks = res.other_players_picks || [];
  state.recentRounds = res.recent_rounds || [];
  state.realBalance = res.real_balance;
  state.wonBalance = res.won_balance;
  state.bonusBalance = res.bonus_balance;

  // Notify only for calls that arrived since the previous poll. Existing
  // hits are rendered silently on reload, and draft picks can never sound
  // because the match set comes solely from server-confirmed tickets.
  if (wasLoaded && previousRoundId === res.round_id && res.balls_revealed > previousBallsRevealed) {
    const ticketPicks = new Set(res.my_tickets.flatMap((ticket) => ticket.picks || []));
    const newCalls = res.drawn_numbers.slice(previousBallsRevealed, res.balls_revealed);
    const newHits = newCalls.filter((number) => ticketPicks.has(number));
    newHits.forEach((_, index) => setTimeout(playConfirmedHitSound, index * 140));
  }

  // A local selection is only a draft. If betting closes before it is
  // submitted, discard it so it can never look like a confirmed ticket.
  if (state.phase !== "betting" && state.selectedPicks.size) {
    state.selectedPicks.clear();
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
  renderOtherPlayers();
  maybeAnnounceResult();
  if (state.activeTab === "results") renderResultsTab();
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
function wireEvents() {
  document.addEventListener("pointerdown", armKenoAudio, { once: true });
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
