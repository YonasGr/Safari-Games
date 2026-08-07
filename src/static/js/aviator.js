// Aviator - Mini App frontend
//
// This file NEVER decides an outcome. The server (AviatorService, see
// src/services/aviator_service.py) owns the round state machine, the
// provably-fair crash point, and every balance change. This script only:
//   1. renders the multiplier curve + plane from ticks pushed over /ws/aviator
//   2. sends bet/cashout requests and displays whatever the server returns
// Same division of labor as fruitslots.js follows for spin results.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

window.addEventListener("error", (e) => {
  console.error("Aviator error:", e.error || e.message);
  setStatus(`Error: ${e.message || "something went wrong"}`, true);
});
window.addEventListener("unhandledrejection", (e) => {
  console.error("Aviator unhandled rejection:", e.reason);
  setStatus(`Error: ${e.reason?.message || "something went wrong"}`, true);
});

const API = "";

function getPlayerId() {
  const user = tg?.initDataUnsafe?.user;
  if (user?.id) return `tg_${user.id}`;
  // Web fallback session id, same convention app.js/gameselect.js use.
  let id = localStorage.getItem("web_player_id");
  if (!id) {
    id = `web_${crypto.randomUUID()}`;
    localStorage.setItem("web_player_id", id);
  }
  return id;
}
const PLAYER_ID = getPlayerId();

function authHeaders(extra = {}) {
  const headers = { "Content-Type": "application/json", ...extra };
  if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;
  return headers;
}

async function api(path, options = {}) {
  const res = await fetch(`${API}${path}`, { ...options, headers: authHeaders(options.headers) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

// ---------------------------------------------------------------------------
// DOM refs
// ---------------------------------------------------------------------------
const canvas = document.getElementById("curve-canvas");
const ctx = canvas.getContext("2d");
const multiplierEl = document.getElementById("multiplier-value");
const phaseEl = document.getElementById("phase-label");
const crashBanner = document.getElementById("crash-banner");
const crashValueEl = document.getElementById("crash-value");
const historyStrip = document.getElementById("history-strip");
const stakeInput = document.getElementById("stake-input");
const autoInput = document.getElementById("autocashout-input");
const actionBtn = document.getElementById("action-btn");
const statusLine = document.getElementById("status-line");
const verifyBtn = document.getElementById("verify-btn");
const verifyModal = document.getElementById("verify-modal");
const verifyFields = document.getElementById("verify-fields");
const closeVerifyBtn = document.getElementById("close-verify");
const backBtn = document.getElementById("back-btn");

backBtn.addEventListener("click", () => { window.location.href = "/app"; });

function setStatus(text, isError = false) {
  statusLine.textContent = text;
  statusLine.style.color = isError ? "var(--av-red)" : "var(--av-muted)";
}

// ---------------------------------------------------------------------------
// Canvas sizing + the curve/plane renderer
// ---------------------------------------------------------------------------
function resizeCanvas() {
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
window.addEventListener("resize", resizeCanvas);
resizeCanvas();

// Maps elapsed seconds + multiplier onto a curve inside the canvas,
// growing right/up as the multiplier climbs - visually the same shape
// as every crash game, but purely a display transform over server ticks.
function drawFrame(elapsedSeconds, multiplier, crashed) {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  ctx.clearRect(0, 0, w, h);

  const padX = 24, padY = 24;
  const plotW = w - padX * 2;
  const plotH = h - padY * 2;

  // Time/mult axes auto-scale so the curve always fits, using the
  // current point as the far corner (simple, cheap, good enough for a
  // continuously-growing live line).
  const maxT = Math.max(elapsedSeconds * 1.15, 3);
  const maxM = Math.max(multiplier * 1.25, 2);

  const points = [];
  const steps = 40;
  for (let i = 0; i <= steps; i++) {
    const t = (elapsedSeconds * i) / steps;
    const m = Math.exp(Math.log(multiplier) * (i / steps)); // matches server's exponential growth shape
    const x = padX + (t / maxT) * plotW;
    const y = h - padY - ((m - 1) / (maxM - 1)) * plotH;
    points.push([x, y]);
  }

  // Filled area under the curve.
  const grad = ctx.createLinearGradient(0, padY, 0, h - padY);
  grad.addColorStop(0, crashed ? "oklch(55% 0.18 28 / 0.28)" : "oklch(80% 0.14 88 / 0.28)");
  grad.addColorStop(1, "oklch(20% 0.02 265 / 0)");
  ctx.beginPath();
  ctx.moveTo(padX, h - padY);
  points.forEach(([x, y]) => ctx.lineTo(x, y));
  ctx.lineTo(points[points.length - 1][0], h - padY);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // The line itself.
  ctx.beginPath();
  points.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  ctx.strokeStyle = crashed ? "oklch(55% 0.18 28)" : "oklch(80% 0.14 88)";
  ctx.lineWidth = 3;
  ctx.lineCap = "round";
  ctx.stroke();

  // A small vector plane at the leading edge - drawn as a filled path,
  // not an image, so it never depends on any external asset.
  const [px, py] = points[points.length - 1];
  drawPlane(px, py, points);
}

function drawPlane(x, y, points) {
  // Angle the plane along its current direction of travel.
  const prev = points[Math.max(0, points.length - 4)];
  const angle = Math.atan2(y - prev[1], x - prev[0]);

  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.scale(1.1, 1.1);

  ctx.fillStyle = "oklch(96% 0.01 265)";
  ctx.beginPath();
  // Simple side-profile silhouette: fuselage + tail + wing, all one path.
  ctx.moveTo(14, 0);
  ctx.lineTo(-6, -5);
  ctx.lineTo(-10, -3);
  ctx.lineTo(-4, 0);
  ctx.lineTo(-10, 3);
  ctx.lineTo(-6, 5);
  ctx.closePath();
  ctx.fill();

  // Wing.
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(-2, -9);
  ctx.lineTo(2, -2);
  ctx.closePath();
  ctx.fillStyle = "oklch(80% 0.14 88)";
  ctx.fill();

  ctx.restore();
}

// ---------------------------------------------------------------------------
// Round state
// ---------------------------------------------------------------------------
let phase = "waiting";       // "waiting" | "running" | "crashed"
let liveMultiplier = 1.0;
let liveElapsed = 0;
let myBet = null;            // set once a bet is confirmed placed for the current round
let currentRoundId = null;

function renderHistory(history) {
  historyStrip.innerHTML = "";
  history.forEach((v) => {
    const chip = document.createElement("span");
    chip.className = "history-chip " + (v >= 2 ? "high" : v < 1.5 ? "low" : "");
    chip.textContent = `${v.toFixed(2)}x`;
    historyStrip.appendChild(chip);
  });
}

function renderPhase() {
  crashBanner.classList.toggle("hidden", phase !== "crashed");
  if (phase === "waiting") {
    phaseEl.textContent = "Betting open — place your bet";
  } else if (phase === "running") {
    phaseEl.textContent = myBet ? "Cash out before it flies away!" : "Round in progress";
  } else {
    phaseEl.textContent = "Waiting for next round…";
  }

  const canBet = phase === "waiting" && !myBet;
  const canCashout = phase === "running" && myBet;
  actionBtn.disabled = !(canBet || canCashout);
  actionBtn.classList.toggle("cashout", !!canCashout);
  actionBtn.textContent = canCashout
    ? `Cash Out  ${(stakeAmountFor(myBet) * liveMultiplier).toFixed(0)} ETB`
    : "Place Bet";
}

function stakeAmountFor(bet) {
  return bet ? bet.stake : Number(stakeInput.value || 0);
}

function tick(elapsedSeconds, multiplier) {
  liveMultiplier = multiplier;
  liveElapsed = elapsedSeconds;
  multiplierEl.textContent = `${multiplier.toFixed(2)}x`;
  drawFrame(elapsedSeconds, multiplier, false);
  renderPhase();
}

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------
// Standard base64 (btoa) emits "+", "/", "=" - all invalid characters in
// an HTTP/WebSocket subprotocol token per RFC 6455. Browsers reject the
// handshake outright if any appear, which silently strands the client on
// its initial static state forever (no tick/round_waiting/crashed ever
// arrives). Must be base64url with padding stripped - same encoding
// app.js's connectWebSocket() already uses correctly for the Bingo room
// socket; this file just didn't match it.
function toBase64Url(str) {
  return btoa(unescape(encodeURIComponent(str)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

function connectSocket() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const protocols = tg?.initData ? [`tg.${toBase64Url(tg.initData)}`] : undefined;
  const ws = new WebSocket(`${proto}//${location.host}/ws/aviator`, protocols);

  ws.onopen = () => refreshState();
  ws.onclose = () => setTimeout(connectSocket, 1500); // reconnect - a dropped socket must never strand the player mid-round
  ws.onerror = () => ws.close();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    switch (msg.type) {
      case "round_waiting":
        phase = "waiting";
        currentRoundId = msg.id;
        myBet = null;
        liveMultiplier = 1.0;
        multiplierEl.textContent = "1.00x";
        drawFrame(0, 1.0, false);
        renderPhase();
        break;
      case "round_started":
        phase = "running";
        renderPhase();
        break;
      case "tick":
        if (phase !== "running") phase = "running";
        tick(msg.elapsed_seconds, msg.multiplier);
        break;
      case "crashed":
        phase = "crashed";
        crashValueEl.textContent = `${Number(msg.crash_point).toFixed(2)}x`;
        drawFrame(liveElapsed, msg.crash_point, true);
        renderPhase();
        if (myBet) setStatus("Round crashed — better luck next flight.");
        break;
      case "cashed_out":
        if (msg.player_id === PLAYER_ID) {
          myBet = null;
          setStatus(`Cashed out at ${Number(msg.multiplier).toFixed(2)}x for ${msg.payout} ETB.`);
          renderPhase();
        }
        break;
    }
  };
}

async function refreshState() {
  try {
    const state = await api("/api/aviator/state");
    currentRoundId = state.id;
    phase = state.status === "crashed" ? "waiting" : state.status; // between-round poll lands as effectively waiting for the client
    liveMultiplier = state.live_multiplier;
    liveElapsed = state.elapsed_seconds;
    multiplierEl.textContent = `${liveMultiplier.toFixed(2)}x`;
    drawFrame(liveElapsed, liveMultiplier, false);
    renderHistory(state.history || []);
    renderPhase();
  } catch (e) {
    setStatus(e.message, true);
  }
}

// ---------------------------------------------------------------------------
// Bet / cashout actions
// ---------------------------------------------------------------------------
document.querySelectorAll(".step-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const step = Number(btn.dataset.step);
    stakeInput.value = Math.max(1, Number(stakeInput.value || 0) + step);
  });
});

actionBtn.addEventListener("click", async () => {
  actionBtn.disabled = true;
  try {
    if (myBet) {
      const result = await api("/api/aviator/cashout", {
        method: "POST",
        body: JSON.stringify({ player_id: PLAYER_ID }),
      });
      myBet = null;
      setStatus(`Cashed out at ${Number(result.cashed_out_at).toFixed(2)}x for ${result.payout} ETB.`);
    } else {
      const stake = Number(stakeInput.value);
      const autoCashout = autoInput.value ? Number(autoInput.value) : null;
      const result = await api("/api/aviator/bet", {
        method: "POST",
        body: JSON.stringify({ player_id: PLAYER_ID, stake, auto_cashout_at: autoCashout }),
      });
      myBet = result;
      setStatus(`Bet placed: ${stake} ETB. Good luck!`);
    }
  } catch (e) {
    setStatus(e.message, true);
  } finally {
    renderPhase();
  }
});

// ---------------------------------------------------------------------------
// Provably-fair verification modal
// ---------------------------------------------------------------------------
verifyBtn.addEventListener("click", async () => {
  verifyModal.classList.remove("hidden");
  verifyFields.innerHTML = "<p>Loading…</p>";
  try {
    // Verification is only available for the previous (already-crashed)
    // round's history entries - point at the most recent one.
    const state = await api("/api/aviator/state");
    if (state.status !== "crashed") {
      verifyFields.innerHTML = "<p>The current round hasn't crashed yet — check back once it has to verify it.</p>";
      return;
    }
    const data = await api(`/api/aviator/round/${state.id}/verify`);
    verifyFields.innerHTML = `
      <div><b>Round ID</b>${data.round_id}</div>
      <div><b>Crash point</b>${data.crash_point}x</div>
      <div><b>Server seed (revealed)</b>${data.server_seed}</div>
      <div><b>Commit hash (published before betting closed)</b>${data.server_seed_hash}</div>
    `;
  } catch (e) {
    verifyFields.innerHTML = `<p>${e.message}</p>`;
  }
});
document.getElementById("aviator-gate-back-btn")?.addEventListener("click", () => {
  window.location.href = "/app";
});

function showView(id) {
  document.querySelectorAll(".aviator-view").forEach((v) => {
    v.classList.add("hidden");
    v.classList.remove("active");
  });
  const target = document.getElementById(id);
  if (target) {
    target.classList.remove("hidden");
    target.classList.add("active");
  }
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function main() {
  let res;
  try {
    res = await api(`/api/aviator/state?player_id=${PLAYER_ID}`);
  } catch (e) {
    document.getElementById("aviator-gate-message").textContent = e.message || "Couldn't load Aviator right now.";
    showView("aviator-gate-view");
    return;
  }

  if (!res.allowed) {
    document.getElementById("aviator-gate-message").textContent = res.reason || "Aviator is currently in private admin testing.";
    showView("aviator-gate-view");
    return;
  }

  if (res.min_bet) stakeInput.min = res.min_bet;
  if (res.max_bet) stakeInput.max = res.max_bet;

  showView("game-view");
  // The canvas was sized at 0x0 back at script load (its container was
  // still `display:none` behind the loading/gate screen at that point -
  // getBoundingClientRect() on a hidden element returns zero). Now that
  // #game-view is actually visible, re-measure and re-size it - without
  // this, every draw call below paints into a zero-area canvas forever
  // and nothing ever appears, even though the multiplier text and phase
  // label (plain textContent, unrelated to canvas size) update fine.
  // requestAnimationFrame so this runs after the browser has committed
  // the display:none -> visible layout change.
  requestAnimationFrame(resizeCanvas);
  connectSocket();
}

main();

