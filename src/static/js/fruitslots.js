// Fruit Reels - Mini App frontend
//
// Single-screen game, much simpler than app.js's lobby/room lifecycle:
// load state once (coin bet options, paytable, balances, whether this
// account is allowed to play at all), then every spin is one atomic
// request/response - by the time /api/slots/spin returns, the stake is
// already debited and any payout already credited server-side, so the
// reel animation below is purely cosmetic playback of an already-decided
// result, never a source of truth itself.
//
// Ruleset/assets ported from slot-game/ (see that folder's readme.md):
// 8 symbols named after the actual pixel-art assets (nautical/treasure
// theme), "wheel" is the wild, "shell" pays on a partial 1-or-2 match,
// betting is coin_bet x active_lines. Matching logic lives entirely on
// the server (SlotsService) - this file never decides an outcome, only
// displays one.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

// A silent JS exception anywhere in this file is indistinguishable from
// "the button does nothing" to a player - there's no console open on a
// phone. Surface it as a visible toast instead, so a real bug is at
// least reported rather than invisible. toast() is defined further down;
// referencing it here is safe since these are event listeners that only
// fire after the whole script (including toast's declaration) has run.
window.addEventListener("error", (e) => {
  console.error("Fruit Reels error:", e.error || e.message);
  try { toast(`Error: ${e.message || "something went wrong"}`, "error"); } catch (_) { /* toast itself unavailable */ }
});
window.addEventListener("unhandledrejection", (e) => {
  console.error("Fruit Reels unhandled rejection:", e.reason);
  try { toast(`Error: ${e.reason?.message || "something went wrong"}`, "error"); } catch (_) { /* toast itself unavailable */ }
});

const API = "";
const SYMBOL_LABEL = {
  rope: "ገመድ", seastar: "የባህር ኮከብ", lifebuoy: "የህይወት ቀለበት", wheel: "መሪ (WILD)",
  binocular: "ቢኖክዮላር", chest: "የሀብት ሳጥን", anchor: "መልህቅ", shell: "ዛጎል",
};
const WILD_SYMBOL = "wheel";
const PARTIAL_MATCH_SYMBOLS = ["shell"];
function symbolImg(sym) { return `/static/img/slots/${sym === "wheel" ? "steeringwheel" : sym}.png`; }

// Row-major cell indices for each of the 5 paylines, IN COLUMN ORDER
// (col0, col1, col2) - must match SLOT_PAYLINES in src/models/schemas.py
// exactly, since matching is left-to-right by column.
const PAYLINES = {
  top: [0, 1, 2],
  middle: [3, 4, 5],
  bottom: [6, 7, 8],
  down_diagonal: [0, 4, 8],
  up_diagonal: [6, 4, 2],
};
// [x1,y1,x2,y2] endpoints matching the SVG lines in fruitslots.html's
// #slots-payline-svg viewBox (0 0 300 300, reels area only).
const PAYLINE_SVG_COORDS = {
  top: [15, 50, 285, 50],
  middle: [15, 150, 285, 150],
  bottom: [15, 250, 285, 250],
  down_diagonal: [15, 50, 285, 250],
  up_diagonal: [285, 50, 15, 250],
};
// Order paylines activate in, 1..5 - must match SLOT_PAYLINES order too.
const PAYLINE_ORDER = ["top", "middle", "bottom", "down_diagonal", "up_diagonal"];

// Sound effects. Durations below are the REAL measured lengths of each
// clip (via ffprobe) - the reel animation's column-stop timing (see
// animateSpin) is deliberately paced around per-column-stop's length so
// consecutive "thunks" don't pile up into noise, and win-line reveals are
// paced around per-line-win's length for the same reason. If any of
// these audio files are ever swapped out, these numbers should be
// re-measured and updated, or the pacing will drift out of sync with the
// new clips.
const SFX = {
  spin: "/static/audio/slots/spin.mp3",
  columnStop: "/static/audio/slots/per-column-stop.mp3",
  lineWin: "/static/audio/slots/per-line-win.mp3",
  jackpot: "/static/audio/slots/jackpot.mp3",
  noWin: "/static/audio/slots/no-win.mp3",
};
const SFX_DURATION_MS = {
  spin: 3683,
  columnStop: 1097,
  lineWin: 1097,
  jackpot: 2112,
  noWin: 1752,
};

const state = {
  playerId: null,
  telegramId: null,
  coinBetOptions: [5, 10, 20, 50, 100],
  coinBetIndex: 1,
  activeLines: 3,
  maxActiveLines: 5,
  payouts: {},
  realBalance: 0,
  wonBalance: 0,
  bonusBalance: 0,
  spinning: false,
  soundEnabled: localStorage.getItem("fruitreels_sound") !== "off",
};

function coinBet() { return state.coinBetOptions[state.coinBetIndex]; }
function totalBet() { return coinBet() * state.activeLines; }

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
// Sound
// ---------------------------------------------------------------------
function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

// A fresh Audio() per call (rather than one reused instance) so sounds
// that can legitimately overlap - e.g. two per-line-win hits fired close
// together for a multi-line win - actually layer instead of one call
// cutting the previous one off.
function playSound(key) {
  if (!state.soundEnabled) return;
  try {
    const audio = new Audio(SFX[key]);
    audio.play().catch(() => { /* browser blocked autoplay before any gesture - harmless, just no sound this once */ });
  } catch (_) { /* Audio unavailable in this environment - never let sound break gameplay */ }
}

// spin.mp3 is the one sound that needs to be stoppable mid-playback (cut
// short the instant the last column lands, so it never lingers into the
// win/no-win moment) - kept as a single tracked instance for that reason,
// unlike the fire-and-forget sounds above.
let currentSpinAudio = null;
function playSpinSound() {
  currentSpinAudio = null;
  if (!state.soundEnabled) return;
  try {
    currentSpinAudio = new Audio(SFX.spin);
    currentSpinAudio.play().catch(() => {});
  } catch (_) { /* ignore */ }
}
function stopSpinSound() {
  if (currentSpinAudio) {
    try { currentSpinAudio.pause(); } catch (_) { /* ignore */ }
    currentSpinAudio = null;
  }
}

function toggleSound() {
  state.soundEnabled = !state.soundEnabled;
  localStorage.setItem("fruitreels_sound", state.soundEnabled ? "on" : "off");
  const btn = document.getElementById("slots-sound-btn");
  if (btn) btn.textContent = state.soundEnabled ? "🔊" : "🔇";
  if (!state.soundEnabled) stopSpinSound();
}

// ---------------------------------------------------------------------
// Balances / bet controls
// ---------------------------------------------------------------------
function renderBalances() {
  document.getElementById("slots-balance-real").textContent = state.realBalance;
  // Bonus balance is still tracked (see totalAvailable/spending logic
  // below) and still spendable in-game - it's just no longer shown as
  // its own pill here, per the "other games show real balance only"
  // header convention. It's still visible on the main hub (/app).
}

function totalAvailable() {
  return state.realBalance + state.bonusBalance;
}

function renderBetControls() {
  document.getElementById("slots-coin-amount").textContent = coinBet();
  document.getElementById("slots-lines-amount").textContent = state.activeLines;
  document.getElementById("slots-total-bet").textContent = totalBet();
  document.getElementById("slots-lines-badge").textContent = `${state.activeLines} LINE${state.activeLines > 1 ? "S" : ""}`;

  const spinBtn = document.getElementById("slots-spin-btn");
  const canAfford = totalAvailable() >= totalBet();
  spinBtn.disabled = state.spinning || !canAfford;
  document.getElementById("slots-coin-minus").disabled = state.spinning || state.coinBetIndex <= 0;
  document.getElementById("slots-coin-plus").disabled = state.spinning || state.coinBetIndex >= state.coinBetOptions.length - 1;
  document.getElementById("slots-lines-minus").disabled = state.spinning || state.activeLines <= 1;
  document.getElementById("slots-lines-plus").disabled = state.spinning || state.activeLines >= state.maxActiveLines;
  spinBtn.querySelector(".slots-spin-btn-label").textContent =
    !canAfford && !state.spinning ? "NOT ENOUGH BALANCE" : "SPIN";
}

function adjustCoinBet(direction) {
  state.coinBetIndex = Math.max(0, Math.min(state.coinBetOptions.length - 1, state.coinBetIndex + direction));
  renderBetControls();
}

function adjustLines(direction) {
  state.activeLines = Math.max(1, Math.min(state.maxActiveLines, state.activeLines + direction));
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
    const img = document.createElement("img");
    img.src = symbolImg("rope");
    img.alt = "";
    cell.appendChild(img);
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

/** Reveals winning lines one at a time (not all at once) so multiple
 * wins on one spin feel like an escalating "cha-ching, cha-ching" rather
 * than a wall of noise - each line gets its own sound before the next one
 * appears. The jackpot line (three wilds) is deliberately saved for last
 * and given extra room, since jackpot.mp3 is the longest/most special
 * sound and deserves to be the actual climax, not just another line. */
async function revealWinLines(winLines) {
  const machine = document.getElementById("slots-machine");
  const svg = document.getElementById("slots-payline-svg");
  svg.innerHTML = "";
  if (!winLines.length) return;
  machine.classList.add("win");
  const cells = document.querySelectorAll(".slots-reel-cell");

  const ordered = [...winLines].sort((a, b) => {
    const aJackpot = a.symbol === WILD_SYMBOL ? 1 : 0;
    const bJackpot = b.symbol === WILD_SYMBOL ? 1 : 0;
    return aJackpot - bJackpot; // non-jackpot lines first, jackpot last
  });

  for (const wl of ordered) {
    const isJackpot = wl.symbol === WILD_SYMBOL;
    (PAYLINES[wl.line] || []).forEach((idx) => cells[idx]?.classList.add("win-cell"));
    const coords = PAYLINE_SVG_COORDS[wl.line];
    if (coords) {
      const [x1, y1, x2, y2] = coords;
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("x1", x1); line.setAttribute("y1", y1);
      line.setAttribute("x2", x2); line.setAttribute("y2", y2);
      line.classList.add("active");
      svg.appendChild(line);
    }
    playSound(isJackpot ? "jackpot" : "lineWin");
    tg?.HapticFeedback?.notificationOccurred?.("success");
    // Regular wins stagger at a snappy-but-clear pace; the jackpot gets
    // its full sound length as breathing room since it's the finale.
    await sleep(isJackpot ? SFX_DURATION_MS.jackpot : 520);
  }
}

/** Cosmetic-only animation: cycles random symbols in each cell, one
 * column landing at a time with real suspense between them, then locks
 * in the ALREADY-KNOWN final grid from the server response. Nothing here
 * influences the outcome - by the time this runs, /api/slots/spin has
 * already resolved the real result server-side. */
function animateSpin(finalGrid) {
  return new Promise((resolve) => {
    const cells = Array.from(document.querySelectorAll(".slots-reel-cell"));
    const symbols = Object.keys(SYMBOL_LABEL);
    const randomSymbol = () => symbols[Math.floor(Math.random() * symbols.length)];
    const columnOf = (i) => i % 3;
    const rowOf = (i) => Math.floor(i / 3);

    // Each column lands roughly 1.15s after the previous one - just past
    // per-column-stop.mp3's real length (1.097s, see SFX_DURATION_MS) so
    // each "thunk" has essentially finished before the next one fires,
    // instead of piling up into noise. Rows within a column land almost
    // together (a small stagger keeps it feeling alive) so the reel still
    // reads as "column stops", not nine cells stopping independently.
    const COLUMN_STOP_MS = [1150, 2300, 3450];
    const ROW_STAGGER_MS = 70;
    const stopTimes = cells.map((_, i) => COLUMN_STOP_MS[columnOf(i)] + rowOf(i) * ROW_STAGGER_MS);

    const startedAt = performance.now();
    let remaining = cells.length;

    cells.forEach((cell, i) => {
      cell.classList.add("spinning");
      const stopAt = stopTimes[i];

      // A real reel doesn't tick at a constant rate right up to the
      // moment it stops - it slows down as it settles. Cycle fast for
      // most of the spin, then ramp the tick interval up over the final
      // ~450ms so the last few symbols visibly "ch...ch...ch" into
      // place instead of snapping straight from a blur to the answer.
      const decelWindowMs = 450;
      const scheduleNextTick = () => {
        const elapsed = performance.now() - startedAt;
        const remainingMs = stopAt - elapsed;
        if (remainingMs <= 0) return; // the stop timer below takes over from here
        const t = Math.max(0, 1 - remainingMs / decelWindowMs); // 0 early on -> 1 right before stop
        const tickInterval = 55 + t * 150; // 55ms fast flicker -> ~205ms just before landing
        cell.querySelector("img").src = symbolImg(randomSymbol());
        cell._spinTimer = setTimeout(scheduleNextTick, tickInterval);
      };
      scheduleNextTick();

      setTimeout(() => {
        clearTimeout(cell._spinTimer);
        cell.classList.remove("spinning");
        const symbol = finalGrid[i];
        cell.querySelector("img").src = symbolImg(symbol);
        cell.classList.toggle("wild-cell", symbol === WILD_SYMBOL);
        cell.classList.add("just-landed");
        setTimeout(() => cell.classList.remove("just-landed"), 260);
        // A light haptic tick as each column lands adds to the "it's
        // really landing" feel on top of the visual slow-down, and this
        // is also where the actual per-column-stop "chrrr" sound fires -
        // once per column (row 0 landing = the column has landed), not
        // once per cell, so it reads as one thunk per column like the
        // haptic already does.
        if (rowOf(i) === 0) {
          tg?.HapticFeedback?.impactOccurred?.("light");
          playSound("columnStop");
          // Last column landing = the spin is visually resolved - cut the
          // ambient spin bed short right here instead of letting its
          // remaining ~230ms trail on top of the result.
          if (columnOf(i) === 2) stopSpinSound();
        }
        remaining -= 1;
        if (remaining === 0) resolve();
      }, stopAt);
    });
  });
}

// ---------------------------------------------------------------------
// Spin action
// ---------------------------------------------------------------------
async function onSpin() {
  if (state.spinning) return;
  if (totalAvailable() < totalBet()) {
    toast("Not enough balance for that bet.", "error");
    return;
  }
  state.spinning = true;
  clearWinHighlights();
  setResultBanner("", "");
  document.getElementById("slots-spin-btn").classList.add("spinning");
  renderBetControls();
  playSpinSound();

  let result;
  try {
    // Fire the network request immediately; animateSpin() is called once
    // the real, already-resolved grid comes back, so tapping SPIN starts
    // the reel-cycling visual (and the spin sound) in the same instant.
    result = await api("/api/slots/spin", {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, coin_bet: coinBet(), active_lines: state.activeLines }),
    });
    await animateSpin(result.grid); // also fires per-column-stop sfx and cuts the spin bed on the last column
  } catch (e) {
    stopSpinSound();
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
    setResultBanner(`🎉 ${result.payout_amount} ብር አሸንፈዋል!`, "win");
    tg?.HapticFeedback?.notificationOccurred?.("success");
    // Spin stays locked through the whole staggered reveal - otherwise a
    // fast tap could stack a new spin's sounds on top of this result's
    // celebration, which is exactly the "chaos" this whole rework is
    // meant to avoid.
    await revealWinLines(result.win_lines);
  } else {
    setResultBanner("በዚህ ዙር አላሸነፉም - እንደገና ይሞክሩ!", "lose");
    tg?.HapticFeedback?.notificationOccurred?.("warning");
    playSound("noWin");
    await sleep(SFX_DURATION_MS.noWin);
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
  // Highest payout first for a satisfying "best prizes at the top" read.
  const order = [...Object.keys(state.payouts)].sort((a, b) => (state.payouts[b]["3"] || 0) - (state.payouts[a]["3"] || 0));
  order.forEach((sym) => {
    const counts = state.payouts[sym];
    if (!counts) return;
    const isWild = sym === WILD_SYMBOL;
    const isPartial = PARTIAL_MATCH_SYMBOLS.includes(sym);
    const multText = isPartial
      ? `${counts["1"] || 0}× / ${counts["2"] || 0}× / ${counts["3"] || 0}×`
      : `${counts["3"] || 0}×`;
    const row = document.createElement("div");
    row.className = "slots-paytable-row";
    row.innerHTML = `
      <span class="slots-paytable-symbol">
        <img src="${symbolImg(sym)}" alt="">
        <span class="muted small">${SYMBOL_LABEL[sym] || sym}</span>
        ${isWild ? '<span class="slots-paytable-tag">ዱር</span>' : ""}
        ${isPartial ? '<span class="slots-paytable-tag">1-2-3</span>' : ""}
      </span>
      <span class="slots-paytable-multiplier">${multText}</span>
    `;
    list.appendChild(row);
  });
}

async function openHistoryModal() {
  document.getElementById("slots-history-modal").classList.remove("hidden");
  const list = document.getElementById("slots-history-list");
  list.innerHTML = `<p class="muted small">በመጫን ላይ…</p>`;
  try {
    const res = await api(`/api/slots/history?player_id=${state.playerId}&limit=20`);
    if (!res.spins.length) {
      list.innerHTML = `<p class="muted small">እስካሁን ምንም ሽክርክሪት የለም - መልካም እድል!</p>`;
      return;
    }
    list.innerHTML = "";
    res.spins.forEach((s) => {
      const row = document.createElement("div");
      row.className = `slots-history-row ${s.is_win ? "win" : ""}`;
      const gridImgs = s.grid.map((sym) => `<img src="${symbolImg(sym)}" alt="">`).join("");
      const time = new Date(s.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      const coin = Number(s.coin_bet);
      const lines = Number(s.active_lines);
      const hasBreakdown = Number.isFinite(coin) && Number.isFinite(lines);
      const betBreakdown = hasBreakdown
        ? `${coin} ETB × ${lines} ${lines === 1 ? "line" : "lines"}`
        : `Total bet: ${s.bet_amount} ETB`;
      row.innerHTML = `
        <div>
          <div class="slots-history-grid-mini">${gridImgs}</div>
          <div class="slots-history-time">${time}</div>
        </div>
        <div class="slots-history-meta">
          <div>${betBreakdown}</div>
          ${hasBreakdown ? `<div class="slots-history-time">Total bet: ${s.bet_amount} ETB</div>` : ""}
          <div class="slots-history-payout ${s.is_win ? "positive" : ""}">${s.is_win ? `Won +${s.payout_amount} ETB` : "No win"}</div>
        </div>
      `;
      list.appendChild(row);
    });
  } catch (e) {
    list.innerHTML = `<p class="muted small">ታሪክ መጫን አልተቻለም።</p>`;
  }
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
function wireEvents() {
  document.getElementById("slots-game-select-btn").addEventListener("click", () => {
    window.location.href = "/app";
  });
  document.getElementById("slots-gate-back-btn")?.addEventListener("click", () => {
    window.location.href = "/app";
  });
  document.getElementById("slots-sound-btn").textContent = state.soundEnabled ? "🔊" : "🔇";
  document.getElementById("slots-sound-btn").addEventListener("click", toggleSound);
  document.getElementById("slots-coin-minus").addEventListener("click", () => adjustCoinBet(-1));
  document.getElementById("slots-coin-plus").addEventListener("click", () => adjustCoinBet(1));
  document.getElementById("slots-lines-minus").addEventListener("click", () => adjustLines(-1));
  document.getElementById("slots-lines-plus").addEventListener("click", () => adjustLines(1));
  document.getElementById("slots-spin-btn").addEventListener("click", onSpin);
  document.getElementById("slots-paytable-btn").addEventListener("click", () => {
    document.getElementById("slots-paytable-modal").classList.remove("hidden");
  });
  document.getElementById("slots-history-btn").addEventListener("click", openHistoryModal);
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => document.getElementById(btn.dataset.close).classList.add("hidden"));
  });
  document.querySelectorAll("[data-info-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-info-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("slots-info-howto").classList.toggle("active", btn.dataset.infoTab === "howto");
      document.getElementById("slots-info-paytable").classList.toggle("active", btn.dataset.infoTab === "paytable");
    });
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
    document.getElementById("slots-gate-message").textContent = e.message || "Couldn't load Fruit Reels right now.";
    showView("slots-gate-view");
    return;
  }

  if (!res.allowed) {
    document.getElementById("slots-gate-message").textContent = res.reason || "This game isn't available to your account yet.";
    showView("slots-gate-view");
    return;
  }

  state.coinBetOptions = res.coin_bet_options;
  state.coinBetIndex = Math.max(0, state.coinBetOptions.indexOf(res.default_coin_bet));
  state.activeLines = res.default_active_lines;
  state.maxActiveLines = res.max_active_lines;
  state.payouts = res.payouts;
  state.realBalance = res.real_balance;
  state.wonBalance = res.won_balance;
  state.bonusBalance = res.bonus_balance;

  renderBalances();
  renderBetControls();
  renderPaytable();
  showView("slots-game-view");
}

main();
