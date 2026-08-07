// Aviator - Professional Crash Game Engine
// Built for Safric Bingo / Telegram Mini App

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

window.addEventListener("error", (e) => {
  console.error("Aviator error:", e.error || e.message);
  setStatus(1, `Error: ${e.message || "Something went wrong"}`, true);
  setStatus(2, `Error: ${e.message || "Something went wrong"}`, true);
});
window.addEventListener("unhandledrejection", (e) => {
  console.error("Aviator unhandled rejection:", e.reason);
  setStatus(1, `Error: ${e.reason?.message || "Something went wrong"}`, true);
  setStatus(2, `Error: ${e.reason?.message || "Something went wrong"}`, true);
});

const API = "";

function getPlayerId() {
  const user = tg?.initDataUnsafe?.user;
  if (user?.id) return `tg_${user.id}`;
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
// Audio Synthesizer (Web Audio API)
// ---------------------------------------------------------------------------
class SoundEngine {
  constructor() {
    this.ctx = null;
    this.muted = localStorage.getItem("aviator_muted") === "true";
    this.engineOsc = null;
    this.engineGain = null;
    this.updateIcon();
  }

  init() {
    if (!this.ctx && typeof AudioContext !== "undefined") {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (this.ctx && this.ctx.state === "suspended") {
      this.ctx.resume();
    }
  }

  toggle() {
    this.muted = !this.muted;
    localStorage.setItem("aviator_muted", this.muted);
    this.updateIcon();
    if (this.muted && this.engineOsc) {
      this.stopEngineHum();
    }
  }

  updateIcon() {
    const btn = document.getElementById("sound-toggle-btn");
    if (btn) {
      btn.querySelector(".sound-icon").textContent = this.muted ? "🔇" : "🔊";
      btn.style.opacity = this.muted ? "0.6" : "1";
    }
  }

  startEngineHum() {
    if (this.muted) return;
    this.init();
    if (!this.ctx) return;
    this.stopEngineHum();

    try {
      this.engineOsc = this.ctx.createOscillator();
      this.engineGain = this.ctx.createGain();

      this.engineOsc.type = "sawtooth";
      this.engineOsc.frequency.setValueAtTime(110, this.ctx.currentTime); // A2 base tone

      // Low pass filter to smooth out saw raw edge
      const filter = this.ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.frequency.setValueAtTime(350, this.ctx.currentTime);

      this.engineGain.gain.setValueAtTime(0.01, this.ctx.currentTime);
      this.engineGain.gain.exponentialRampToValueAtTime(0.08, this.ctx.currentTime + 0.5);

      this.engineOsc.connect(filter);
      filter.connect(this.engineGain);
      this.engineGain.connect(this.ctx.destination);

      this.engineOsc.start();
    } catch (e) {
      console.warn("Audio init warning:", e);
    }
  }

  updateEnginePitch(multiplier) {
    if (this.muted || !this.engineOsc || !this.ctx) return;
    try {
      // Pitch scales logarithmically with multiplier growth
      const freq = Math.min(110 * Math.pow(multiplier, 0.45), 880);
      this.engineOsc.frequency.setTargetAtTime(freq, this.ctx.currentTime, 0.1);
    } catch (e) {}
  }

  stopEngineHum() {
    if (this.engineOsc) {
      try {
        if (this.engineGain && this.ctx) {
          this.engineGain.gain.setTargetAtTime(0.0001, this.ctx.currentTime, 0.05);
        }
        setTimeout(() => {
          try { this.engineOsc?.stop(); } catch (e) {}
          this.engineOsc = null;
        }, 80);
      } catch (e) {
        this.engineOsc = null;
      }
    }
  }

  playCashoutChime() {
    if (this.muted) return;
    this.init();
    if (!this.ctx) return;

    try {
      const now = this.ctx.currentTime;
      const notes = [523.25, 659.25, 783.99, 1046.50]; // C5, E5, G5, C6
      notes.forEach((freq, idx) => {
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(freq, now + idx * 0.06);

        gain.gain.setValueAtTime(0, now + idx * 0.06);
        gain.gain.linearRampToValueAtTime(0.15, now + idx * 0.06 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.06 + 0.35);

        osc.connect(gain);
        gain.connect(this.ctx.destination);

        osc.start(now + idx * 0.06);
        osc.stop(now + idx * 0.06 + 0.4);
      });
    } catch (e) {}
  }

  playCrashExplosion() {
    if (this.muted) return;
    this.init();
    if (!this.ctx) return;
    this.stopEngineHum();

    try {
      const now = this.ctx.currentTime;
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();

      osc.type = "sine";
      osc.frequency.setValueAtTime(140, now);
      osc.frequency.exponentialRampToValueAtTime(30, now + 0.4);

      gain.gain.setValueAtTime(0.25, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.45);

      osc.connect(gain);
      gain.connect(this.ctx.destination);

      osc.start(now);
      osc.stop(now + 0.5);
    } catch (e) {}
  }
}
const sound = new SoundEngine();

// ---------------------------------------------------------------------------
// HTML5 Canvas Rendering Engine
// ---------------------------------------------------------------------------
const canvas = document.getElementById("curve-canvas");
const ctx = canvas.getContext("2d");

let particles = [];
let screenShakeTimer = 0;

function resizeCanvas() {
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
window.addEventListener("resize", resizeCanvas);

function spawnExhaustParticles(x, y, angle) {
  const count = 2;
  for (let i = 0; i < count; i++) {
    const speed = 1.5 + Math.random() * 2;
    const spread = angle + (Math.random() - 0.5) * 0.6 + Math.PI; // push backwards
    particles.push({
      x: x + (Math.random() - 0.5) * 4,
      y: y + (Math.random() - 0.5) * 4,
      vx: Math.cos(spread) * speed,
      vy: Math.sin(spread) * speed,
      size: 3 + Math.random() * 4,
      alpha: 0.9,
      color: Math.random() > 0.4 ? "255, 68, 68" : "255, 187, 0", // flame red/amber
    });
  }
}

function spawnExplosionParticles(x, y) {
  particles = [];
  for (let i = 0; i < 40; i++) {
    const angle = Math.random() * Math.PI * 2;
    const speed = 2 + Math.random() * 6;
    particles.push({
      x, y,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      size: 4 + Math.random() * 6,
      alpha: 1.0,
      color: Math.random() > 0.3 ? "239, 68, 68" : "251, 191, 36",
    });
  }
}

function updateAndDrawParticles() {
  for (let i = particles.length - 1; i >= 0; i--) {
    const p = particles[i];
    p.x += p.vx;
    p.y += p.vy;
    p.alpha -= 0.025;
    p.size *= 0.96;

    if (p.alpha <= 0 || p.size <= 0.5) {
      particles.splice(i, 1);
      continue;
    }

    ctx.save();
    ctx.beginPath();
    ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
    ctx.fillStyle = `rgba(${p.color}, ${p.alpha})`;
    ctx.fill();
    ctx.restore();
  }
}

function drawBackgroundGrid(w, h, elapsed, multiplier) {
  ctx.save();
  ctx.strokeStyle = "rgba(255, 255, 255, 0.04)";
  ctx.lineWidth = 1;

  const stepX = 60;
  const offsetX = (elapsed * 40) % stepX;
  for (let x = w - offsetX; x > 0; x -= stepX) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
    ctx.stroke();
  }

  const stepY = 50;
  for (let y = h - stepY; y > 0; y -= stepY) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }
  ctx.restore();
}

function drawFrame(elapsedSeconds, multiplier, crashed) {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;

  ctx.save();
  ctx.clearRect(0, 0, w, h);

  if (screenShakeTimer > 0) {
    screenShakeTimer -= 16;
    const dx = (Math.random() - 0.5) * 8;
    const dy = (Math.random() - 0.5) * 8;
    ctx.translate(dx, dy);
  }

  drawBackgroundGrid(w, h, elapsedSeconds, multiplier);

  const padLeft = 40, padBottom = 30, padTop = 35, padRight = 45;
  const plotW = w - padLeft - padRight;
  const plotH = h - padBottom - padTop;

  const maxT = Math.max(elapsedSeconds * 1.15, 3);
  const maxM = Math.max(multiplier * 1.25, 2);

  const points = [];
  const steps = 45;
  for (let i = 0; i <= steps; i++) {
    const t = (elapsedSeconds * i) / steps;
    const m = Math.exp(Math.log(multiplier) * (i / steps));
    const x = padLeft + (t / maxT) * plotW;
    const y = h - padBottom - ((m - 1) / (maxM - 1)) * plotH;
    points.push([x, y]);
  }

  // Draw gradient fill under flight path
  const grad = ctx.createLinearGradient(0, padTop, 0, h - padBottom);
  if (crashed) {
    grad.addColorStop(0, "rgba(239, 68, 68, 0.35)");
    grad.addColorStop(1, "rgba(239, 68, 68, 0.0)");
  } else {
    grad.addColorStop(0, "rgba(255, 42, 95, 0.32)");
    grad.addColorStop(0.6, "rgba(251, 191, 36, 0.12)");
    grad.addColorStop(1, "rgba(16, 185, 129, 0.0)");
  }

  ctx.beginPath();
  ctx.moveTo(padLeft, h - padBottom);
  points.forEach(([px, py]) => ctx.lineTo(px, py));
  ctx.lineTo(points[points.length - 1][0], h - padBottom);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // Draw Glowing Curve Line
  ctx.save();
  ctx.beginPath();
  points.forEach(([px, py], idx) => (idx === 0 ? ctx.moveTo(px, py) : ctx.lineTo(px, py)));
  ctx.strokeStyle = crashed ? "#ef4444" : "#ff2a5f";
  ctx.lineWidth = 3.5;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = crashed ? "rgba(239, 68, 68, 0.8)" : "rgba(255, 42, 95, 0.8)";
  ctx.shadowBlur = 12;
  ctx.stroke();
  ctx.restore();

  // Draw Axes Ticks
  ctx.save();
  ctx.fillStyle = "rgba(255, 255, 255, 0.4)";
  ctx.font = "10px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("0s", padLeft, h - 10);
  ctx.fillText(`${(elapsedSeconds / 2).toFixed(1)}s`, padLeft + plotW / 2, h - 10);
  ctx.fillText(`${elapsedSeconds.toFixed(1)}s`, padLeft + plotW, h - 10);
  ctx.restore();

  const leading = points[points.length - 1];

  if (!crashed) {
    drawPlane(leading[0], leading[1], points);
    spawnExhaustParticles(leading[0], leading[1], getAngle(points));
  }

  updateAndDrawParticles();

  ctx.restore();
}

function getAngle(points) {
  const p1 = points[points.length - 1];
  const p2 = points[Math.max(0, points.length - 4)];
  return Math.atan2(p1[1] - p2[1], p1[0] - p2[0]);
}

function drawPlane(x, y, points) {
  const angle = getAngle(points);

  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.scale(1.2, 1.2);

  // Afterburner Flame
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(-12, 0);
  ctx.lineTo(-24 - Math.random() * 6, -4);
  ctx.lineTo(-20, 0);
  ctx.lineTo(-24 - Math.random() * 6, 4);
  ctx.closePath();
  ctx.fillStyle = Math.random() > 0.5 ? "#fbbf24" : "#ef4444";
  ctx.shadowColor = "#fbbf24";
  ctx.shadowBlur = 8;
  ctx.fill();
  ctx.restore();

  // Supersonic Jet Body
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "rgba(255, 255, 255, 0.5)";
  ctx.shadowBlur = 6;
  ctx.beginPath();
  ctx.moveTo(18, 0);       // Nose tip
  ctx.lineTo(-6, -6);      // Wing tip left
  ctx.lineTo(-12, -4);     // Tail left
  ctx.lineTo(-16, -10);    // Tail fin left
  ctx.lineTo(-12, 0);      // Engine back
  ctx.lineTo(-16, 10);     // Tail fin right
  ctx.lineTo(-12, 4);      // Tail right
  ctx.lineTo(-6, 6);       // Wing tip right
  ctx.closePath();
  ctx.fill();

  // Cockpit Canopy
  ctx.fillStyle = "#ff2a5f";
  ctx.beginPath();
  ctx.ellipse(4, 0, 5, 2.5, 0, 0, Math.PI * 2);
  ctx.fill();

  ctx.restore();
}

// ---------------------------------------------------------------------------
// State Management & Dual Bet Controllers
// ---------------------------------------------------------------------------
let phase = "waiting";       // "waiting" | "running" | "crashed"
let liveMultiplier = 1.0;
let liveElapsed = 0;
let currentRoundId = null;

// Bet slot 1 & 2 states
const betsState = {
  1: { myBet: null, autoCashout: null, autoBet: false, stake: 10 },
  2: { myBet: null, autoCashout: null, autoBet: false, stake: 10 },
};

// DOM Refs
const multiplierEl = document.getElementById("multiplier-value");
const phaseEl = document.getElementById("phase-label");
const waitingProgressFill = document.getElementById("waiting-progress-fill");
const waitingProgressBar = document.getElementById("waiting-progress-bar");
const crashBanner = document.getElementById("crash-banner");
const crashValueEl = document.getElementById("crash-value");
const historyStrip = document.getElementById("history-strip");
const verifyBtn = document.getElementById("verify-btn");
const verifyModal = document.getElementById("verify-modal");
const verifyFields = document.getElementById("verify-fields");
const closeVerifyBtn = document.getElementById("close-verify");
const soundToggleBtn = document.getElementById("sound-toggle-btn");
const backBtn = document.getElementById("back-btn");

backBtn.addEventListener("click", () => { window.location.href = "/app"; });
soundToggleBtn.addEventListener("click", () => sound.toggle());

function setStatus(slot, text, isError = false) {
  const line = document.getElementById(`status-line-${slot}`);
  if (line) {
    line.textContent = text;
    line.style.color = isError ? "var(--av-red)" : "var(--av-muted)";
  }
}

function renderHistory(history) {
  historyStrip.innerHTML = "";
  history.forEach((v) => {
    const chip = document.createElement("span");
    const multClass = v >= 10 ? "high" : v >= 2 ? "med" : "low";
    chip.className = `history-chip ${multClass}`;
    chip.textContent = `${v.toFixed(2)}x`;
    chip.title = "Click to verify round";
    chip.addEventListener("click", () => openVerifyModal());
    historyStrip.appendChild(chip);
  });
}

function renderPhase() {
  crashBanner.classList.toggle("hidden", phase !== "crashed");
  waitingProgressBar.classList.toggle("hidden", phase !== "waiting");

  if (phase === "waiting") {
    phaseEl.textContent = "WAITING FOR NEXT ROUND";
  } else if (phase === "running") {
    phaseEl.textContent = "ROUND IN PROGRESS";
  } else {
    phaseEl.textContent = "FLEW AWAY!";
  }

  [1, 2].forEach((slot) => {
    const btn = document.getElementById(`action-btn-${slot}`);
    const activeDot = document.getElementById(`slot${slot}-active-dot`);
    const st = betsState[slot];

    const canBet = phase === "waiting" && !st.myBet;
    const canCancel = phase === "waiting" && !!st.myBet;
    const canCashout = phase === "running" && !!st.myBet;

    activeDot.classList.toggle("hidden", !st.myBet);

    btn.className = "action-btn";
    if (canCashout) {
      btn.classList.add("cashout-btn-state");
      btn.disabled = false;
      const expectedPayout = Math.floor(st.myBet.stake * liveMultiplier);
      btn.textContent = `CASH OUT  ${expectedPayout} ETB`;
    } else if (canCancel) {
      btn.classList.add("cancel-btn-state");
      btn.disabled = false;
      btn.textContent = "CANCEL BET";
    } else if (canBet) {
      btn.classList.add("bet-btn-state");
      btn.disabled = false;
      btn.textContent = "PLACE BET";
    } else {
      btn.disabled = true;
      btn.classList.add("bet-btn-state");
      btn.textContent = phase === "running" ? "IN FLIGHT…" : "WAITING…";
    }
  });
}

function tick(elapsedSeconds, multiplier) {
  liveMultiplier = multiplier;
  liveElapsed = elapsedSeconds;
  multiplierEl.textContent = `${multiplier.toFixed(2)}x`;
  sound.updateEnginePitch(multiplier);
  drawFrame(elapsedSeconds, multiplier, false);
  renderPhase();
}

// ---------------------------------------------------------------------------
// Social Live Bets Stream & Leaderboard
// ---------------------------------------------------------------------------
class SocialBetsManager {
  constructor() {
    this.betsMap = new Map();
    this.currentTab = "all";
    this.bindEvents();
  }

  bindEvents() {
    document.querySelectorAll(".bets-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".bets-tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        this.currentTab = btn.dataset.tab;
        this.render();
      });
    });
  }

  setBets(betsList) {
    this.betsMap.clear();
    betsList.forEach((b) => this.betsMap.set(b.id, b));
    this.render();
  }

  addBet(betData) {
    this.betsMap.set(betData.bet_id || betData.id, {
      id: betData.bet_id || betData.id,
      player_id: betData.player_id,
      player_name: betData.player_name || "Player",
      stake: betData.stake,
      status: "pending",
    });
    this.render();
  }

  updateCashout(data) {
    const bet = this.betsMap.get(data.bet_id);
    if (bet) {
      bet.status = "won";
      bet.cashed_out_at = data.multiplier;
      bet.payout = data.payout;
    }
    this.render();
  }

  render() {
    const tbody = document.getElementById("bets-table-body");
    const countBadge = document.getElementById("all-bets-count");
    if (!tbody) return;

    let items = Array.from(this.betsMap.values());
    countBadge.textContent = items.length;

    if (this.currentTab === "my") {
      items = items.filter((b) => b.player_id === PLAYER_ID);
    } else if (this.currentTab === "top") {
      items = items.filter((b) => b.status === "won").sort((a, b) => (b.cashed_out_at || 0) - (a.cashed_out_at || 0));
    }

    if (items.length === 0) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="4">No bets to display</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map((b) => {
        const isWon = b.status === "won";
        const rowClass = isWon ? "won-row" : "";
        const multText = isWon ? `${Number(b.cashed_out_at).toFixed(2)}x` : "—";
        const payoutText = isWon ? `${b.payout} ETB` : "—";
        return `
          <tr class="${rowClass}">
            <td><b>${escapeHtml(b.player_name || "Player")}</b></td>
            <td class="text-right">${b.stake}</td>
            <td class="text-center">${multText}</td>
            <td class="text-right">${payoutText}</td>
          </tr>
        `;
      })
      .join("");
  }
}
const socialManager = new SocialBetsManager();

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[m]));
}

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------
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
  ws.onclose = () => setTimeout(connectSocket, 1500);
  ws.onerror = () => ws.close();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    switch (msg.type) {
      case "round_waiting":
        phase = "waiting";
        currentRoundId = msg.id;
        liveMultiplier = 1.0;
        multiplierEl.textContent = "1.00x";
        sound.stopEngineHum();

        [1, 2].forEach((slot) => {
          betsState[slot].myBet = null;
          setStatus(slot, "");
        });

        drawFrame(0, 1.0, false);
        renderPhase();
        socialManager.setBets([]);
        triggerAutoBets();
        startWaitingCountdown(msg.betting_window_seconds || 6);
        break;

      case "round_started":
        phase = "running";
        sound.startEngineHum();
        renderPhase();
        break;

      case "tick":
        if (phase !== "running") {
          phase = "running";
          sound.startEngineHum();
        }
        tick(msg.elapsed_seconds, msg.multiplier);
        break;

      case "crashed":
        phase = "crashed";
        sound.playCrashExplosion();
        screenShakeTimer = 350;
        crashValueEl.textContent = `${Number(msg.crash_point).toFixed(2)}x`;
        drawFrame(liveElapsed, msg.crash_point, true);
        spawnExplosionParticles(canvas.clientWidth / 2, canvas.clientHeight / 2);
        renderPhase();

        [1, 2].forEach((slot) => {
          if (betsState[slot].myBet) {
            betsState[slot].myBet = null;
            setStatus(slot, "Round crashed — better luck next flight.", true);
          }
        });
        break;

      case "bet_placed":
        socialManager.addBet(msg);
        break;

      case "cashed_out":
        socialManager.updateCashout(msg);
        if (msg.player_id === PLAYER_ID) {
          [1, 2].forEach((slot) => {
            if (betsState[slot].myBet && (msg.bet_slot === slot || msg.bet_id === betsState[slot].myBet.id)) {
              betsState[slot].myBet = null;
              sound.playCashoutChime();
              setStatus(slot, `Cashed out at ${Number(msg.multiplier).toFixed(2)}x for ${msg.payout} ETB!`);
            }
          });
          renderPhase();
        }
        break;
    }
  };
}

let waitingTimer = null;
function startWaitingCountdown(duration) {
  if (waitingTimer) clearInterval(waitingTimer);
  let left = duration;
  waitingProgressFill.style.width = "100%";

  waitingTimer = setInterval(() => {
    left -= 0.1;
    const pct = Math.max(0, (left / duration) * 100);
    waitingProgressFill.style.width = `${pct}%`;
    if (left <= 0) clearInterval(waitingTimer);
  }, 100);
}

async function triggerAutoBets() {
  [1, 2].forEach(async (slot) => {
    const st = betsState[slot];
    if (st.autoBet && !st.myBet) {
      try {
        await placeBetForSlot(slot);
      } catch (e) {
        console.warn(`Auto bet slot ${slot} failed:`, e);
      }
    }
  });
}

async function refreshState() {
  try {
    const state = await api(`/api/aviator/state?player_id=${PLAYER_ID}`);
    currentRoundId = state.id;
    phase = state.status === "crashed" ? "waiting" : state.status;
    liveMultiplier = state.live_multiplier;
    liveElapsed = state.elapsed_seconds;
    multiplierEl.textContent = `${liveMultiplier.toFixed(2)}x`;
    drawFrame(liveElapsed, liveMultiplier, false);
    renderHistory(state.history || []);
    socialManager.setBets(state.round_bets || []);

    if (state.my_active_bets) {
      state.my_active_bets.forEach((b) => {
        if (b.bet_slot && betsState[b.bet_slot]) {
          betsState[b.bet_slot].myBet = b;
        }
      });
    }

    renderPhase();
  } catch (e) {
    setStatus(1, e.message, true);
  }
}

// ---------------------------------------------------------------------------
// Actions & Controls
// ---------------------------------------------------------------------------
function bindPanelControls(slot) {
  const panel = document.getElementById(`bet-panel-${slot}`);
  const stakeInput = document.getElementById(`stake-input-${slot}`);
  const autoInput = document.getElementById(`autocashout-input-${slot}`);
  const autoCashoutToggle = document.getElementById(`auto-cashout-toggle-${slot}`);
  const autoBetToggle = document.getElementById(`auto-bet-toggle-${slot}`);
  const actionBtn = document.getElementById(`action-btn-${slot}`);

  // Steppers
  panel.querySelectorAll(".step-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const delta = Number(btn.dataset.step);
      stakeInput.value = Math.max(1, Number(stakeInput.value || 0) + delta);
      betsState[slot].stake = Number(stakeInput.value);
    });
  });

  // Presets
  panel.querySelectorAll(".preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.val) {
        stakeInput.value = Number(stakeInput.value || 0) + Number(btn.dataset.val);
      } else if (btn.dataset.mult) {
        stakeInput.value = Math.max(1, Number(stakeInput.value || 0) * Number(btn.dataset.mult));
      }
      betsState[slot].stake = Number(stakeInput.value);
    });
  });

  // Toggles
  autoCashoutToggle.addEventListener("change", () => {
    betsState[slot].autoCashout = autoCashoutToggle.checked ? Number(autoInput.value || 2.0) : null;
  });
  autoInput.addEventListener("input", () => {
    if (autoCashoutToggle.checked) {
      betsState[slot].autoCashout = autoInput.value ? Number(autoInput.value) : null;
    }
  });
  autoBetToggle.addEventListener("change", () => {
    betsState[slot].autoBet = autoBetToggle.checked;
  });

  // Primary Action
  actionBtn.addEventListener("click", async () => {
    actionBtn.disabled = true;
    try {
      if (betsState[slot].myBet) {
        if (phase === "running") {
          // Cashout
          const result = await api("/api/aviator/cashout", {
            method: "POST",
            body: JSON.stringify({ player_id: PLAYER_ID, bet_slot: slot, bet_id: betsState[slot].myBet.id }),
          });
          betsState[slot].myBet = null;
          sound.playCashoutChime();
          setStatus(slot, `Cashed out at ${Number(result.cashed_out_at).toFixed(2)}x for ${result.payout} ETB!`);
        }
      } else {
        await placeBetForSlot(slot);
      }
    } catch (e) {
      setStatus(slot, e.message, true);
    } finally {
      renderPhase();
    }
  });
}

async function placeBetForSlot(slot) {
  const stakeInput = document.getElementById(`stake-input-${slot}`);
  const autoInput = document.getElementById(`autocashout-input-${slot}`);
  const autoCashoutToggle = document.getElementById(`auto-cashout-toggle-${slot}`);

  const stake = Number(stakeInput.value);
  const autoCashout = autoCashoutToggle.checked && autoInput.value ? Number(autoInput.value) : null;

  const result = await api("/api/aviator/bet", {
    method: "POST",
    body: JSON.stringify({
      player_id: PLAYER_ID,
      stake,
      auto_cashout_at: autoCashout,
      bet_slot: slot,
    }),
  });

  betsState[slot].myBet = result;
  setStatus(slot, `Bet placed: ${stake} ETB for Slot ${slot}!`);
  renderPhase();
}

// Panel Tabs Switcher
document.querySelectorAll(".panel-switch-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const slot = btn.dataset.slot;
    document.querySelectorAll(".panel-switch-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".bet-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`bet-panel-${slot}`).classList.add("active");
  });
});

// ---------------------------------------------------------------------------
// Provably Fair Modal
// ---------------------------------------------------------------------------
function openVerifyModal() {
  verifyModal.classList.remove("hidden");
  verifyFields.innerHTML = "<p>Loading round commitment data…</p>";
  api("/api/aviator/state")
    .then((state) => {
      if (state.status !== "crashed") {
        verifyFields.innerHTML = "<p>The current flight is still in progress — check back once it crashes to verify.</p>";
        return;
      }
      return api(`/api/aviator/round/${state.id}/verify`);
    })
    .then((data) => {
      if (!data) return;
      verifyFields.innerHTML = `
        <div><b>Round ID</b>${data.round_id}</div>
        <div><b>Crash Multiplier</b>${data.crash_point}x</div>
        <div><b>Server Seed (Revealed)</b>${data.server_seed}</div>
        <div><b>Commitment Hash (SHA256)</b>${data.server_seed_hash}</div>
      `;
    })
    .catch((e) => {
      verifyFields.innerHTML = `<p>${e.message}</p>`;
    });
}

verifyBtn.addEventListener("click", openVerifyModal);
closeVerifyBtn.addEventListener("click", () => verifyModal.classList.add("hidden"));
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
// Main Initialization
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

  [1, 2].forEach((slot) => {
    const input = document.getElementById(`stake-input-${slot}`);
    if (res.min_bet) input.min = res.min_bet;
    if (res.max_bet) input.max = res.max_bet;
    bindPanelControls(slot);
  });

  showView("game-view");
  requestAnimationFrame(resizeCanvas);
  connectSocket();
}

main();
