// Fruit Slots - High Performance Mini App with Optimistic Infinite Reels,
// Latency Hiding, Synthesized Web Audio Sound FX, and Haptic Feedback.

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

// Row-major cell indices for each of the 5 paylines.
const PAYLINES = {
  top: [0, 1, 2],
  middle: [3, 4, 5],
  bottom: [6, 7, 8],
  diagonal_tl_br: [0, 4, 8],
  diagonal_tr_bl: [2, 4, 6],
};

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
  soundEnabled: localStorage.getItem("slots_sound_enabled") !== "false",
  reelsState: [
    ["cherry", "lemon", "orange"],
    ["watermelon", "bell", "star"],
    ["seven", "cherry", "lemon"]
  ]
};

window.state = state;

// ---------------------------------------------------------------------
// Web Audio API Synthesizer - 100% offline physical sound effects
// ---------------------------------------------------------------------
let audioCtx = null;

function getAudioContext() {
  if (!audioCtx) {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  }
  if (audioCtx.state === "suspended") {
    audioCtx.resume();
  }
  return audioCtx;
}

function playSound(type) {
  if (!state.soundEnabled) return;
  try {
    const ctx = getAudioContext();
    const now = ctx.currentTime;

    if (type === "click") {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(140, now);
      osc.frequency.exponentialRampToValueAtTime(45, now + 0.04);
      gain.gain.setValueAtTime(0.06, now);
      gain.gain.exponentialRampToValueAtTime(0.01, now + 0.04);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.05);
    } else if (type === "stop") {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(100, now);
      osc.frequency.exponentialRampToValueAtTime(35, now + 0.1);
      gain.gain.setValueAtTime(0.15, now);
      gain.gain.exponentialRampToValueAtTime(0.01, now + 0.1);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.11);
    } else if (type === "win") {
      const notes = [261.63, 329.63, 392.00, 523.25, 659.25, 783.99, 1046.50];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + idx * 0.07);
        gain.gain.setValueAtTime(0.0, now + idx * 0.07);
        gain.gain.linearRampToValueAtTime(0.1, now + idx * 0.07 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.005, now + idx * 0.07 + 0.3);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.07);
        osc.stop(now + idx * 0.07 + 0.35);
      });
    } else if (type === "lose") {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(110, now);
      osc.frequency.linearRampToValueAtTime(65, now + 0.2);
      gain.gain.setValueAtTime(0.05, now);
      gain.gain.exponentialRampToValueAtTime(0.01, now + 0.2);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.21);
    }
  } catch (e) {
    console.error("Synthesizer error:", e);
  }
}

// ---------------------------------------------------------------------
// Identity Setup
// ---------------------------------------------------------------------
function initIdentity() {
  const user = tg?.initDataUnsafe?.user;
  if (user) {
    state.telegramId = String(user.id);
    state.playerId = `tg_${user.id}`;
    return;
  }

  let mockId = localStorage.getItem("slots_mock_user_id");
  if (!mockId) {
    mockId = `tg_mock_${Math.floor(100000 + Math.random() * 900000)}`;
    localStorage.setItem("slots_mock_user_id", mockId);
  }
  state.telegramId = mockId.replace(/^tg_/, "");
  state.playerId = mockId;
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
  el.classList.remove("hidden");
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
// Reels View and Optimistic High-Speed Spin Engine
// ---------------------------------------------------------------------
function buildReels() {
  for (let c = 0; c < 3; c++) {
    const columnEl = document.querySelector(`.slots-reel-column[data-col="${c}"]`);
    if (!columnEl) continue;
    const stripEl = columnEl.querySelector(".slots-reel-strip");
    stripEl.innerHTML = "";
    stripEl.style.transition = "none";
    stripEl.style.transform = "translateY(0%)";

    const currentReel = state.reelsState[c];
    currentReel.forEach((sym) => {
      const cell = document.createElement("div");
      cell.className = "slots-reel-cell";
      const span = document.createElement("span");
      span.className = "slots-symbol";
      span.textContent = SYMBOL_EMOJI[sym] || "🍒";
      cell.appendChild(span);
      stripEl.appendChild(cell);
    });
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
  const svg = document.getElementById("slots-payline-svg");
  svg.innerHTML = "";
  document.getElementById("slots-machine").classList.remove("win");
}

function highlightWinLines(winLines) {
  const machine = document.getElementById("slots-machine");
  const svg = document.getElementById("slots-payline-svg");
  svg.innerHTML = "";
  if (!winLines.length) return;
  machine.classList.add("win");

  winLines.forEach((wl) => {
    const indices = PAYLINES[wl.line] || [];
    indices.forEach((idx) => {
      const col = idx % 3;
      const row = Math.floor(idx / 3);
      const columnEl = document.querySelector(`.slots-reel-column[data-col="${col}"]`);
      if (columnEl) {
        const cells = columnEl.querySelectorAll(".slots-reel-cell");
        if (cells[row]) {
          cells[row].classList.add("win-cell");
        }
      }
    });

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

// Stored active spin contexts to manage optimistic rolling
let activeSpinContexts = [];

/** Instantly starts high-speed rolling cylinders optimistically
 * on all 3 columns in parallel. Returns an object allowing us to "stop"
 * the rolling once the API resolves. */
function startOptimisticRolling() {
  const symbols = Object.keys(SYMBOL_EMOJI);
  const contexts = [];
  activeSpinContexts = contexts;

  for (let c = 0; c < 3; c++) {
    const colIndex = c;
    const currentSymbols = state.reelsState[colIndex];

    const columnEl = document.querySelector(`.slots-reel-column[data-col="${colIndex}"]`);
    if (!columnEl) continue;
    const stripEl = columnEl.querySelector(".slots-reel-strip");

    // Rebuild strip with a continuous loops sequence (length 15)
    const rollingSymbols = [...currentSymbols];
    for (let i = 0; i < 12; i++) {
      rollingSymbols.push(symbols[Math.floor(Math.random() * symbols.length)]);
    }

    stripEl.innerHTML = "";
    stripEl.style.transition = "none";
    stripEl.style.transform = "translateY(0%)";

    rollingSymbols.forEach((sym) => {
      const cell = document.createElement("div");
      cell.className = "slots-reel-cell";
      const span = document.createElement("span");
      span.className = "slots-symbol";
      span.textContent = SYMBOL_EMOJI[sym] || "🍒";
      cell.appendChild(span);
      stripEl.appendChild(cell);
    });

    // Force layout reflow
    stripEl.offsetHeight;

    // Fast loop click timer
    let clickTimer = null;
    let clickDelay = 35;
    const playClickChain = () => {
      if (!state.spinning) return;
      playSound("click");
      clickTimer = setTimeout(playClickChain, clickDelay);
    };
    setTimeout(playClickChain, colIndex * 120);

    // Slide upward to initiate optimistic continuous spin
    const baseDuration = 0.5;
    stripEl.style.transition = `transform ${baseDuration}s linear`;
    // 12 cells shift is 12 / 15 = 80%
    stripEl.style.transform = "translateY(-80%)";

    // Set up continuous rotation listener if the API is slow
    const spinResetTimer = setInterval(() => {
      if (!state.spinning) {
        clearInterval(spinResetTimer);
        return;
      }
      stripEl.style.transition = "none";
      stripEl.style.transform = "translateY(0%)";
      stripEl.offsetHeight;
      stripEl.style.transition = `transform ${baseDuration}s linear`;
      stripEl.style.transform = "translateY(-80%)";
    }, baseDuration * 1000);

    contexts.push({
      colIndex,
      stripEl,
      clickTimer,
      spinResetTimer,
      currentSymbols,
      stopReel: (target3) => {
        clearInterval(spinResetTimer);
        clearTimeout(clickTimer);

        // Build precise final alignment sequence (length 11 to stop snappily)
        const stoppingSymbols = [...state.reelsState[colIndex]];
        for (let i = 0; i < 5; i++) {
          stoppingSymbols.push(symbols[Math.floor(Math.random() * symbols.length)]);
        }
        stoppingSymbols.push(...target3);

        stripEl.style.transition = "none";
        stripEl.style.transform = "translateY(0%)";
        stripEl.innerHTML = "";

        stoppingSymbols.forEach((sym) => {
          const cell = document.createElement("div");
          cell.className = "slots-reel-cell";
          const span = document.createElement("span");
          span.className = "slots-symbol";
          span.textContent = SYMBOL_EMOJI[sym] || "🍒";
          cell.appendChild(span);
          stripEl.appendChild(cell);
        });

        stripEl.offsetHeight;

        // Snipped stopping timing: Snappy 0.6s physical stop duration
        const stopDuration = 0.6;
        stripEl.style.transition = `transform ${stopDuration}s cubic-bezier(0.1, 0.85, 0.2, 1.05)`;
        // Shifting upward by 8 cells to align target symbols at indices [8, 9, 10]
        // 8 / 11 = 72.727272%
        stripEl.style.transform = "translateY(-72.727272%)";

        return new Promise((colResolve) => {
          setTimeout(() => {
            playSound("stop");
            tg?.HapticFeedback?.impactOccurred?.("medium");

            // Anchor current resting state
            state.reelsState[colIndex] = target3;

            // Reset silently to rest position
            stripEl.style.transition = "none";
            stripEl.style.transform = "translateY(0%)";
            stripEl.innerHTML = "";
            target3.forEach((sym) => {
              const cell = document.createElement("div");
              cell.className = "slots-reel-cell";
              const span = document.createElement("span");
              span.className = "slots-symbol";
              span.textContent = SYMBOL_EMOJI[sym] || "🍒";
              cell.appendChild(span);
              stripEl.appendChild(cell);
            });

            colResolve();
          }, stopDuration * 1000);
        });
      }
    });
  }

  return contexts;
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

  // 1. Instantly start high-speed cylinder rolling!
  const rollContexts = startOptimisticRolling();
  const startTime = Date.now();

  let result;
  try {
    // 2. Dispatch network API call in parallel
    result = await api("/api/slots/spin", {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, bet_amount: state.betAmount }),
    });

    // 3. Guarantee a short minimum roll duration (e.g., 600ms) for snappy visual feedback
    const elapsed = Date.now() - startTime;
    const minDuration = 600;
    if (elapsed < minDuration) {
      await new Promise((res) => setTimeout(res, minDuration - elapsed));
    }

    // 4. Trigger premium sequential "thud... thud... thud..." separate stop sequence!
    const target3_0 = [result.grid[0], result.grid[3], result.grid[6]];
    const target3_1 = [result.grid[1], result.grid[4], result.grid[7]];
    const target3_2 = [result.grid[2], result.grid[5], result.grid[8]];

    // Stop Reel 0 and wait for it to settle
    await rollContexts[0].stopReel(target3_0);
    await new Promise((res) => setTimeout(res, 350)); // classic slot suspense delay before reel 1 stops

    // Stop Reel 1 and wait for it to settle
    await rollContexts[1].stopReel(target3_1);
    await new Promise((res) => setTimeout(res, 350)); // classic slot suspense delay before reel 2 stops

    // Stop Reel 2 and wait for it to settle
    await rollContexts[2].stopReel(target3_2);

  } catch (e) {
    // Graceful recovery
    state.spinning = false;
    document.getElementById("slots-spin-btn").classList.remove("spinning");
    rollContexts.forEach((ctx) => {
      clearInterval(ctx.spinResetTimer);
      clearTimeout(ctx.clickTimer);
    });
    buildReels();
    toast(e.message || "Spin failed. Please try again.", "error");
    renderBetControls();
    return;
  }

  state.realBalance = result.real_balance;
  state.wonBalance = result.won_balance;
  state.bonusBalance = result.bonus_balance;
  renderBalances();

  state.spinning = false;
  document.getElementById("slots-spin-btn").classList.remove("spinning");
  renderBetControls();

  if (result.is_win) {
    highlightWinLines(result.win_lines);
    setResultBanner(`🎉 You won ${result.payout_amount} ETB!`, "win");
    playSound("win");
    tg?.HapticFeedback?.notificationOccurred?.("success");
  } else {
    setResultBanner("No win this time - spin again!", "lose");
    playSound("lose");
    tg?.HapticFeedback?.notificationOccurred?.("warning");
  }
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
// Navigation Redirects
// ---------------------------------------------------------------------
function redirectToLobby() {
  location.href = "/app";
}

function toggleSound() {
  state.soundEnabled = !state.soundEnabled;
  localStorage.setItem("slots_sound_enabled", state.soundEnabled);
  document.getElementById("slots-sound-toggle-btn").textContent = state.soundEnabled ? "🔊" : "🔇";
  toast(state.soundEnabled ? "Sound enabled" : "Sound muted");
}

// ---------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------
function wireEvents() {
  document.getElementById("slots-bet-minus").addEventListener("click", () => adjustBet(-state.betStep));
  document.getElementById("slots-bet-plus").addEventListener("click", () => adjustBet(state.betStep));
  document.getElementById("slots-bet-max").addEventListener("click", setMaxBet);
  document.getElementById("slots-spin-btn").addEventListener("click", onSpin);
  document.getElementById("slots-sound-toggle-btn").addEventListener("click", toggleSound);
  document.getElementById("slots-sound-toggle-btn").textContent = state.soundEnabled ? "🔊" : "🔇";

  document.getElementById("slots-paytable-btn").addEventListener("click", () => {
    document.getElementById("slots-paytable-modal").classList.remove("hidden");
  });
  document.getElementById("slots-history-btn").addEventListener("click", openHistoryModal);

  // Navigation Links
  document.getElementById("slots-back-lobby-btn").addEventListener("click", redirectToLobby);
  document.getElementById("slots-gate-back-btn").addEventListener("click", redirectToLobby);
  document.getElementById("slots-deposit-btn").addEventListener("click", () => {
    document.getElementById("slots-deposit-modal").classList.remove("hidden");
  });
  document.getElementById("slots-deposit-redirect-btn").addEventListener("click", redirectToLobby);

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => document.getElementById(btn.dataset.close).classList.add("hidden"));
  });
}

async function main() {
  initIdentity();
  wireEvents();
  buildReels();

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
