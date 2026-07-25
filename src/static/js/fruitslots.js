// Fruit Slots - Mini App frontend
//
// Single-screen game, much simpler than app.js's lobby/room lifecycle:
// load state once (bet limits, paytable, balances, whether this account
// is allowed to play at all), then every spin is one atomic request/
// response - by the time /api/slots/spin returns, the stake is already
// debited and any payout already credited server-side, so the reel
// animation below is purely cosmetic playback of an already-decided
// result, never a source of truth itself.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const API = "";
const SYMBOL_EMOJI = {
  cherry: "🍒", lemon: "🍋", orange: "🍊", watermelon: "🍉", bell: "🔔", star: "⭐", seven: "7️⃣",
};
const SYMBOL_LABEL = {
  cherry: "Cherry", lemon: "Lemon", orange: "Orange", watermelon: "Watermelon", bell: "Bell", star: "Star", seven: "Seven",
};
// Row-major cell indices for each of the 5 paylines - must match
// SLOT_PAYLINES in src/models/schemas.py exactly.
const PAYLINES = {
  top: [0, 1, 2],
  middle: [3, 4, 5],
  bottom: [6, 7, 8],
  diagonal_tl_br: [0, 4, 8],
  diagonal_tr_bl: [2, 4, 6],
};
// [x1,y1,x2,y2] endpoints matching the SVG lines in fruitslots.html's
// #slots-payline-svg viewBox (0 0 300 300, 3x3 with 14px machine padding
// already excluded via the SVG's own inset).
const PAYLINE_SVG_COORDS = {
  top: [15, 50, 285, 50],
  middle: [15, 150, 285, 150],
  bottom: [15, 250, 285, 250],
  diagonal_tl_br: [15, 50, 285, 250],
  diagonal_tr_bl: [285, 50, 15, 250],
};

const state = {
  playerId: null,
  telegramId: null,
  betAmount: 10,
  minBet: 5,
  maxBet: 200,
  betStep: 5,
  payouts: {},
  realBalance: 0,
  wonBalance: 0,
  bonusBalance: 0,
  spinning: false,
};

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
  document.querySelectorAll(".slots-view").forEach((el) => el.classList.remove("active"));
  document.getElementById(id).classList.add("active");
}

let toastTimer = null;
function toast(message, type = "info") {
  const el = document.getElementById("slots-toast");
  el.textContent = message;
  el.className = `slots-toast ${type === "error" ? "error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
}

// ---------------------------------------------------------------------
// Balances / bet controls
// ---------------------------------------------------------------------
function renderBalances() {
  document.getElementById("slots-balance-real").textContent = state.realBalance;
  const bonusPill = document.getElementById("slots-balance-bonus-pill");
  document.getElementById("slots-balance-bonus").textContent = state.bonusBalance;
  bonusPill.classList.toggle("hidden", state.bonusBalance <= 0);
}

function totalAvailable() {
  return state.realBalance + state.bonusBalance;
}

function clampBet(amount) {
  return Math.max(state.minBet, Math.min(state.maxBet, amount));
}

function renderBetControls() {
  document.getElementById("slots-bet-amount").textContent = state.betAmount;
  const spinBtn = document.getElementById("slots-spin-btn");
  const canAfford = totalAvailable() >= state.betAmount;
  spinBtn.disabled = state.spinning || !canAfford;
  document.getElementById("slots-bet-minus").disabled = state.spinning || state.betAmount <= state.minBet;
  document.getElementById("slots-bet-plus").disabled = state.spinning || state.betAmount >= state.maxBet;
  if (!canAfford && !state.spinning) {
    spinBtn.querySelector(".slots-spin-btn-label").textContent = "NOT ENOUGH BALANCE";
  } else {
    spinBtn.querySelector(".slots-spin-btn-label").textContent = "SPIN";
  }
}

function adjustBet(delta) {
  state.betAmount = clampBet(state.betAmount + delta);
  renderBetControls();
}

function setMaxBet() {
  state.betAmount = clampBet(Math.min(totalAvailable(), state.maxBet));
  renderBetControls();
}

// ---------------------------------------------------------------------
// Reel grid rendering + spin animation
// ---------------------------------------------------------------------
function buildReelGrid() {
  const grid = document.getElementById("slots-reel-grid");
  grid.innerHTML = "";
  for (let i = 0; i < 9; i++) {
    const cell = document.createElement("div");
    cell.className = "slots-reel-cell";
    cell.dataset.index = String(i);
    const span = document.createElement("span");
    span.className = "slots-symbol";
    span.textContent = "🍒";
    cell.appendChild(span);
    grid.appendChild(cell);
  }
}

function setResultBanner(text, type) {
  const banner = document.getElementById("slots-result-banner");
  banner.textContent = text;
  banner.className = `slots-result-banner ${type || ""}`;
  banner.classList.toggle("hidden", !text);
}

function clearWinHighlights() {
  document.querySelectorAll(".slots-reel-cell.win-cell").forEach((el) => el.classList.remove("win-cell"));
  document.querySelectorAll("#slots-payline-svg line.active").forEach((el) => el.classList.remove("active"));
  document.getElementById("slots-machine").classList.remove("win");
}

function highlightWinLines(winLines) {
  const machine = document.getElementById("slots-machine");
  const svg = document.getElementById("slots-payline-svg");
  svg.innerHTML = "";
  if (!winLines.length) return;
  machine.classList.add("win");
  const cells = document.querySelectorAll(".slots-reel-cell");
  winLines.forEach((wl) => {
    (PAYLINES[wl.line] || []).forEach((idx) => cells[idx]?.classList.add("win-cell"));
    const coords = PAYLINE_SVG_COORDS[wl.line];
    if (!coords) return;
    const [x1, y1, x2, y2] = coords;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("x1", x1); line.setAttribute("y1", y1);
    line.setAttribute("x2", x2); line.setAttribute("y2", y2);
    line.classList.add("active");
    svg.appendChild(line);
  });
}

/** Cosmetic-only animation: cycles random symbols in each cell for a
 * staggered duration per column, then locks in the ALREADY-KNOWN final
 * grid from the server response. Nothing here influences the outcome. */
function animateSpin(finalGrid) {
  return new Promise((resolve) => {
    const cells = Array.from(document.querySelectorAll(".slots-reel-cell"));
    const symbols = Object.keys(SYMBOL_EMOJI);
    cells.forEach((cell) => cell.classList.add("spinning"));

    const spinIntervals = cells.map((cell) => setInterval(() => {
      const span = cell.querySelector(".slots-symbol");
      span.textContent = SYMBOL_EMOJI[symbols[Math.floor(Math.random() * symbols.length)]];
    }, 60));

    // Columns stop left-to-right; within a column, top-to-bottom - a
    // classic slot machine "cascade" stop rather than all 9 cells
    // freezing at once.
    const columnOf = (i) => i % 3;
    const stopDelays = cells.map((_, i) => 550 + columnOf(i) * 260 + Math.floor(i / 3) * 60);
    let remaining = cells.length;
    cells.forEach((cell, i) => {
      setTimeout(() => {
        clearInterval(spinIntervals[i]);
        cell.classList.remove("spinning");
        cell.querySelector(".slots-symbol").textContent = SYMBOL_EMOJI[finalGrid[i]] || "❔";
        remaining -= 1;
        if (remaining === 0) resolve();
      }, stopDelays[i]);
    });
  });
}

// ---------------------------------------------------------------------
// Spin action
// ---------------------------------------------------------------------
async function onSpin() {
  if (state.spinning) return;
  if (totalAvailable() < state.betAmount) {
    toast("Not enough balance for that bet.", "error");
    return;
  }
  state.spinning = true;
  clearWinHighlights();
  setResultBanner("", "");
  document.getElementById("slots-spin-btn").classList.add("spinning");
  renderBetControls();

  let result;
  try {
    // Fire the network request immediately; animateSpin() is called once
    // the real, already-resolved grid comes back, so tapping SPIN starts
    // the reel-cycling visual and the request in the same instant, and
    // the cells simply keep cycling until the response (and the final
    // grid it carries) arrives.
    result = await api("/api/slots/spin", {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, bet_amount: state.betAmount }),
    });
    await animateSpin(result.grid);
  } catch (e) {
    document.querySelectorAll(".slots-reel-cell").forEach((c) => c.classList.remove("spinning"));
    toast(e.message || "Spin failed. Please try again.", "error");
    state.spinning = false;
    document.getElementById("slots-spin-btn").classList.remove("spinning");
    renderBetControls();
    return;
  }

  state.realBalance = result.real_balance;
  state.wonBalance = result.won_balance;
  state.bonusBalance = result.bonus_balance;
  renderBalances();

  if (result.is_win) {
    highlightWinLines(result.win_lines);
    setResultBanner(`🎉 You won ${result.payout_amount} ETB!`, "win");
    tg?.HapticFeedback?.notificationOccurred?.("success");
  } else {
    setResultBanner("No win this time - spin again!", "lose");
    tg?.HapticFeedback?.notificationOccurred?.("warning");
  }

  state.spinning = false;
  document.getElementById("slots-spin-btn").classList.remove("spinning");
  renderBetControls();
}

// ---------------------------------------------------------------------
// Paytable + history modals
// ---------------------------------------------------------------------
function renderPaytable() {
  const list = document.getElementById("slots-paytable-list");
  list.innerHTML = "";
  const order = ["seven", "star", "bell", "watermelon", "orange", "lemon", "cherry"];
  order.forEach((sym) => {
    const mult = state.payouts[sym];
    if (mult === undefined) return;
    const row = document.createElement("div");
    row.className = "slots-paytable-row";
    row.innerHTML = `
      <span class="slots-paytable-symbol">${SYMBOL_EMOJI[sym]}${SYMBOL_EMOJI[sym]}${SYMBOL_EMOJI[sym]}</span>
      <span class="muted small">${SYMBOL_LABEL[sym]}</span>
      <span class="slots-paytable-multiplier">${mult}×</span>
    `;
    list.appendChild(row);
  });
}

async function openHistoryModal() {
  document.getElementById("slots-history-modal").classList.remove("hidden");
  const list = document.getElementById("slots-history-list");
  list.innerHTML = `<p class="muted small">Loading…</p>`;
  try {
    const res = await api(`/api/slots/history?player_id=${state.playerId}&limit=20`);
    if (!res.spins.length) {
      list.innerHTML = `<p class="muted small">No spins yet - good luck!</p>`;
      return;
    }
    list.innerHTML = "";
    res.spins.forEach((s) => {
      const row = document.createElement("div");
      row.className = `slots-history-row ${s.is_win ? "win" : ""}`;
      const gridEmoji = s.grid.map((sym) => SYMBOL_EMOJI[sym] || "❔").join("");
      const time = new Date(s.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      row.innerHTML = `
        <div>
          <div class="slots-history-grid-mini">${gridEmoji}</div>
          <div class="slots-history-time">${time}</div>
        </div>
        <div class="slots-history-meta">
          <div>Bet ${s.bet_amount} ETB</div>
          <div class="slots-history-payout ${s.is_win ? "positive" : ""}">${s.is_win ? `+${s.payout_amount}` : "—"}</div>
        </div>
      `;
      list.appendChild(row);
    });
  } catch (e) {
    list.innerHTML = `<p class="muted small">Couldn't load history.</p>`;
  }
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
function wireEvents() {
  document.getElementById("slots-bet-minus").addEventListener("click", () => adjustBet(-state.betStep));
  document.getElementById("slots-bet-plus").addEventListener("click", () => adjustBet(state.betStep));
  document.getElementById("slots-bet-max").addEventListener("click", setMaxBet);
  document.getElementById("slots-spin-btn").addEventListener("click", onSpin);
  document.getElementById("slots-paytable-btn").addEventListener("click", () => {
    document.getElementById("slots-paytable-modal").classList.remove("hidden");
  });
  document.getElementById("slots-history-btn").addEventListener("click", openHistoryModal);
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => document.getElementById(btn.dataset.close).classList.add("hidden"));
  });
}

async function main() {
  try {
    initIdentity();
  } catch (e) {
    document.getElementById("slots-gate-message").textContent = e.message;
    showView("slots-gate-view");
    return;
  }

  wireEvents();
  buildReelGrid();

  let res;
  try {
    res = await api(`/api/slots/state?player_id=${state.playerId}`);
  } catch (e) {
    document.getElementById("slots-gate-message").textContent = e.message || "Couldn't load Fruit Slots right now.";
    showView("slots-gate-view");
    return;
  }

  if (!res.allowed) {
    document.getElementById("slots-gate-message").textContent = res.reason || "This game isn't available to your account yet.";
    showView("slots-gate-view");
    return;
  }

  state.minBet = res.min_bet;
  state.maxBet = res.max_bet;
  state.betStep = res.bet_step;
  state.betAmount = clampBet(res.default_bet);
  state.payouts = res.payouts;
  state.realBalance = res.real_balance;
  state.wonBalance = res.won_balance;
  state.bonusBalance = res.bonus_balance;

  document.getElementById("slots-beta-badge").classList.toggle("hidden", !res.admin_only_mode);
  renderBalances();
  renderBetControls();
  renderPaytable();
  showView("slots-game-view");
}

main();
