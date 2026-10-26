// Aviator - Official Dual Bet Engine
// Built for Safric Bingo / Telegram Mini App

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

window.addEventListener("error", (e) => {
  console.error("Aviator error:", e.error || e.message);
  setStatus(1, `Error: ${e.message || "Something went wrong"}`, true);
});
window.addEventListener("unhandledrejection", (e) => {
  console.error("Aviator unhandled rejection:", e.reason);
  setStatus(1, `Error: ${e.reason?.message || "Something went wrong"}`, true);
});

const API = "";
let socket = null;
let socketReconnectTimer = null;
let socketReconnectAttempt = 0;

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

function updateUserBalance(amount) {
  const el = document.getElementById("user-balance-val");
  if (el && amount !== undefined && amount !== null) {
    el.textContent = Number(amount).toFixed(2);
  }
}

// ---------------------------------------------------------------------------
// Audio Synthesizer (Web Audio API)
// ---------------------------------------------------------------------------
class SoundEngine {
  constructor() {
    this.muted = localStorage.getItem("aviator_muted") === "true";
    this.lobbyAudio = new Audio("/static/audio/aviator/main-lobby.m4a");
    this.lobbyAudio.loop = true;
    this.lobbyAudio.autoplay = true;
    this.lobbyAudio.playsInline = true;

    this.flewAwayAudio = new Audio("/static/audio/aviator/flew-away.mp3");
    this.flewAwayAudio.playsInline = true;

    this.applyMuteState();
    this.updateIcon();
    this.bindAutoplayUnlock();
    this.tryPlayLobby();
  }

  bindAutoplayUnlock() {
    const unlock = () => {
      this.tryPlayLobby();
    };
    ["pointerdown", "touchstart", "touchend", "click", "keydown", "focus"].forEach((evt) => {
      window.addEventListener(evt, unlock, { passive: true });
      document.addEventListener(evt, unlock, { passive: true });
    });
  }

  tryPlayLobby() {
    if (!this.muted && this.lobbyAudio.paused) {
      this.lobbyAudio.play().catch(() => {});
    }
  }

  init() {
    this.tryPlayLobby();
  }

  startMainLobby() {
    this.tryPlayLobby();
  }

  applyMuteState() {
    this.lobbyAudio.muted = this.muted;
    this.flewAwayAudio.muted = this.muted;
  }

  toggle() {
    this.muted = !this.muted;
    localStorage.setItem("aviator_muted", this.muted);
    this.applyMuteState();
    this.updateIcon();
    if (this.muted) {
      this.lobbyAudio.pause();
      this.flewAwayAudio.pause();
    } else {
      this.tryPlayLobby();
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
    this.tryPlayLobby();
  }

  updateEnginePitch(multiplier) {
    this.tryPlayLobby();
  }

  stopEngineHum() {
    this.tryPlayLobby();
  }

  playCashoutChime() {
    if (this.muted) return;
    try {
      const chimeCtx = new (window.AudioContext || window.webkitAudioContext)();
      const now = chimeCtx.currentTime;
      const notes = [523.25, 659.25, 783.99, 1046.50];
      notes.forEach((freq, idx) => {
        const osc = chimeCtx.createOscillator();
        const gain = chimeCtx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(freq, now + idx * 0.06);

        gain.gain.setValueAtTime(0, now + idx * 0.06);
        gain.gain.linearRampToValueAtTime(0.48, now + idx * 0.06 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.06 + 0.40);

        osc.connect(gain);
        gain.connect(chimeCtx.destination);

        osc.start(now + idx * 0.06);
        osc.stop(now + idx * 0.06 + 0.45);
      });
    } catch (e) {}
  }

  playFlyAwayPew() {
    if (this.muted) return;
    try {
      this.flewAwayAudio.currentTime = 0;
      this.flewAwayAudio.play().catch(() => {});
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

let isFlyAwayAnim = false;
let flyAwayProgress = 0;
let flyAwayStartTime = 0;

function resizeCanvas() {
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
window.addEventListener("resize", resizeCanvas);

function spawnExhaustParticles(x, y, angle, isTurbo = false) {
  const count = isTurbo ? 6 : 2;
  for (let i = 0; i < count; i++) {
    const speed = (isTurbo ? 3.5 : 1.5) + Math.random() * 3;
    const spread = angle + (Math.random() - 0.5) * (isTurbo ? 0.9 : 0.6) + Math.PI;
    particles.push({
      x: x + (Math.random() - 0.5) * 4,
      y: y + (Math.random() - 0.5) * 4,
      vx: Math.cos(spread) * speed,
      vy: Math.sin(spread) * speed,
      size: (isTurbo ? 5 : 3) + Math.random() * 4,
      alpha: 0.95,
      color: Math.random() > 0.4 ? "255, 68, 68" : "255, 187, 0",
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
  ctx.strokeStyle = "rgba(255, 255, 255, 0.16)";
  ctx.lineWidth = 1;

  const padLeft = 45, padBottom = 30, padTop = 35, padRight = 45;
  const plotW = w - padLeft - padRight;
  const plotH = h - padBottom - padTop;

  const stepX = 70;
  const offsetX = (elapsed * 45) % stepX;
  for (let x = w - padRight - offsetX; x >= padLeft; x -= stepX) {
    ctx.beginPath();
    ctx.setLineDash([4, 4]);
    ctx.moveTo(x, padTop);
    ctx.lineTo(x, h - padBottom);
    ctx.stroke();
  }

  const stepY = 55;
  for (let y = h - padBottom; y >= padTop; y -= stepY) {
    ctx.beginPath();
    ctx.setLineDash([4, 4]);
    ctx.moveTo(padLeft, y);
    ctx.lineTo(w - padRight, y);
    ctx.stroke();
  }

  ctx.setLineDash([]);
  ctx.fillStyle = "rgba(255, 255, 255, 0.75)";
  ctx.font = "bold 11px sans-serif";

  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const maxM = Math.max(multiplier * 1.25, 2);
  const yTicks = [1.0, (maxM + 1.0) / 2, maxM];
  yTicks.forEach((mVal) => {
    const yPos = h - padBottom - ((mVal - 1) / (maxM - 1)) * plotH;
    ctx.fillText(`${mVal.toFixed(1)}x`, padLeft - 8, yPos);
  });

  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const maxT = Math.max(elapsed * 1.15, 3);
  ctx.fillText("0s", padLeft, h - padBottom + 8);
  ctx.fillText(`${(elapsed / 2).toFixed(1)}s`, padLeft + plotW / 2, h - padBottom + 8);
  ctx.fillText(`${elapsed.toFixed(1)}s`, padLeft + plotW, h - padBottom + 8);

  ctx.restore();
}

function drawFrame(elapsedSeconds, multiplier, crashed) {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;

  ctx.save();
  ctx.clearRect(0, 0, w, h);

  if (screenShakeTimer > 0) {
    screenShakeTimer -= 16;
    const dx = (Math.random() - 0.5) * 10;
    const dy = (Math.random() - 0.5) * 10;
    ctx.translate(dx, dy);
  }

  drawBackgroundGrid(w, h, elapsedSeconds, multiplier);

  const padLeft = 45, padBottom = 30, padTop = 35, padRight = 45;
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

  const grad = ctx.createLinearGradient(0, padTop, 0, h - padBottom);
  if (crashed && !isFlyAwayAnim) {
    grad.addColorStop(0, "rgba(239, 68, 68, 0.35)");
    grad.addColorStop(1, "rgba(239, 68, 68, 0.0)");
  } else {
    grad.addColorStop(0, "rgba(255, 42, 95, 0.35)");
    grad.addColorStop(0.6, "rgba(251, 191, 36, 0.15)");
    grad.addColorStop(1, "rgba(16, 185, 129, 0.0)");
  }

  ctx.beginPath();
  ctx.moveTo(padLeft, h - padBottom);
  points.forEach(([px, py]) => ctx.lineTo(px, py));
  ctx.lineTo(points[points.length - 1][0], h - padBottom);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  ctx.save();
  ctx.beginPath();
  points.forEach(([px, py], idx) => (idx === 0 ? ctx.moveTo(px, py) : ctx.lineTo(px, py)));
  ctx.strokeStyle = (crashed && !isFlyAwayAnim) ? "#ef4444" : "#ff2a5f";
  ctx.lineWidth = 3.8;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = (crashed && !isFlyAwayAnim) ? "rgba(239, 68, 68, 0.8)" : "rgba(255, 42, 95, 0.85)";
  ctx.shadowBlur = 14;
  ctx.stroke();
  ctx.restore();

  const leading = points[points.length - 1];

  if (isFlyAwayAnim) {
    if (!flyAwayStartTime) flyAwayStartTime = performance.now();
    const flyAwayElapsed = (performance.now() - flyAwayStartTime) / 1000;
    const AUDIO_DURATION = 1.63;
    flyAwayProgress = Math.min(1.0, flyAwayElapsed / AUDIO_DURATION);

    const escX = leading[0] + flyAwayProgress * (w * 0.85 + 60);
    const escY = leading[1] - flyAwayProgress * (h * 0.75 + 60);
    const escAngle = -Math.PI / 6;

    if (flyAwayProgress < 1.0 && escX < w + 60 && escY > -60) {
      drawPlane(escX, escY, points, escAngle, true);
      spawnExhaustParticles(escX, escY, escAngle, true);
    } else {
      isFlyAwayAnim = false;
      crashBanner.classList.remove("hidden");
      screenShakeTimer = 350;
    }
  } else if (!crashed) {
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

function drawPlane(x, y, points, overrideAngle = null, isTurbo = false) {
  const angle = overrideAngle !== null ? overrideAngle : getAngle(points);

  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.scale(isTurbo ? 1.5 : 1.2, isTurbo ? 1.5 : 1.2);

  ctx.save();
  ctx.beginPath();
  ctx.moveTo(-12, 0);
  ctx.lineTo(-24 - (isTurbo ? 15 : 0) - Math.random() * 8, -5);
  ctx.lineTo(-20, 0);
  ctx.lineTo(-24 - (isTurbo ? 15 : 0) - Math.random() * 8, 5);
  ctx.closePath();
  ctx.fillStyle = Math.random() > 0.5 ? "#fbbf24" : "#ef4444";
  ctx.shadowColor = "#fbbf24";
  ctx.shadowBlur = isTurbo ? 16 : 8;
  ctx.fill();
  ctx.restore();

  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "rgba(255, 255, 255, 0.6)";
  ctx.shadowBlur = 8;
  ctx.beginPath();
  ctx.moveTo(18, 0);
  ctx.lineTo(-6, -6);
  ctx.lineTo(-12, -4);
  ctx.lineTo(-16, -10);
  ctx.lineTo(-12, 0);
  ctx.lineTo(-16, 10);
  ctx.lineTo(-12, 4);
  ctx.lineTo(-6, 6);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = "#ff2a5f";
  ctx.beginPath();
  ctx.ellipse(4, 0, 5, 2.5, 0, 0, Math.PI * 2);
  ctx.fill();

  ctx.restore();
}

// ---------------------------------------------------------------------------
// State Management & Independent Dual Bet Controllers
// ---------------------------------------------------------------------------
let phase = "waiting";       // "waiting" | "running" | "crashed"
let liveMultiplier = 1.0;
let liveElapsed = 0;
let runStartTime = 0;
let growthRate = 0.15;
let currentRoundId = null;

// Bet Slot 1 State
let myBet1 = null;
let autoCashoutVal1 = null;
let autoBetEnabled1 = false;

// Bet Slot 2 State
let myBet2 = null;
let autoCashoutVal2 = null;
let autoBetEnabled2 = false;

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

let currentUserBalance = 0;

function updateUserBalance(amount) {
  if (amount !== undefined && amount !== null) {
    currentUserBalance = Number(amount);
    const el = document.getElementById("user-balance-val");
    if (el) {
      el.textContent = currentUserBalance.toFixed(2);
    }
  }
}

function renderPanel(slot) {
  const btn = document.getElementById(`action-btn-${slot}`);
  const amountEl = document.getElementById(`action-amount-${slot}`);
  const stakeInput = document.getElementById(`stake-input-${slot}`);
  const myBet = slot === 1 ? myBet1 : myBet2;

  const currentStake = Number(stakeInput?.value || 10);
  const stakeVal = currentStake.toFixed(2);

  if (!btn || !amountEl) return;
  btn.className = "aviator-bet-btn";

  if (phase === "waiting") {
    if (myBet) {
      btn.classList.add("btn-red");
      btn.disabled = false;
      btn.querySelector(".btn-primary-text").textContent = "Cancel";
      amountEl.textContent = `${Number(myBet.stake).toFixed(2)} ETB`;
    } else {
      btn.classList.add("btn-green");
      const canAfford = currentUserBalance >= currentStake && currentStake > 0;
      btn.disabled = !canAfford;
      if (!canAfford) {
        btn.querySelector(".btn-primary-text").textContent = "NO BALANCE";
      } else {
        btn.querySelector(".btn-primary-text").textContent = "Bet";
      }
      amountEl.textContent = `${stakeVal} ETB`;
    }
  } else if (phase === "running") {
    if (myBet) {
      btn.classList.add("btn-gold");
      btn.disabled = false;
      const payout = (myBet.stake * liveMultiplier).toFixed(2);
      btn.querySelector(".btn-primary-text").textContent = "Cash Out";
      amountEl.textContent = `${payout} ETB`;
    } else {
      btn.classList.add("btn-green");
      btn.disabled = true;
      btn.querySelector(".btn-primary-text").textContent = "Bet";
      amountEl.textContent = `${stakeVal} ETB`;
    }
  } else {
    btn.classList.add("btn-green");
    btn.disabled = true;
    btn.querySelector(".btn-primary-text").textContent = "Bet";
    amountEl.textContent = `${stakeVal} ETB`;
  }
}

function renderPhase() {
  waitingProgressBar.classList.toggle("hidden", phase !== "waiting");

  if (phase === "waiting") {
    phaseEl.textContent = "WAITING FOR NEXT ROUND";
    crashBanner.classList.add("hidden");
  } else if (phase === "running") {
    phaseEl.textContent = (myBet1 || myBet2) ? "CASH OUT BEFORE IT FLIES AWAY!" : "ROUND IN PROGRESS";
    crashBanner.classList.add("hidden");
  } else {
    phaseEl.textContent = "FLEW AWAY!";
  }

  renderPanel(1);
  renderPanel(2);
}

// Continuous 60fps RequestAnimationFrame Loop
function animationLoop() {
  if (phase === "running") {
    const now = performance.now();
    if (!runStartTime) runStartTime = now - (liveElapsed * 1000);
    liveElapsed = Math.max(0, (now - runStartTime) / 1000);
    liveMultiplier = Math.exp(growthRate * liveElapsed);
    multiplierEl.textContent = `${liveMultiplier.toFixed(2)}x`;
    sound.updateEnginePitch(liveMultiplier);
    drawFrame(liveElapsed, liveMultiplier, false);

    // Update simulated dummy player cashouts live
    socialManager.updateDummyCashouts(liveMultiplier);

    // Auto cashout checks for Slot 1 and Slot 2
    checkAutoCashout(1, myBet1, autoCashoutVal1);
    checkAutoCashout(2, myBet2, autoCashoutVal2);

    renderPhase();
  } else if (phase === "crashed" && isFlyAwayAnim) {
    drawFrame(liveElapsed, liveMultiplier, true);
  }
  requestAnimationFrame(animationLoop);
}
requestAnimationFrame(animationLoop);

async function checkAutoCashout(slot, bet, targetMult) {
  if (bet && targetMult && liveMultiplier >= targetMult && phase === "running") {
    try {
      const res = await api("/api/aviator/cashout", {
        method: "POST",
        body: JSON.stringify({ player_id: PLAYER_ID, bet_slot: slot, bet_id: bet.id }),
      });
      if (slot === 1) myBet1 = null; else myBet2 = null;
      if (res.user_balance !== undefined) updateUserBalance(res.user_balance);
      sound.playCashoutChime();
      showCashoutBanner(res.cashed_out_at, res.payout, true);
      setStatus(slot, `Auto cashed out at ${Number(res.cashed_out_at).toFixed(2)}x for ${res.payout} ETB!`);
      renderPhase();
    } catch (e) {}
  }
}

// ---------------------------------------------------------------------------
// Social Live Bets Stream & DB Leaderboard Tabs
// ---------------------------------------------------------------------------
const FIRST_NAMES = [
  "Abebe", "Tigist", "Dawit", "Bethlehem", "Solomon", "Helen", "Kassahun", "Yonas",
  "Saba", "Fikru", "Genet", "Ermias", "Mulugeta", "Tsion", "Henok", "Liya", "Natan",
  "Rahel", "Biniyam", "Selam", "Tadesse", "Meskerem", "Tewodros", "Hana", "Kidist",
  "Berhanu", "Fitsum", "Almaz", "Yared", "Hiwot", "Amanuel", "Eden", "Kaleb", "Marta",
  "Tariku", "Winta", "Samuel", "Ruth", "Girma", "Beti", "Eyob", "Zenebe", "Yohannes",
  "Sifan", "Tamirat", "Kalkidan", "Nebiyu", "Samrawit", "Aster", "Melaku", "Workneh"
];

const LAST_INITIALS = ["A.", "B.", "D.", "E.", "F.", "G.", "H.", "K.", "L.", "M.", "N.", "P.", "R.", "S.", "T.", "W.", "Y.", "Z."];

function getRandomPlayerName() {
  const f = FIRST_NAMES[Math.floor(Math.random() * FIRST_NAMES.length)];
  const l = LAST_INITIALS[Math.floor(Math.random() * LAST_INITIALS.length)];
  return `${f} ${l}`;
}

class SocialBetsManager {
  constructor() {
    this.betsMap = new Map();
    this.dummyBets = [];
    this.myBets = [];
    this.topWins = [];
    this.currentTab = "all";
    this.simulatedPlayerCount = Math.floor(Math.random() * 1200) + 1100;
    this.bindEvents();
    this.generateDummyBets();
  }

  generateDummyBets() {
    this.dummyBets = [];
    this.simulatedPlayerCount = Math.floor(Math.random() * 1400) + 1050;
    const stakes = [10, 20, 25, 50, 100, 150, 200, 250, 300, 500, 1000];
    const count = Math.floor(Math.random() * 35) + 35;
    const usedNames = new Set();

    for (let i = 0; i < count; i++) {
      let name = getRandomPlayerName();
      while (usedNames.has(name) && usedNames.size < FIRST_NAMES.length * LAST_INITIALS.length) {
        name = getRandomPlayerName();
      }
      usedNames.add(name);

      const stake = stakes[Math.floor(Math.random() * stakes.length)];
      const targetMult = parseFloat((1.08 + Math.random() * 26.5).toFixed(2));
      this.dummyBets.push({
        id: `dummy_${i}_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
        player_name: name,
        stake: stake,
        target_mult: targetMult,
        status: "pending",
        cashed_out_at: null,
        payout: 0,
      });
    }
  }

  updateDummyCashouts(currentMult) {
    let updated = false;
    this.dummyBets.forEach((b) => {
      if (b.status === "pending" && currentMult >= b.target_mult) {
        b.status = "won";
        b.cashed_out_at = b.target_mult;
        b.payout = Math.floor(b.stake * b.target_mult);
        updated = true;
      }
    });
    if (updated && this.currentTab === "all") {
      this.render();
    }
  }

  markDummyCrashed() {
    this.dummyBets.forEach((b) => {
      if (b.status === "pending") {
        b.status = "lost";
      }
    });
    this.render();
  }

  bindEvents() {
    document.querySelectorAll(".bets-tab-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        document.querySelectorAll(".bets-tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        this.currentTab = btn.dataset.tab;
        if (this.currentTab === "my") {
          await this.loadMyBets();
        } else if (this.currentTab === "top") {
          await this.loadTopWins();
        }
        this.render();
      });
    });
  }

  setBets(betsList) {
    this.betsMap.clear();
    betsList.forEach((b) => this.betsMap.set(b.id, b));
    this.render();
  }

  setMyBets(betsList) {
    this.myBets = betsList || [];
    if (this.currentTab === "my") this.render();
  }

  setTopWins(winsList) {
    this.topWins = winsList || [];
    if (this.currentTab === "top") this.render();
  }

  async loadMyBets() {
    try {
      const res = await api(`/api/aviator/my-bets?player_id=${PLAYER_ID}`);
      this.myBets = res.bets || [];
    } catch (e) {}
  }

  async loadTopWins() {
    try {
      const res = await api("/api/aviator/top-wins");
      this.topWins = res.top_wins || [];
    } catch (e) {}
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
    const countBadge = document.getElementById("all-bets-count-summary");
    const totalWinBadge = document.getElementById("total-win-summary");
    if (!tbody) return;

    let items = [];

    if (this.currentTab === "all") {
      const realBets = Array.from(this.betsMap.values());
      items = [...realBets, ...this.dummyBets];
      const activeCount = items.filter(b => b.status === "pending").length + (this.simulatedPlayerCount - items.length);
      countBadge.textContent = `${Math.max(12, activeCount)} / ${this.simulatedPlayerCount} Bets`;
      const totalPayout = items.filter(b => b.status === "won").reduce((sum, b) => sum + Number(b.payout || 0), 0);
      totalWinBadge.textContent = `${totalPayout.toFixed(2)} ETB`;
    } else if (this.currentTab === "my") {
      items = this.myBets;
      countBadge.textContent = `${items.length} My Bets`;
      const totalPayout = items.filter(b => b.status === "won").reduce((sum, b) => sum + Number(b.payout || 0), 0);
      totalWinBadge.textContent = `${totalPayout.toFixed(2)} ETB`;
    } else if (this.currentTab === "top") {
      items = this.topWins;
      countBadge.textContent = `Top ${items.length}`;
      const totalPayout = items.reduce((sum, b) => sum + Number(b.payout || 0), 0);
      totalWinBadge.textContent = `${totalPayout.toFixed(2)} ETB`;
    }

    if (!items || items.length === 0) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="4">No bets to display</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map((b) => {
        const isWon = b.status === "won";
        const rowClass = isWon ? "won-row" : "";
        const multText = isWon ? `${Number(b.cashed_out_at).toFixed(2)}x` : (b.status === "lost" ? "Crashed" : "—");
        const payoutText = isWon ? `${Number(b.payout).toFixed(2)} ETB` : "—";
        return `
          <tr class="${rowClass}">
            <td><b>${escapeHtml(b.player_name || "Player")}</b></td>
            <td class="text-right">${Number(b.stake).toFixed(2)}</td>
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

let cashoutBannerTimer = null;
function showCashoutBanner(mult, payout) {
  const banner = document.getElementById("cashout-banner");
  const multEl = document.getElementById("cashout-banner-mult");
  const payoutEl = document.getElementById("cashout-banner-payout");
  if (!banner || !multEl || !payoutEl) return;

  if (cashoutBannerTimer) clearTimeout(cashoutBannerTimer);

  multEl.textContent = `${Number(mult).toFixed(2)}x`;
  payoutEl.textContent = `${Number(payout).toFixed(2)} ETB`;

  banner.classList.remove("hidden");

  cashoutBannerTimer = setTimeout(() => {
    banner.classList.add("hidden");
  }, 2500);
}

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------
function connectSocket() {
  clearTimeout(socketReconnectTimer);
  socketReconnectTimer = null;
  socket?.close();
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws/aviator`);
  socket = ws;

  ws.onopen = () => {
    socketReconnectAttempt = 0;
    // LISTEN/NOTIFY is not durable. Rehydrate all round and bet state after
    // every reconnect instead of assuming no events were missed.
    refreshState();
  };
  ws.onclose = () => {
    if (socket !== ws) return;
    const delay = Math.min(30000, 1000 * (2 ** socketReconnectAttempt));
    socketReconnectAttempt = Math.min(socketReconnectAttempt + 1, 5);
    socketReconnectTimer = setTimeout(() => {
      socketReconnectTimer = null;
      connectSocket();
    }, delay);
  };
  ws.onerror = () => ws.close();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    switch (msg.type) {
      case "round_waiting":
        phase = "waiting";
        isFlyAwayAnim = false;
        flyAwayStartTime = 0;
        currentRoundId = msg.id;
        liveMultiplier = 1.0;
        liveElapsed = 0;
        runStartTime = 0;
        multiplierEl.textContent = "1.00x";
        sound.stopEngineHum();
        myBet1 = null;
        myBet2 = null;
        setStatus(1, "");
        setStatus(2, "");

        drawFrame(0, 1.0, false);
        renderPhase();
        socialManager.generateDummyBets();
        socialManager.setBets([]);
        triggerAutoBet(1);
        triggerAutoBet(2);
        startWaitingCountdown(msg.betting_window_seconds || 6);
        break;

      case "round_started":
        phase = "running";
        isFlyAwayAnim = false;
        flyAwayStartTime = 0;
        runStartTime = performance.now();
        sound.startEngineHum();
        renderPhase();
        break;

      case "tick":
        if (phase !== "running") {
          phase = "running";
          isFlyAwayAnim = false;
          flyAwayStartTime = 0;
          sound.startEngineHum();
        }
        liveElapsed = msg.elapsed_seconds;
        runStartTime = performance.now() - (liveElapsed * 1000);
        break;

      case "crashed":
        phase = "crashed";
        isFlyAwayAnim = true;
        flyAwayProgress = 0;
        flyAwayStartTime = performance.now();
        crashValueEl.textContent = `${Number(msg.crash_point).toFixed(2)}x`;
        sound.playFlyAwayPew();
        socialManager.markDummyCrashed();
        renderPhase();

        if (myBet1) {
          myBet1 = null;
          setStatus(1, "Flight crashed.", true);
        }
        if (myBet2) {
          myBet2 = null;
          setStatus(2, "Flight crashed.", true);
        }
        break;

      case "bet_placed":
        socialManager.addBet(msg);
        break;

      case "cashed_out":
        socialManager.updateCashout(msg);
        showCashoutBanner(msg.multiplier, msg.payout);
        if (msg.player_id === PLAYER_ID) {
          const slot = msg.bet_slot || 1;
          if (slot === 1) myBet1 = null; else myBet2 = null;
          sound.playCashoutChime();
          setStatus(slot, `Cashed out at ${Number(msg.multiplier).toFixed(2)}x for ${Number(msg.payout).toFixed(2)} ETB!`);
          renderPhase();
        }
        break;
    }
  };
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  refreshState();
  if (!socket || socket.readyState !== WebSocket.OPEN) connectSocket();
});

// Fallback state poller
setInterval(() => {
  if (phase === "running") {
    api(`/api/aviator/state?player_id=${PLAYER_ID}`).then((st) => {
      if (st.user_balance !== undefined) updateUserBalance(st.user_balance);
      if (st.status === "crashed" && phase === "running") {
        phase = "crashed";
        isFlyAwayAnim = true;
        flyAwayProgress = 0;
        flyAwayStartTime = performance.now();
        crashValueEl.textContent = `${Number(st.crash_point || st.live_multiplier).toFixed(2)}x`;
        sound.playFlyAwayPew();
        renderPhase();
      }
    }).catch(() => {});
  }
}, 2000);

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

async function triggerAutoBet(slot) {
  const enabled = slot === 1 ? autoBetEnabled1 : autoBetEnabled2;
  const myBet = slot === 1 ? myBet1 : myBet2;
  if (enabled && !myBet && phase === "waiting") {
    try {
      await handleAction(slot);
    } catch (e) {
      console.warn(`Auto bet slot ${slot} failed:`, e);
    }
  }
}

async function refreshState() {
  try {
    const state = await api(`/api/aviator/state?player_id=${PLAYER_ID}`);
    currentRoundId = state.id;
    phase = state.status === "crashed" ? "waiting" : state.status;
    liveMultiplier = state.live_multiplier;
    liveElapsed = state.elapsed_seconds;
    if (state.growth_rate) growthRate = state.growth_rate;
    if (state.user_balance !== undefined) updateUserBalance(state.user_balance);

    if (phase === "running") {
      runStartTime = performance.now() - (liveElapsed * 1000);
      sound.startEngineHum();
    } else {
      sound.stopEngineHum();
    }

    multiplierEl.textContent = `${liveMultiplier.toFixed(2)}x`;
    drawFrame(liveElapsed, liveMultiplier, phase === "crashed");
    renderHistory(state.history || []);
    socialManager.setBets(state.round_bets || []);

    if (state.my_recent_bets) socialManager.setMyBets(state.my_recent_bets);
    if (state.top_wins) socialManager.setTopWins(state.top_wins);

    if (state.my_active_bets && state.my_active_bets.length > 0) {
      myBet1 = state.my_active_bets.find(b => b.bet_slot === 1) || null;
      myBet2 = state.my_active_bets.find(b => b.bet_slot === 2) || null;
    }

    renderPhase();
  } catch (e) {
    setStatus(1, e.message, true);
  }
}

// ---------------------------------------------------------------------------
// Controls & Actions for Panel 1 and Panel 2
// ---------------------------------------------------------------------------
function bindPanelControls(slot) {
  const stakeInput = document.getElementById(`stake-input-${slot}`);
  const autoInput = document.getElementById(`autocashout-input-${slot}`);
  const autoCashoutToggle = document.getElementById(`auto-cashout-toggle-${slot}`);
  const autoBetToggle = document.getElementById(`auto-bet-toggle-${slot}`);
  const actionBtn = document.getElementById(`action-btn-${slot}`);
  const amountEl = document.getElementById(`action-amount-${slot}`);

  // Stepper buttons
  document.querySelectorAll(`.step-btn[data-panel="${slot}"]`).forEach((btn) => {
    btn.addEventListener("click", () => {
      const step = Number(btn.dataset.step);
      stakeInput.value = Math.max(1, Number(stakeInput.value || 0) + step);
      amountEl.textContent = `${Number(stakeInput.value).toFixed(2)} ETB`;
      renderPanel(slot);
    });
  });

  // Presets
  document.querySelectorAll(`.preset-btn[data-panel="${slot}"]`).forEach((btn) => {
    btn.addEventListener("click", () => {
      stakeInput.value = Number(btn.dataset.val);
      amountEl.textContent = `${Number(stakeInput.value).toFixed(2)} ETB`;
      renderPanel(slot);
    });
  });

  stakeInput.addEventListener("input", () => {
    amountEl.textContent = `${Number(stakeInput.value || 0).toFixed(2)} ETB`;
    renderPanel(slot);
  });

  // Toggles
  autoCashoutToggle.addEventListener("change", () => {
    const val = autoCashoutToggle.checked ? Number(autoInput.value || 2.0) : null;
    if (slot === 1) autoCashoutVal1 = val; else autoCashoutVal2 = val;
  });
  autoInput.addEventListener("input", () => {
    if (autoCashoutToggle.checked) {
      const val = autoInput.value ? Number(autoInput.value) : null;
      if (slot === 1) autoCashoutVal1 = val; else autoCashoutVal2 = val;
    }
  });
  autoBetToggle.addEventListener("change", () => {
    if (slot === 1) autoBetEnabled1 = autoBetToggle.checked; else autoBetEnabled2 = autoBetToggle.checked;
  });

  // Action Button (Bet / Cash Out / Cancel)
  actionBtn.addEventListener("click", () => handleAction(slot));
}

async function handleAction(slot) {
  const btn = document.getElementById(`action-btn-${slot}`);
  const stakeInput = document.getElementById(`stake-input-${slot}`);
  const autoCashoutToggle = document.getElementById(`auto-cashout-toggle-${slot}`);
  const autoInput = document.getElementById(`autocashout-input-${slot}`);

  btn.disabled = true;
  const myBet = slot === 1 ? myBet1 : myBet2;

  try {
    if (myBet) {
      if (phase === "running") {
        // Cashout
        const res = await api("/api/aviator/cashout", {
          method: "POST",
          body: JSON.stringify({ player_id: PLAYER_ID, bet_slot: slot, bet_id: myBet.id }),
        });
        if (slot === 1) myBet1 = null; else myBet2 = null;
        if (res.user_balance !== undefined) updateUserBalance(res.user_balance);
        sound.playCashoutChime();
        showCashoutBanner(res.cashed_out_at, res.payout, true);
        setStatus(slot, `Cashed out at ${Number(res.cashed_out_at).toFixed(2)}x for ${Number(res.payout).toFixed(2)} ETB!`);
      }
    } else if (phase === "waiting") {
      // Place Bet
      const stake = Number(stakeInput.value);
      if (currentUserBalance < stake) {
        setStatus(slot, "Insufficient balance - please deposit to play", true);
        renderPhase();
        return;
      }

      const autoCashout = autoCashoutToggle.checked && autoInput.value ? Number(autoInput.value) : null;

      const res = await api("/api/aviator/bet", {
        method: "POST",
        body: JSON.stringify({
          player_id: PLAYER_ID,
          stake,
          auto_cashout_at: autoCashout,
          bet_slot: slot,
        }),
      });

      if (slot === 1) myBet1 = res; else myBet2 = res;
      if (res.user_balance !== undefined) updateUserBalance(res.user_balance);
      setStatus(slot, `Bet placed: ${stake.toFixed(2)} ETB!`);
    }
  } catch (e) {
    setStatus(slot, e.message, true);
  } finally {
    renderPhase();
  }
}

// Mode Pills & Collapse
function bindExtraUI() {
  document.querySelectorAll(".mode-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      const panel = pill.dataset.panel;
      const mode = pill.dataset.mode;
      document.querySelectorAll(`.mode-pill[data-panel="${panel}"]`).forEach(p => p.classList.remove("active"));
      pill.classList.add("active");

      const autoOptions = document.getElementById(`auto-options-${panel}`);
      if (autoOptions) {
        autoOptions.classList.toggle("hidden", mode !== "auto");
      }
    });
  });

  const collapseBtn = document.getElementById("collapse-panel-2-btn");
  const panel2Body = document.getElementById("bet-panel-2-body");
  if (collapseBtn && panel2Body) {
    collapseBtn.addEventListener("click", () => {
      const isHidden = panel2Body.classList.toggle("hidden");
      collapseBtn.textContent = isHidden ? "⊞" : "⊟";
    });
  }
}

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
    document.getElementById("aviator-gate-message").textContent = res.reason || "Aviator is currently in private testing.";
    showView("aviator-gate-view");
    return;
  }

  if (res.user_balance !== undefined) updateUserBalance(res.user_balance);

  bindPanelControls(1);
  bindPanelControls(2);
  bindExtraUI();

  showView("game-view");
  requestAnimationFrame(resizeCanvas);
  connectSocket();
}

main();
