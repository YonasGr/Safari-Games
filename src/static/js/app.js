// Safric Bingo - Mini App frontend
// One live global session: pick a cartela (free), watch others join in
// real time, 30s countdown, then everyone reserved gets charged and the
// round starts together - even a single player is enough.
//
// Reliability note: WebSocket push is the primary channel for live
// updates, but Telegram's in-app browser (and some proxies) can drop or
// throttle long-lived sockets without a clean disconnect event. Rather
// than betting the whole game on the socket, a lightweight poll
// (`refreshCurrentRoom`) re-fetches session state every few seconds as a safety
// net, so called numbers / taken cartelas / round state always catch up
// even if a push message was missed - no manual reload required.

const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const API = "";
const state = {
  playerId: null,
  telegramId: null,
  displayName: "Player",
  track: null, // "real_10" | "real_50" | "bonus" - which of the 3 rooms the player is currently in
  room: null,
  myCards: [], // up to `room.cards_per_player` cartelas (optional 2nd cartela)
  cardsPerPlayer: null, // populated from room data
  ws: null,
  autoBingo: false,
  lastCalledCount: -1, // tracks how many called numbers were last rendered — avoids
                       // redundant DOM rebuilds when poll and WS both fire close together
  paymentMethods: [],
  withdrawAccounts: {},
  selectedDepositMethod: null,
  selectedWithdrawMethod: null,
  depositScreenshotDataUrl: null,
  countdownInterval: null,
  countdownRefreshTimer: null,
  countdownRemaining: null,
  pollTimer: null,
  wsHeartbeatTimer: null,
  wsReconnectTimer: null,
  wsReconnectAttempt: 0,
  claimedCardIds: new Set(),
  claimingCardIds: new Set(),
  isLeavingResults: false,
  // True for the last few seconds of the lobby countdown - see
  // startCountdownBanner() / LOBBY_LOCK_SECONDS. All cartela pick/release
  // buttons are disabled during this window; the server enforces the same
  // lock independently (see RoomService.LOBBY_LOCK_SECONDS), this is just
  // the UI reflecting it instantly instead of waiting for a rejected
  // request to bounce back.
  lobbyLocked: false,
  supportContact: "@safari_support_1",
  // Set once a web-only (outside Telegram) session has been linked to a
  // real Telegram account (see initIdentity() and the Link Telegram
  // Account flow) - sent instead of Telegram's own initData, which a
  // bare browser never has.
  webSessionToken: null,
};

// ---------------------------------------------------------------------
// BINGO letter formatting - standard 75-ball ranges, matching the column
// layout the backend already generates cards with (CardGenerator):
// B 1-15, I 16-30, N 31-45, G 46-60, O 61-75.
// ---------------------------------------------------------------------
const BINGO_LETTERS = ["B", "I", "N", "G", "O"];
const BINGO_COLUMN_SIZE = 15;
const BINGO_MIN_BALL = 1;
const BINGO_MAX_BALL = 75;

// Labels/descriptions for the 3 rooms shown on the room-select screen.
// Order here is display order. In Amharic - this screen's text is
// deliberately localized (the rest of the app stays English) since
// players are Ethiopia-based and the new 3-room change could otherwise
// be confusing.
const TRACK_META = {
  real_10: {
    icon: "💵",
    title: "10 ብር ክፍል",
    subtitle: "በጨዋታ 10 ብር",
    balanceKind: "real",
  },
  real_50: {
    icon: "🔥",
    title: "50 ብር ክፍል",
    subtitle: "በጨዋታ 50 ብር",
    balanceKind: "real",
  },
  bonus: {
    icon: "🎁",
    title: "ቦነስ ክፍል",
    subtitle: "በቦነስ ገንዘብ በነጻ ይጫወቱ",
    balanceKind: "bonus",
  },
};
const TRACK_ORDER = ["real_10", "real_50", "bonus"];

// A 75-ball bingo ball is always 1-75. Anything outside that range (e.g. a
// stray cartela number like 240) is NOT a valid ball and must never be shown
// as "O240" in the called-numbers display. Guard against it everywhere.
function isValidBall(n) {
  return Number.isInteger(n) && n >= BINGO_MIN_BALL && n <= BINGO_MAX_BALL;
}

function bingoLetterFor(number) {
  if (!isValidBall(number)) return "?";
  const idx = Math.min(Math.floor((number - 1) / BINGO_COLUMN_SIZE), BINGO_LETTERS.length - 1);
  return BINGO_LETTERS[Math.max(idx, 0)];
}

function formatCall(number) {
  if (!isValidBall(number)) return String(number);
  return `${bingoLetterFor(number)}${number}`;
}

// ---------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------
function initIdentity() {
  const user = tg?.initDataUnsafe?.user;
  if (user) {
    state.telegramId = String(user.id);
    state.playerId = `tg_${user.id}`;
    state.displayName = [user.first_name, user.last_name].filter(Boolean).join(" ") || user.username || "Player";
    return;
  }

  throw new Error("For your security, this game must be opened from the official Telegram bot.");
}

// ---------------------------------------------------------------------
// View + toast helpers
// ---------------------------------------------------------------------
function showView(id) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById(id)?.classList.add("active");
  document.getElementById("app-shell")?.classList.toggle("track-select-active", id === "track-select-view");
}

function updateRoomHeader(trackId) {
  const shell = document.getElementById("app-shell");
  const meta = TRACK_META[trackId];
  shell?.classList.toggle("bingo-room-active", Boolean(meta));
  if (shell) shell.dataset.track = meta ? trackId : "";

  const name = document.getElementById("current-room-name");
  const subtitle = document.getElementById("current-room-subtitle");
  if (name) name.textContent = meta?.title || "Bingo";
  if (subtitle) subtitle.textContent = meta?.subtitle || "Game room";
}

function toast(msg, kind = "info") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  // Telegram's own signed initData string is the only accepted player
  // credential; long-lived browser bearer tokens are disabled.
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

// A 403 from an identity-checked endpoint means the server rejected this
// session's Telegram initData (missing/stale/invalid) - the one case
// where "please reopen the app" is the actually-correct, actionable
// message, rather than a generic network-error toast.
function isIdentityError(e) {
  return e && e.status === 403;
}

// ---------------------------------------------------------------------
// Wallet / top bar
// ---------------------------------------------------------------------
async function refreshWallet() {
  try {
    const wallet = await api(`/api/wallet/${state.playerId}`);
    document.getElementById("balance-real").textContent = wallet.balance;
    const bonusPill = document.getElementById("balance-bonus-pill");
    if (wallet.bonus_balance > 0) {
      bonusPill.classList.remove("hidden");
      document.getElementById("balance-bonus").textContent = wallet.bonus_balance;
    } else {
      bonusPill.classList.add("hidden");
    }
  } catch (e) { /* non-fatal - top bar just won't update this tick */ }
}

async function loadPaymentMethods() {
  const data = await api("/api/payment-methods");
  state.paymentMethods = data.methods;
}

async function loadPrefs() {
  try {
    const prefs = await api(`/api/player/${state.playerId}`);
    state.autoBingo = !!prefs.auto_bingo_enabled;
    updateAutoBingoBtn();
  } catch (e) { /* ignore */ }
}

function updateAutoBingoBtn() {
  const el = document.getElementById("auto-bingo-toggle");
  if (el) el.checked = state.autoBingo;
}

// ---------------------------------------------------------------------
// Lobby: cartela grid
//
// Built once per grid size, then updated in place on every subsequent
// render - never torn down and rebuilt. Rebuilding all ~250 buttons on
// every poll tick / websocket nudge was both slow (real, felt DOM churn
// several times a minute) and the direct cause of a visible flicker: a
// render using slightly-stale server data (because a pick/release the
// player just tapped hasn't landed yet) would wipe out that button's
// fresh optimistic styling and flash it back, only for it to flip again
// once the real response arrived a moment later. Updating in place fixes
// both: existing buttons are cheap to restyle, and a button flagged
// `pending` (an in-flight request the player is waiting on) is left
// alone by every render until that request's own handler resolves it.
// ---------------------------------------------------------------------
let cartelaGridButtons = null; // Map<number, HTMLButtonElement>

function buildCartelaGrid(maxNum) {
  const grid = document.getElementById("cartela-grid");
  grid.innerHTML = "";
  cartelaGridButtons = new Map();
  const frag = document.createDocumentFragment();
  for (let n = 1; n <= maxNum; n++) {
    const btn = document.createElement("button");
    btn.className = "cartela-cell";
    btn.textContent = n;
    btn.addEventListener("click", () => onPickCartela(n, btn));
    frag.appendChild(btn);
    cartelaGridButtons.set(n, btn);
  }
  grid.appendChild(frag);
}

function renderCartelaGrid() {
  const maxNum = state.room?.cartela_max || state.room?.number_range_max || 250;
  if (!cartelaGridButtons || cartelaGridButtons.size !== maxNum) {
    buildCartelaGrid(maxNum);
  }

  const taken = new Set(state.room?.taken_cartelas || []);
  const players = state.room?.players || [];
  const takenBy = {};
  players.forEach((p) => (takenBy[p.cartela_number] = p));
  const atLimit = state.myCards.length >= state.cardsPerPlayer;

  cartelaGridButtons.forEach((btn, n) => {
    // An in-flight pick/release for this exact button owns it until its
    // own success/failure handler is done - never let a render in
    // between (using data from before that request landed) touch it.
    if (btn.dataset.pending === "1") return;

    const mine = takenBy[n]?.id === state.playerId;
    const isTaken = taken.has(n);
    btn.classList.toggle("mine", mine);
    btn.classList.toggle("taken", !mine && isTaken);
    btn.disabled = state.lobbyLocked || (isTaken && !mine) || (!mine && atLimit);
    btn.title = state.lobbyLocked
      ? "Round starting - selection locked"
      : mine
      ? "Your cartela"
      : isTaken
        ? `Taken by ${takenBy[n]?.name || "another player"}`
        : atLimit
          ? `You already have ${state.cardsPerPlayer} cartelas this round`
          : "Tap to reserve";
  });
}

/** Freezes/unfreezes all lobby activity (grid taps + "Remove" buttons) for
 * the final seconds of the countdown - see RoomService.LOBBY_LOCK_SECONDS.
 * The server rejects these calls independently either way; this just makes
 * the UI stop offering an action that's about to be refused. */
function setLobbyLocked(locked) {
  if (state.lobbyLocked === locked) return;
  state.lobbyLocked = locked;
  document.getElementById("cartela-grid")?.classList.toggle("locked", locked);
  document.getElementById("my-cartelas-preview")?.classList.toggle("locked", locked);
  document.getElementById("countdown-banner")?.classList.toggle("locked", locked);
  renderCartelaGrid();
  renderCartelaPreview();
}

function renderCartelaPreview() {
  const el = document.getElementById("my-cartelas-preview");
  if (!state.myCards.length) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }
  el.classList.remove("hidden");
  el.innerHTML = "";
  state.myCards.forEach((card) => {
    el.appendChild(buildCardElement(card, { compact: true, showRelease: true }));
  });
  if (state.myCards.length < state.cardsPerPlayer) {
    const hint = document.createElement("div");
    hint.className = "add-cartela-hint";
    hint.textContent = `Optional: pick a ${ordinal(state.myCards.length + 1)} cartela below`;
    el.appendChild(hint);
  }
}

function ordinal(n) {
  return n === 1 ? "1st" : n === 2 ? "2nd" : `${n}th`;
}

/** Builds a rendered card: BINGO header + 5x5 grid, optionally compact
 * (lobby preview) or with a claim button (game view). Shared between the
 * lobby preview and the live game so a player always sees exactly what
 * their cartela looks like. */
function buildCardElement(card, { compact = false, showRelease = false, interactive = false } = {}) {
  const wrapper = document.createElement("div");
  wrapper.className = compact ? "preview-card" : "bingo-card-block";

  if (compact) {
    const title = document.createElement("div");
    title.className = "preview-card-title";
    const span = document.createElement("span");
    span.textContent = `Cartela #${card.cartela_number}`;
    title.appendChild(span);
    if (showRelease) {
      const btn = document.createElement("button");
      btn.className = "text-btn";
      btn.textContent = "Remove";
      btn.disabled = state.lobbyLocked;
      btn.title = state.lobbyLocked ? "Round starting - locked" : "";
      btn.addEventListener("click", () => onReleaseCartela(card.id));
      title.appendChild(btn);
    }
    wrapper.appendChild(title);
  } else {
    const title = document.createElement("div");
    title.className = "bingo-card-title";
    title.textContent = `Cartela #${card.cartela_number}`;
    wrapper.appendChild(title);
  }

  const header = document.createElement("div");
  header.className = "card-header-row";
  BINGO_LETTERS.forEach((letter, i) => {
    const cell = document.createElement("div");
    cell.className = `card-header-cell col-${i}`;
    cell.textContent = letter;
    header.appendChild(cell);
  });
  wrapper.appendChild(header);

  const table = document.createElement("div");
  table.className = "card-grid";
  card.grid.forEach((row) => {
    row.forEach((cell) => {
      const cellEl = document.createElement("div");
      cellEl.className = "card-cell";
      if (cell.free) cellEl.classList.add("free");
      if (cell.marked) cellEl.classList.add("marked");
      cellEl.textContent = cell.free ? "★" : cell.value;
      if (interactive) cellEl.addEventListener("click", () => toggleMark(card, cell, cellEl));
      table.appendChild(cellEl);
    });
  });
  wrapper.appendChild(table);

  if (interactive) {
    const btn = document.createElement("button");
    btn.className = "bingo-claim-btn";
    btn.textContent = "🎉 BINGO!";
    btn.addEventListener("click", () => onClaimBingo(card, false));
    wrapper.appendChild(btn);
  }

  return wrapper;
}

async function onPickCartela(n, btn) {
  // ── Optimistic UI & debounce ──────────────────────────────────────
  // Prevent double-taps: disable button immediately, mark as mine
  // optimistically so the user sees instant feedback. `pending` also
  // tells renderCartelaGrid() to leave this exact button alone until we
  // resolve it below - otherwise a poll tick landing mid-request could
  // flip it back using data from before this pick was confirmed.
  if (!btn) return;
  if (btn.disabled) return;
  btn.disabled = true;
  btn.dataset.pending = "1";
  btn.classList.add("mine", "pending");

  try {
    const result = await api(`/api/session/${state.room.id}/select-cartela`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, cartela_number: n }),
    });
    state.myCards.push(result.card);
    state.room = { ...state.room, ...result.room };
    delete btn.dataset.pending;
    btn.classList.remove("pending");
    renderCartelaPreview();
    renderCartelaGrid();
    connectWebSocket();
    startPolling();
  } catch (e) {
    // Revert optimistic state on failure
    delete btn.dataset.pending;
    btn.classList.remove("mine", "pending");
    btn.disabled = false;
    toast(e.message, "error");
    // Re-render grid to show accurate state
    renderCartelaGrid();
  }
}

async function onReleaseCartela(cardId) {
  try {
    await api(`/api/session/${state.room.id}/release-cartela`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, card_id: cardId }),
    });
    state.myCards = state.myCards.filter((c) => c.id !== cardId);
    renderCartelaPreview();
    await refreshCurrentRoom();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---------------------------------------------------------------------
// Session / game loop
//
// Single source of truth: `renderRoom(room)` is the ONLY place that
// decides what's on screen, driven purely by `room.state`
// ("waiting" | "running" | "ended"). Every entry point - first page load,
// the poll safety-net, a WebSocket "something changed" nudge, or the
// player clicking "Go to Lobby" - ends up calling this same function with
// freshly-fetched room data. There is no second, parallel implementation
// of "what does a winner look like" that could ever drift out of sync
// with what a reload would show.
// ---------------------------------------------------------------------

// First load (or after Telegram's WebView suspends/resumes the page):
// find whatever the current session is FOR THE CHOSEN TRACK, no matter
// its state. No-ops if the player hasn't picked a room yet (they're on
// the room-select screen - see loadTrackSelect()/selectTrack()).
async function bootstrapSession() {
  if (!state.track) return;
  const room = await api(`/api/session?track=${state.track}`);
  await renderRoom(room);
}

// ---------------------------------------------------------------------
// Room select - the first screen a player sees. Shows the 3 rooms
// (real_10, real_50, bonus) with live status pulled from /api/lobby, and
// lets the player switch rooms at any time via the header 🏠 button.
// ---------------------------------------------------------------------
function trackStateLabel(track) {
  if (track.state === "running") return "በቀጥታ · ጨዋታ በመካሄድ ላይ";
  if (track.state === "waiting") {
    return "በመጠባበቅ ላይ";
  }
  return "ጨዋታው አሁን አብቅቷል";
}

function trackActionLabel(track) {
  if (track.state === "running") return "ይመልከቱ";
  if (track.state === "ended") return "ውጤቱን ይመልከቱ";
  return "ይግቡ";
}

async function loadTrackSelect() {
  const container = document.getElementById("track-cards");
  let lobby;
  try {
    lobby = await api("/api/lobby");
  } catch (e) {
    container.innerHTML = "";
    const summary = document.getElementById("track-ready-summary");
    if (summary) summary.textContent = "የሎቢ ሁኔታን ማየት አልተቻለም";
    const err = document.createElement("p");
    err.className = "muted small";
    err.textContent = "ክፍሎችን መጫን አልተቻለም - እንደገና ለመሞከር ወደ ታች ይጎትቱ።";
    container.appendChild(err);
    return;
  }

  container.innerHTML = "";
  const readyCount = TRACK_ORDER.filter((trackId) => lobby[trackId]?.state === "waiting").length;
  const summary = document.getElementById("track-ready-summary");
  if (summary) {
    summary.textContent = readyCount > 0
      ? `${readyCount} ክፍሎች ለመግባት ዝግጁ`
      : "ቀጣዩን ዙር በመጠባበቅ ላይ";
  }
  TRACK_ORDER.forEach((trackId) => {
    const meta = TRACK_META[trackId];
    const track = lobby[trackId];
    if (!meta || !track) return;

    const chipLabel = trackId === "bonus" ? "ቦነስ · በነጻ" : trackId === "real_50" ? "50 ብር · ከፍተኛ" : "10 ብር · መደበኛ";

    const card = document.createElement("button");
    card.type = "button";
    card.className = `track-card track-card-${trackId} track-card-${meta.balanceKind} track-card-${track.state}`;
    card.setAttribute("aria-label", `${meta.title}፣ ${trackStateLabel(track)}፣ ${track.prize_pool ?? 0} ብር ሽልማት`);
    card.innerHTML = `
      <div class="track-card-top">
        <div class="track-card-header-left">
          <div class="track-card-icon" aria-hidden="true">${meta.icon || "🎲"}</div>
          <div class="track-card-titles">
            <div class="track-card-title-row">
              <h3>${meta.title}</h3>
              <span class="track-card-chip track-card-chip-${trackId}">${chipLabel}</span>
            </div>
            <span class="track-card-subtitle">${meta.subtitle}</span>
          </div>
        </div>
        <span class="track-card-state"><i aria-hidden="true"></i>${trackStateLabel(track)}</span>
      </div>
      <div class="track-card-stats">
        <div class="track-card-metrics">
          <span class="track-card-stat"><small>ሽልማት</small><strong class="prize-val">${track.prize_pool ?? 0} ብር</strong></span>
          <span class="track-card-stat"><small>${track.state === "running" ? "ተጫዋቾች" : "ተቀላቅለዋል"}</small><strong>${track.player_count ?? 0}</strong></span>
        </div>
        <span class="track-card-action">${trackActionLabel(track)} <span aria-hidden="true">›</span></span>
      </div>
    `;
    card.addEventListener("click", () => selectTrack(trackId));
    container.appendChild(card);
  });
}

async function selectTrack(trackId) {
  if (!TRACK_META[trackId]) return;
  state.track = trackId;
  state.room = null;
  updateRoomHeader(trackId);
  document.getElementById("rooms-btn")?.classList.remove("hidden");
  showView("loading-view");
  try {
    await bootstrapSession();
  } catch (e) {
    toast(e.message || "ክፍሉን መቀላቀል አልተቻለም - እባክዎ እንደገና ይሞክሩ።", "error");
    await switchToTrackSelect();
  }
}

async function switchToTrackSelect() {
  state.track = null;
  state.room = null;
  updateRoomHeader(null);
  clearTimeout(state.wsReconnectTimer);
  state.wsReconnectTimer = null;
  state.wsReconnectAttempt = 0;
  state.ws?.close();
  state.ws = null;
  showView("track-select-view");
  await loadTrackSelect();
}

// Re-sync with the room we're already in - used by polling, and by
// WebSocket messages that signal "something changed, go look".
async function refreshCurrentRoom() {
  if (!state.track) return; // on the room-select screen, nothing to refresh
  if (state.room?.state === "ended") {
    // Personal results screen: once a round has ended, every player gets
    // their own copy of this screen and reads it at their own pace. It
    // must stay exactly as-is - regardless of another player clicking
    // their own "Go to Lobby" (which advances the *shared* session for
    // whoever looks next), and regardless of a new round already
    // starting in the background - until THIS player makes their own
    // explicit choice to leave (see goToLobby()). So: nothing to refresh
    // here while parked on results; just do nothing and wait for that click.
    return;
  }
  // Deliberately re-asks "what's the current global session" (the same
  // call bootstrapSession makes) rather than re-fetching a specific
  // captured room id - this app has exactly one shared session at a time
  // for anyone still actively in the lobby or a live round, so there's
  // never a good reason to ask about a specific id here.
  return bootstrapSession();
}

async function renderRoom(room) {

  const switchedRoom = state.room?.id !== room.id;
  state.room = room;
  state.cardsPerPlayer = room.cards_per_player || 2;

  if (switchedRoom) {
    // A genuinely different room than what was on screen (first load, or
    // just advanced past a finished one) - reset per-round UI state and
    // point the live channel at it.
    state.myCards = [];
    state.claimedCardIds = new Set();
    state.claimingCardIds = new Set();
    state.isLeavingResults = false;
    state.lastCalledCount = -1; // force a full called-numbers repaint on the new round
    setLobbyLocked(false);
    document.getElementById("winner-overlay").classList.add("hidden");
    connectWebSocket();
  }

  if (room.state === "waiting") {
    await renderLobby(room, switchedRoom);
  } else if (room.state === "running") {
    await renderRunning(room, switchedRoom);
  } else if (room.state === "ended") {
    await renderEnded(room, switchedRoom);
  }
}

async function renderLobby(room, switchedRoom) {
  showView("lobby-view");
  if (switchedRoom) {
    try {
      const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
      state.myCards = cardsRes.cards;
    } catch (e) {
      // Not fatal - the picker still works from taken_cartelas alone, and
      // the next successful poll/WS refresh will pick this back up. What
      // matters is that a transient failure here doesn't throw out of
      // renderRoom and leave the screen half-rendered.
    }
  }
  renderCartelaPreview();
  renderCartelaGrid();
  const uniquePlayers = room.player_count ?? new Set((room.players || []).map((p) => p.id)).size;
  document.getElementById("lobby-status").textContent = uniquePlayers
    ? `${uniquePlayers} player(s) have reserved a cartela.`
    : "Be the first to pick a cartela and the round will begin.";
  // Works whether or not the WebSocket `countdown_started` message ever
  // arrives - derived straight from the server timestamp.
  showCountdownFromServer();
}

async function renderRunning(room, switchedRoom) {
  if (switchedRoom || state.myCards.length === 0) {
    try {
      const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
      state.myCards = cardsRes.cards;
    } catch (e) {
      // Not fatal - worst case this falls through to the spectator view
      // below and recovers on the next successful refresh, instead of
      // throwing out of renderRoom and leaving the previous screen frozen
      // mid-update (the exact shape of "the game glitches mid-play").
    }
  }

  if (!state.myCards.length) {
    // Joined while a round was already running with no cartela this
    // round - show a rich spectator screen instead of the picker.
    showWaitingScreen(room);
    return;
  }

  showView("game-view");
  document.getElementById("prize-pool").textContent = room.prize_pool;
  // Only re-render called numbers if new ones arrived — prevents the WS path
  // and the 2s poll path from fighting each other and causing double renders
  // or the "stuck / two numbers at once" glitch.
  const calledNow = (room.called_numbers || []).length;
  if (calledNow !== state.lastCalledCount) {
    renderCalledNumbers(room.called_numbers || []);
  }
  renderMyCards();
  // maybeAutoMark only ever marks a still-unmarked cell, so replaying the
  // full called-numbers list on every render is safe and idempotent -
  // no need to track "which numbers are new" separately.
  (room.called_numbers || []).forEach((n) => maybeAutoMark(n));
}

/** Renders a rich, informative screen for users who joined while a game was already running. */
function showWaitingScreen(room) {
  showView("waiting-view");

  const calledCount = (room.called_numbers || []).length;
  const playerCount = room.player_count ?? new Set((room.players || []).map((p) => p.id)).size;
  const prizePool   = room.prize_pool || 0;

  const numEl    = document.getElementById("wait-numbers-called");
  const prizeEl  = document.getElementById("wait-prize-pool");
  const playerEl = document.getElementById("wait-players");

  if (numEl)    numEl.textContent    = calledCount;
  if (prizeEl)  prizeEl.textContent  = `${prizePool} ETB`;
  if (playerEl) playerEl.textContent = playerCount;
}

async function renderEnded(room, switchedRoom) {
  if (switchedRoom || state.myCards.length === 0) {
    try {
      const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
      state.myCards = cardsRes.cards;
    } catch (e) { /* not fatal - the results screen can still fetch the winning card by id */ }
  }
  // Keep a real screen behind the results overlay (rather than a blank
  // view) - the game view still meaningfully shows the final prize pool
  // and called numbers for context.
  showView("game-view");
  document.getElementById("prize-pool").textContent = room.prize_pool;
  renderCalledNumbers(room.called_numbers || []);
  renderMyCards();

  await showResultsScreen(room);
}

function renderCalledNumbers(numbers) {
  const current = document.getElementById("current-call");
  const letterEl = document.getElementById("current-call-letter");
  const numberEl = document.getElementById("current-call-number");
  // Only ever show valid 1-75 balls in the "current call" display. A bogus
  // value (e.g. a cartela number) must never render as "O240".
  const valid = (numbers || []).filter(isValidBall);
  const latestNumber = valid.length ? valid[valid.length - 1] : null;
  const latestText = latestNumber != null ? String(latestNumber) : "-";
  if (numberEl.textContent !== latestText) {
    letterEl.textContent = latestNumber != null ? bingoLetterFor(latestNumber) : "";
    numberEl.textContent = latestText;
    current.classList.add("pulse");
    setTimeout(() => current.classList.remove("pulse"), 200);
  }
  // Only rebuild the history chips if the count actually changed — avoids
  // unnecessary DOM churn on concurrent poll + WS renders of the same numbers.
  if (valid.length === state.lastCalledCount) return;
  state.lastCalledCount = valid.length;
  const history = document.getElementById("called-history");
  history.innerHTML = "";
  const frag = document.createDocumentFragment();
  valid
    .slice()
    .reverse()
    .slice(0, 20)
    .forEach((n) => {
      const span = document.createElement("span");
      span.className = "called-chip";
      span.textContent = formatCall(n);
      frag.appendChild(span);
    });
  history.appendChild(frag);
}

function renderMyCards() {
  const container = document.getElementById("my-cards-container");
  container.innerHTML = "";
  const n = state.myCards.length;
  // Drive the grid layout from a class instead of CSS :has() - :has() is
  // unsupported on older Telegram WebViews (pre-Chrome 105), which made the
  // 1-card case fail to center there. A class works everywhere.
  container.classList.remove("cards-1", "cards-2", "cards-3", "cards-4");
  if (n === 1) container.classList.add("cards-1");
  else if (n === 2) container.classList.add("cards-2");
  else if (n === 3) container.classList.add("cards-3");
  else if (n >= 4) container.classList.add("cards-4");
  state.myCards.forEach((card) => {
    container.appendChild(buildCardElement(card, { compact: false, interactive: true }));
  });
}

function toggleMark(card, cell, cellEl) {
  if (cell.free) return;
  const called = new Set(state.room.called_numbers || []);
  if (!called.has(cell.value)) {
    toast("That number hasn't been called yet.", "error");
    return;
  }
  cell.marked = !cell.marked;
  cellEl.classList.toggle("marked", cell.marked);
  maybeAutoClaim(card);
}

function maybeAutoClaim(card) {
  if (state.autoBingo && !state.claimedCardIds.has(card.id)) {
    onClaimBingo(card, true);
  }
}

async function onClaimBingo(card, silent = false) {
  // A card can be inspected from both the websocket and the polling render
  // before the first claim response returns.  Track the in-flight request as
  // well as accepted claims so automatic mode cannot submit duplicates.
  if (!card || state.claimedCardIds.has(card.id) || state.claimingCardIds.has(card.id)) return;
  state.claimingCardIds.add(card.id);
  try {
    const result = await api(`/api/session/${state.room.id}/claim`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, card_id: card.id }),
    });
    if (result.valid) {
      state.claimedCardIds.add(card.id);
      document.getElementById("game-message").textContent =
        `🎉 BINGO on Cartela #${card.cartela_number}! You won ${result.payout} ETB!`;
      // Don't wait on the WebSocket broadcast or the next poll tick - the
      // round has already ended and the payout already landed by the time
      // this response came back, so go get the authoritative room and
      // show the results screen right now.
      await refreshCurrentRoom();
    } else if (!silent) {
      document.getElementById("game-message").textContent = `Not a valid bingo yet: ${result.message}`;
    }
  } catch (e) {
    if (!silent) toast(e.message, "error");
  } finally {
    state.claimingCardIds.delete(card.id);
  }
}

// ---------------------------------------------------------------------
// Polling fallback - the safety net that guarantees "must reload to see
// updates" can never happen again, independent of WebSocket health. Every
// tick just re-syncs with the room and re-renders through the exact same
// path a fresh page load would take, so there's no separate "polling
// logic" that could ever disagree with what a reload shows.
// ---------------------------------------------------------------------
function startPolling() {
  clearTimeout(state.pollTimer);
  // WebSocket delivery is the normal real-time path; this is the safety
  // net for a dropped/zombied Telegram socket (see connectWebSocket's
  // heartbeat). Now that the API and database run on the production host,
  // each poll is fast and cheap - we can run a tighter cadence without
  // straining the DB. During "running" every 2s is the upper bound on
  // auto-bingo latency for players with a dead socket; lobby/idle uses 5s.
  const scheduleNext = () => {
    const intervalMs = state.room?.state === "running" ? 2000 : 5000;
    state.pollTimer = setTimeout(async () => {
      if (!document.hidden) await refreshCurrentRoom().catch(() => {});
      scheduleNext();
    }, intervalMs);
  };
  scheduleNext();
}

// ---------------------------------------------------------------------
// WebSocket - fast-path real-time updates (polling above is the fallback)
// ---------------------------------------------------------------------
function connectWebSocket() {
  if (!state.room) return;
  if (state.ws && state.ws._roomId === state.room.id && state.ws.readyState === WebSocket.OPEN) return;
  clearTimeout(state.wsReconnectTimer);
  state.wsReconnectTimer = null;
  state.ws?.close();
  clearInterval(state.wsHeartbeatTimer);

  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  // The browser WebSocket API cannot attach arbitrary headers. Send the
  // short-lived Telegram assertion as a base64url WebSocket subprotocol,
  // not in a query string where reverse proxies commonly log it.
  const initData = tg?.initData || "";
  const encodedInitData = btoa(unescape(encodeURIComponent(initData))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const ws = new WebSocket(`${proto}//${location.host}/ws/${state.room.id}`, [`tg.${encodedInitData}`]);
  ws._roomId = state.room.id;
  ws._lastMessageAt = Date.now();
  state.ws = ws;

  ws.onopen = () => {
    state.wsReconnectAttempt = 0;
    // LISTEN/NOTIFY is not durable. Always replace local state with the
    // authoritative room snapshot after reconnecting.
    refreshCurrentRoom().catch(() => {});
  };
  ws.onmessage = (evt) => {
    ws._lastMessageAt = Date.now();
    try {
      handleWsMessage(JSON.parse(evt.data));
    } catch (e) { /* ignore malformed frame */ }
  };
  ws.onclose = () => {
    clearInterval(state.wsHeartbeatTimer);
    if (state.ws !== ws || !state.room) return;
    const delay = Math.min(30000, 1000 * (2 ** state.wsReconnectAttempt));
    state.wsReconnectAttempt = Math.min(state.wsReconnectAttempt + 1, 5);
    state.wsReconnectTimer = setTimeout(() => {
      state.wsReconnectTimer = null;
      connectWebSocket();
    }, delay);
  };
  ws.onerror = () => ws.close();

  // A dropped connection reliably fires onclose and reconnects within 2s.
  // What it doesn't catch is a socket the OS/WebView silently stopped
  // delivering data on without ever closing it - this is common when a
  // Telegram Mini App gets backgrounded, and it's exactly the failure mode
  // that made auto-bingo look "slow": the socket still reports OPEN, so
  // nothing ever reconnects, and every draw only reaches that player via
  // the much slower polling fallback. Ping every 15s and, if nothing at
  // all (message or pong) has arrived in the 12s after that, treat the
  // connection as dead and force a reconnect - catching the problem in
  // well under half the old worst-case delay.
  state.wsHeartbeatTimer = setInterval(() => {
    if (ws.readyState !== WebSocket.OPEN) return;
    if (Date.now() - ws._lastMessageAt > 27000) {
      ws.close(); // triggers onclose -> reconnect above
      return;
    }
    try { ws.send(JSON.stringify({ type: "ping" })); } catch (e) { /* socket already dying, onclose will handle it */ }
  }, 15000);
}

// Telegram Mini Apps commonly suspend timers/sockets while backgrounded and
// resume without any clean disconnect event. Rather than wait out the
// heartbeat watchdog above, force an immediate resync + connection check
// the instant the app is visible again - this is the single biggest lever
// on "my auto-bingo claim was late" for anyone who had briefly switched
// away and back during a round.
document.addEventListener("visibilitychange", () => {
  if (document.hidden || !state.room) return;
  refreshCurrentRoom().catch(() => {});
  connectWebSocket();
});

// A transient failure here (a dropped connection mid-request, a slow
// response under load, momentarily-stale identity) must never surface as
// a silent unhandled rejection that can leave a render half-applied -
// that's indistinguishable from "the game glitched" to a player. Swallow
// it and let the next poll tick (now as fast as 4s during "running", see
// startPolling) or the next WebSocket push pick the state back up.
function safeRefreshRoom() {
  refreshCurrentRoom().catch(() => {});
}

function handleWsMessage(msg) {
  switch (msg.type) {
    case "player_joined":
    case "player_left":
      if (state.room) state.room.taken_cartelas = msg.taken_cartelas;
      if (document.getElementById("lobby-view").classList.contains("active")) {
        renderCartelaGrid();
        document.getElementById("lobby-status").textContent = `${msg.taken_cartelas.length} cartela(s) reserved so far.`;
      }
      break;
    case "countdown_started":
      // The stored server timestamp is authoritative. A delayed socket frame
      // must not make a 60s lobby visibly begin at 40s on the client.
      safeRefreshRoom();
      break;
    case "player_dropped":
      if (msg.player_id === state.playerId) {
        toast(msg.message, "error");
        state.myCards = [];
      }
      break;
    case "number_drawn":
      if (state.room && !state.room.called_numbers.includes(msg.number)) {
        state.room.called_numbers = [...state.room.called_numbers, msg.number];
        if (document.getElementById("game-view").classList.contains("active")) {
          renderCalledNumbers(state.room.called_numbers);
        }
        maybeAutoMark(msg.number);
      }
      break;
    // Anything that changes which SCREEN should be on display - a round
    // starting, being cancelled, someone winning, or ending with no
    // winner - goes through the exact same authoritative path a poll
    // tick or a page reload would take: re-fetch the room and render it
    // from scratch. There is no separate "fast path" rendering here that
    // could ever show something different from what a reload would.
    case "round_cancelled":
      toast(msg.message, "error");
      safeRefreshRoom();
      break;
    case "round_terminated":
      toast(msg.message || "This round was ended by an admin.", "error");
      safeRefreshRoom();
      break;
    case "game_started":
      document.getElementById("countdown-banner").classList.add("hidden");
      safeRefreshRoom();
      break;
    case "winner_announced":
    case "round_ended":
      safeRefreshRoom();
      break;
  }
}

// The results screen (winner, or a no-winner ending) - the single place
// that renders `winner-overlay`, always driven by the authoritative room
// object, never by a WebSocket payload directly. This is what guarantees
// the overlay looks the same whether it appeared via a push message, a
// poll tick, or the page being reloaded mid-round.
async function showResultsScreen(room) {
  document.getElementById("winner-overlay").classList.remove("hidden");
  const winner = room.winners && room.winners.length ? room.winners[room.winners.length - 1] : null;

  if (!winner) {
    // The round ended with nobody winning (pool exhausted / everyone
    // disconnected too long). Every charged stake is refunded the
    // instant the round ends (see the backend's end_round_without_winner)
    // - say so plainly rather than leaving the player to wonder where
    // their stake went.
    document.getElementById("winner-name").textContent = "Round Over";
    document.getElementById("winner-subtitle").textContent =
      room.end_reason === "no_winner_pool_exhausted"
        ? "All 75 numbers were called and nobody got BINGO."
        : "This round ended with no winner.";
    document.getElementById("winner-card").innerHTML = "";
    const payoutEl = document.getElementById("winner-payout");
    payoutEl.textContent = "No winner this round - your stake has been fully refunded.";
    payoutEl.classList.remove("hidden");
    refreshWallet();
    return;
  }

  const isMe = winner.player_id === state.playerId;
  let playerName = "Player";
  if (isMe) {
    playerName = "You";
  } else {
    const p = (room.players || []).find((pl) => pl.id === winner.player_id);
    playerName = p ? p.name : (winner.player_name || "Player");
  }

  const patternMap = {
    "any_line": "a Line, Diagonal, or 4 Corners",
    "any_line_or_corners": "a Line, Diagonal, or 4 Corners",
    "horizontal_line": "a Horizontal Line",
    "vertical_line": "a Vertical Line",
    "diagonal": "a Diagonal Line",
    "four_corners": "4 Corners",
    "full_house": "a Full House",
  };
  const patternName = patternMap[winner.pattern] || (winner.pattern || "").replace(/_/g, " ");
  const patternText = patternName ? ` with ${patternName}` : "";

  document.getElementById("winner-name").textContent = playerName;
  document.getElementById("winner-subtitle").textContent = `got BINGO on Cartela #${winner.cartela_number}${patternText}!`;

  const cardEl = document.getElementById("winner-card");
  cardEl.innerHTML = "";
  // The winner record carries its own grid snapshot (with the winning
  // hits marked) straight from the backend - no separate fetch needed in
  // the normal case. Fall back to the dedicated card endpoint only if an
  // older room somehow lacks it.
  const grid = winner.grid || state.myCards.find((c) => c.cartela_number === winner.cartela_number)?.grid;
  if (grid) {
    cardEl.appendChild(buildCardElement({ grid, cartela_number: winner.cartela_number }, { compact: true }));
  } else if (winner.card_id) {
    try {
      const res = await api(`/api/session/${room.id}/card/${winner.card_id}`);
      if (res && res.grid) {
        cardEl.innerHTML = "";
        cardEl.appendChild(buildCardElement({ grid: res.grid, cartela_number: winner.cartela_number }, { compact: true }));
      }
    } catch (err) {
      console.error("Failed to fetch winner card:", err);
    }
  }

  // The payout was already credited to the wallet the instant the claim
  // was verified (see the backend's claim_bingo handler) - it's always
  // final and known by the time this renders, never estimated.
  const payoutEl = document.getElementById("winner-payout");
  payoutEl.textContent = isMe ? `You won ${winner.payout} ETB!` : `${playerName} won ${winner.payout} ETB`;
  payoutEl.classList.remove("hidden");

  if (isMe) refreshWallet();
}

// Manual close - the ONLY way the results screen ever goes away. There is
// no auto-dismiss timer anywhere: the player decides when they're done
// looking at who won, the card, and the payout breakdown. This is also
// the ONLY thing that ever moves the game on to a new round (see the
// backend's /advance endpoint) - never a timer, never automatic.
async function goToLobby() {
  if (state.isLeavingResults || state.room?.state !== "ended") return;
  state.isLeavingResults = true;
  const closeBtn = document.getElementById("winner-close-btn");
  const closeX = document.getElementById("winner-close-x");
  if (closeBtn) closeBtn.disabled = true;
  if (closeX) closeX.disabled = true;
  try {
    const res = await api(`/api/session/${state.room.id}/advance`, { method: "POST", body: JSON.stringify({ player_id: state.playerId }) });
    document.getElementById("winner-overlay").classList.add("hidden");
    await renderRoom(res.room);
  } catch (e) {
    toast(e.message || "Couldn't return to the lobby - please try again.", "error");
    state.isLeavingResults = false;
  } finally {
    if (closeBtn) closeBtn.disabled = false;
    if (closeX) closeX.disabled = false;
  }
}

function maybeAutoMark(number) {
  // Auto-marking (and the immediate auto-claim it triggers) is an opt-in
  // convenience - it must NEVER touch a player's cards unless they've
  // explicitly turned "Auto Bingo" on. Without this guard every player,
  // toggle or not, silently had their cartelas marked for them.
  if (!state.autoBingo) return;
  if (!state.myCards.length) return;
  let anyChanged = false;
  state.myCards.forEach((card) => {
    let changed = false;
    card.grid.forEach((row) =>
      row.forEach((cell) => {
        if (!cell.free && cell.value === number && !cell.marked) {
          cell.marked = true;
          changed = true;
        }
      })
    );
    if (changed) {
      anyChanged = true;
      maybeAutoClaim(card);
    }
  });
  if (anyChanged && document.getElementById("game-view").classList.contains("active")) {
    renderMyCards();
  }
}

// Count of DISTINCT human players (not cartelas) who have joined the round.
// A single user can hold several cartelas, so we must dedupe by player id -
// otherwise the banner would say "4 players joined" when it's really 1 person
// who picked 4 cartelas.
function uniquePlayerCount() {
  const players = state.room?.players || [];
  if (players.length) return new Set(players.map((p) => p.id)).size;
  // Fallback: count distinct owners implied by reserved cartelas isn't possible
  // from numbers alone, so if we have no player list just report cartela count.
  return state.room?.taken_cartelas?.length || 0;
}

function startCountdownBanner(seconds) {
  clearInterval(state.countdownInterval);
  clearTimeout(state.countdownRefreshTimer);
  setLobbyLocked(false);
  const lockThresholdMs = (state.room?.lobby_lock_seconds ?? 5) * 1000;
  const deadline = Date.now() + Math.max(Number(seconds) || 0, 0) * 1000;
  const banner = document.getElementById("countdown-banner");
  banner.classList.remove("hidden");
  document.getElementById("players-joined-count").textContent = state.room?.taken_cartelas?.length || 0;
  const tick = () => {
    const remainingMs = Math.max(deadline - Date.now(), 0);
    // ceil avoids showing 0 before the actual server deadline.
    document.getElementById("countdown-seconds").textContent = Math.ceil(remainingMs / 1000);
    setLobbyLocked(remainingMs <= lockThresholdMs);
    if (remainingMs > 0) return;
    clearInterval(state.countdownInterval);
    // The server may still be charging several reserved cards. Re-sync now
    // and again shortly after, instead of leaving a stale 0-second lobby
    // visible until the normal multi-second polling interval fires.
    refreshCurrentRoom().catch(() => {});
    state.countdownRefreshTimer = setTimeout(() => refreshCurrentRoom().catch(() => {}), 500);
  };
  tick();
  state.countdownInterval = setInterval(tick, 250);
}

// Fallback so the countdown shows even if the WebSocket `countdown_started`
// message never reaches us (e.g. a web client where the socket dropped, or a
// slow reconnect). Derived purely from the server's `countdown_started_at`
// timestamp, which the API already exposes.
function showCountdownFromServer() {
  const room = state.room;
  if (!room || room.state !== "waiting" || !room.countdown_started_at) return;
  const started = new Date(room.countdown_started_at).getTime();
  if (Number.isNaN(started)) return;
  const nowMs = room.server_time ? new Date(room.server_time).getTime() : Date.now();
  const elapsed = (nowMs - started) / 1000;
  const remaining = Math.max(room.countdown_seconds - elapsed, 0);
  startCountdownBanner(remaining);
}

// ---------------------------------------------------------------------
// Deposit modal
// ---------------------------------------------------------------------
function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
function closeModal(id) { document.getElementById(id).classList.add("hidden"); }

/** Logo for a payment method, matched by key/name. Falls back to a plain
 * emoji badge for any method that isn't Telebirr / CBE Birr. */
function getMethodLogo(method) {
  const key = (method?.key || "").toLowerCase();
  const name = (method?.name || "").toLowerCase();
  if (key.includes("tele") || name.includes("tele")) return "/static/img/payment/telebirr.png";
  if (key.includes("cbe") || name.includes("cbe")) return "/static/img/payment/cbebirr.png";
  return null;
}

/** Builds a method-card button (logo + name) used by both the deposit and
 * withdraw method pickers. */
function buildMethodCard(method, label, onSelect) {
  const btn = document.createElement("button");
  btn.className = "method-card";
  btn.type = "button";

  const logoUrl = getMethodLogo(method);
  if (logoUrl) {
    const img = document.createElement("img");
    img.className = "method-card-logo";
    img.src = logoUrl;
    img.alt = label;
    btn.appendChild(img);
  } else {
    const placeholder = document.createElement("span");
    placeholder.className = "method-card-logo placeholder";
    placeholder.textContent = "💳";
    btn.appendChild(placeholder);
  }

  const nameSpan = document.createElement("span");
  nameSpan.textContent = label;
  btn.appendChild(nameSpan);

  const check = document.createElement("span");
  check.className = "method-card-check";
  check.textContent = "✓";
  btn.appendChild(check);

  btn.addEventListener("click", onSelect);
  return btn;
}

async function openDepositModal() {
  try {
    await loadPaymentMethods();
  } catch (e) {
    toast("Couldn't load payment methods - try again.", "error");
    return;
  }
  const list = document.getElementById("deposit-methods");
  list.innerHTML = "";
  const methods = state.paymentMethods.filter((m) => m.supports_deposit);

  if (methods.length === 0) {
    const p = document.createElement("p");
    p.className = "muted small";
    p.textContent = "No payment methods are configured yet - please contact support.";
    list.appendChild(p);
  } else {
    const groups = {};
    methods.forEach(m => {
      if (!groups[m.name]) groups[m.name] = [];
      groups[m.name].push(m);
    });

    Object.keys(groups).sort().forEach(name => {
      const group = groups[name];
      const btn = buildMethodCard(group[0], name, () => {
        document.querySelectorAll("#deposit-methods .method-card").forEach(b => b.classList.remove("selected"));
        btn.classList.add("selected");
        if (group.length === 1) {
          selectDepositMethod(group[0].key);
        } else {
          showDepositAccountSelector(name, group);
        }
      });
      list.appendChild(btn);
    });
  }
  document.getElementById("deposit-account-info").classList.add("hidden");
  document.getElementById("deposit-amount").value = "";
  if (document.getElementById("deposit-sms-text")) {
    const smsEl = document.getElementById("deposit-sms-text");
    smsEl.value = "";
    autoGrowTextarea(smsEl);
  }
  document.getElementById("deposit-screenshot").value = "";
  document.getElementById("deposit-screenshot-preview").classList.add("hidden");
  state.depositScreenshotDataUrl = null;
  try {
    const limits = await api(`/api/wallet/${state.playerId}/limits`);
    document.getElementById("deposit-limits").textContent = `Min ${limits.min_deposit} ETB - Max ${limits.max_deposit} ETB`;
  } catch (e) { /* non-fatal */ }
  openModal("deposit-modal");
}

function selectDepositMethod(key) {
  state.selectedDepositMethod = key;
  const method = state.paymentMethods.find((m) => m.key === key);
  const box = document.getElementById("deposit-account-info");
  if (method) {
    box.innerHTML = "";

    const logoUrl = getMethodLogo(method);
    if (logoUrl) {
      const img = document.createElement("img");
      img.className = "account-info-logo";
      img.src = logoUrl;
      img.alt = method.name;
      box.appendChild(img);
    }

    const body = document.createElement("div");
    body.className = "account-info-body";

    const nameStrong = document.createElement("span");
    nameStrong.className = "account-info-name";
    nameStrong.textContent = method.name;
    body.appendChild(nameStrong);

    const row1 = document.createElement("div");
    row1.className = "account-info-row";
    row1.appendChild(document.createTextNode(`Name: ${method.account_holder || "N/A"}`));
    body.appendChild(row1);

    const row2 = document.createElement("div");
    row2.className = "account-info-row";
    row2.appendChild(document.createTextNode("Number: "));
    const copySpan = document.createElement("span");
    copySpan.className = "copyable";
    copySpan.dataset.copy = method.account_info;
    copySpan.title = "Tap to copy";
    copySpan.textContent = `${method.account_info} 📋`;
    row2.appendChild(copySpan);
    body.appendChild(row2);

    if (method.instructions) {
      const instrSpan = document.createElement("div");
      instrSpan.className = "muted small";
      instrSpan.style.marginTop = "4px";
      instrSpan.textContent = method.instructions;
      body.appendChild(instrSpan);
    }

    box.appendChild(body);
    box.classList.remove("hidden");
    wireCopyableElements(box);
  }
}

/** Any element with data-copy="<value>" becomes tap-to-copy with a
 * "Copied!" confirmation toast - used for every payment account number
 * shown anywhere in the app. */
function wireCopyableElements(root) {
  root.querySelectorAll("[data-copy]").forEach((el) => {
    el.addEventListener("click", async () => {
      const value = el.dataset.copy;
      try {
        await navigator.clipboard.writeText(value);
      } catch (e) {
        // Clipboard API unavailable (older in-app browsers) - fall back
        // to a temporary selectable text field.
        const tmp = document.createElement("textarea");
        tmp.value = value;
        tmp.style.position = "fixed";
        tmp.style.opacity = "0";
        document.body.appendChild(tmp);
        tmp.select();
        try { document.execCommand("copy"); } catch (e2) { /* give up silently */ }
        document.body.removeChild(tmp);
      }
      toast("Copied!", "success");
    });
  });
}

function wireDepositScreenshotInput() {
  document.getElementById("deposit-screenshot")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 6 * 1024 * 1024) {
      toast("Screenshot is too large (max 6MB).", "error");
      e.target.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.depositScreenshotDataUrl = reader.result;
      const preview = document.getElementById("deposit-screenshot-preview");
      preview.src = reader.result;
      preview.classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  });
}

/** Grows a textarea's height to fit its content instead of scrolling
 * internally - used for the deposit SMS box since pasted SMS text
 * varies a lot in length. */
function autoGrowTextarea(el) {
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight}px`;
}

function wireAutoGrowTextareas() {
  const el = document.getElementById("deposit-sms-text");
  if (!el) return;
  const grow = () => autoGrowTextarea(el);
  el.addEventListener("input", grow);
  el.addEventListener("paste", () => setTimeout(grow, 0));
  // Reset height whenever the deposit modal opens so it doesn't carry
  // over a tall size from a previous submission.
  grow();
}

async function submitDeposit() {
  const amount = Number(document.getElementById("deposit-amount").value);
  const smsText = document.getElementById("deposit-sms-text")?.value?.trim();

  if (!state.selectedDepositMethod) return toast("Choose a payment method first", "error");
  if (!amount) return toast("Enter an amount", "error");
  if (!smsText) return toast("Please paste the transaction SMS message - it's required.", "error");
  if (!state.depositScreenshotDataUrl) {
    return toast("Please attach a screenshot of your transaction - it's required to submit a deposit.", "error");
  }
  const btn = document.getElementById("deposit-submit-btn");
  btn.disabled = true;
  try {
    const res = await api(`/api/wallet/${state.playerId}/deposit`, {
      method: "POST",
      body: JSON.stringify({
        amount,
        payment_method: state.selectedDepositMethod,
        sms_text: smsText,
        screenshot_base64: state.depositScreenshotDataUrl,
      }),
    });
    toast(res.message, "success");
    closeModal("deposit-modal");
  } catch (e) {
    toast(e.message, "error");
  } finally {
    btn.disabled = false;
  }
}

// ---------------------------------------------------------------------
// Withdraw modal
// ---------------------------------------------------------------------
async function openWithdrawModal() {
  try {
    await loadPaymentMethods();
  } catch (e) {
    toast("Couldn't load payment methods - try again.", "error");
    return;
  }
  try {
    const res = await api(`/api/wallet/${state.playerId}/withdrawal-accounts`);
    state.withdrawAccounts = res.accounts || {};
  } catch (e) {
    state.withdrawAccounts = {};
  }
  const list = document.getElementById("withdraw-methods");
  list.innerHTML = "";
  const methods = state.paymentMethods.filter((m) => m.supports_withdrawal);

  if (methods.length === 0) {
    const p = document.createElement("p");
    p.className = "muted small";
    p.textContent = "No withdrawal methods are configured yet - please contact support.";
    list.appendChild(p);
  } else {
    methods.forEach(m => {
      const btn = buildMethodCard(m, m.name, () => {
        document.querySelectorAll("#withdraw-methods .method-card").forEach(b => b.classList.remove("selected"));
        btn.classList.add("selected");
        selectWithdrawMethod(m.key);
      });
      list.appendChild(btn);
    });
  }
  document.getElementById("withdraw-address-step").classList.remove("hidden");
  document.getElementById("withdraw-form-step").classList.add("hidden");
  try {
    const [limits, wallet] = await Promise.all([
      api(`/api/wallet/${state.playerId}/limits`),
      api(`/api/wallet/${state.playerId}`),
    ]);
    document.getElementById("withdraw-limits").textContent =
      `Withdrawable (winnings only): ${wallet.won_balance} ETB · Min ${limits.min_withdrawal} ETB · Max ${limits.max_withdrawal} ETB. ` +
      `Deposited funds are playable but not withdrawable.`;
  } catch (e) { /* non-fatal */ }
  openModal("withdraw-modal");
}

function showDepositAccountSelector(name, accounts) {
  const box = document.getElementById("deposit-account-info");
  box.innerHTML = "";
  box.classList.remove("hidden");
  box.style.display = "block";

  const title = document.createElement("p");
  title.className = "small muted";
  title.style.marginBottom = "8px";
  title.textContent = `Choose which ${name} account to pay:`;
  box.appendChild(title);

  const grid = document.createElement("div");
  grid.style.display = "grid";
  grid.style.gap = "8px";

  accounts.forEach(m => {
    const btn = document.createElement("button");
    btn.className = "secondary-btn";
    btn.style.margin = "0";
    btn.style.fontSize = "0.85rem";
    btn.style.padding = "10px";
    btn.style.textAlign = "left";
    btn.textContent = `${m.account_holder} (${m.account_info})`;
    btn.addEventListener("click", () => {
      box.style.display = "flex";
      selectDepositMethod(m.key);
    });
    grid.appendChild(btn);
  });
  box.appendChild(grid);
}

function selectWithdrawMethod(key) {
  state.selectedWithdrawMethod = key;
  const method = state.paymentMethods.find((m) => m.key === key);
  document.getElementById("withdraw-method-name").textContent = method?.name || "payment";
  const existing = state.withdrawAccounts[key];
  document.getElementById("withdraw-address").value = existing || "";
  document.getElementById("withdraw-form-step").classList.toggle("hidden", !existing);
}

async function saveWithdrawAddress() {
  if (!state.selectedWithdrawMethod) return toast("Choose a method first", "error");
  const address = document.getElementById("withdraw-address").value.trim();
  if (!address) return toast("Enter your account number", "error");
  try {
    await api(`/api/wallet/${state.playerId}/withdrawal-accounts`, {
      method: "POST",
      body: JSON.stringify({ method_key: state.selectedWithdrawMethod, address }),
    });
    state.withdrawAccounts[state.selectedWithdrawMethod] = address;
    document.getElementById("withdraw-form-step").classList.remove("hidden");
    toast("Address saved", "success");
  } catch (e) {
    toast(e.message, "error");
  }
}

async function submitWithdrawal() {
  const amount = Number(document.getElementById("withdraw-amount").value);
  const legalName = document.getElementById("withdraw-legal-name").value.trim();
  if (!state.selectedWithdrawMethod) return toast("Choose a method first", "error");
  if (!amount) return toast("Enter an amount", "error");
  if (!legalName) return toast("Enter your full legal name", "error");
  try {
    const res = await api(`/api/wallet/${state.playerId}/withdraw`, {
      method: "POST",
      body: JSON.stringify({ amount, payment_method: state.selectedWithdrawMethod, legal_name: legalName }),
    });
    toast(res.message, "success");
    closeModal("withdraw-modal");
    refreshWallet();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---------------------------------------------------------------------
// History modal
// ---------------------------------------------------------------------
async function openHistoryModal() {
  const res = await api(`/api/wallet/${state.playerId}/transactions`);
  const list = document.getElementById("history-list");
  list.innerHTML = "";
  if (res.transactions.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No transactions yet.";
    list.appendChild(p);
  } else {
    const frag = document.createDocumentFragment();
    res.transactions.forEach((t) => {
      const row = document.createElement("div");
      row.className = "history-row";

      const type = document.createElement("span");
      type.textContent = t.type.replace(/_/g, " ");

      const amt = document.createElement("span");
      amt.className = t.amount >= 0 ? "positive" : "negative";
      amt.textContent = `${t.amount >= 0 ? "+" : ""}${t.amount} ETB`;

      const status = document.createElement("span");
      status.className = "muted small";
      status.textContent = t.status;

      row.append(type, amt, status);
      frag.appendChild(row);
    });
    list.appendChild(frag);
  }
  openModal("history-modal");
}

// ---------------------------------------------------------------------
// Profile drawer
// ---------------------------------------------------------------------
function getSupportLink() {
  const contact = state.supportContact || "@safari_support_1";
  if (contact.startsWith("@")) {
    return `https://t.me/${contact.substring(1)}`;
  }
  if (contact.startsWith("http://") || contact.startsWith("https://")) {
    return contact;
  }
  return `https://t.me/${contact}`;
}

function openProfileDrawer() {
  document.getElementById("profile-backdrop").classList.remove("hidden");
  document.getElementById("profile-drawer").classList.add("open");
  updateLinkTelegramVisibility();
  populateProfileDrawer();
}

function closeProfileDrawer() {
  document.getElementById("profile-backdrop").classList.add("hidden");
  document.getElementById("profile-drawer").classList.remove("open");
}

// ---------------------------------------------------------------------
// Link Telegram Account (for players using the web version outside
// Telegram) - see /api/link/* in the backend and _complete_account_link
// in telegram_bot.py for the other half of this flow.
// ---------------------------------------------------------------------
function updateLinkTelegramVisibility() {
  const row = document.getElementById("link-telegram-row");
  const linkedRow = document.getElementById("link-telegram-linked-row");
  if (!row || !linkedRow) return;

  if (tg?.initData) {
    // Real Telegram session - inherently already "linked", nothing to show.
    row.classList.add("hidden");
    linkedRow.classList.add("hidden");
    return;
  }

  if (state.playerId?.startsWith("tg_")) {
    row.classList.add("hidden");
    linkedRow.classList.remove("hidden");
  } else {
    row.classList.remove("hidden");
    linkedRow.classList.add("hidden");
  }
}

let linkPollTimer = null;

function openLinkTelegramModal() {
  // Always reset to the starting step when opened.
  document.getElementById("link-telegram-start").classList.remove("hidden");
  document.getElementById("link-telegram-pending").classList.add("hidden");
  document.getElementById("link-telegram-success").classList.add("hidden");
  const statusEl = document.getElementById("link-telegram-status");
  statusEl.innerHTML = '<span class="link-telegram-spinner"></span> Waiting for confirmation...';
  clearInterval(linkPollTimer);
  openModal("link-telegram-modal");
}

async function generateLinkCode() {
  const btn = document.getElementById("link-telegram-generate-btn");
  btn.disabled = true;
  btn.textContent = "Generating...";
  try {
    const res = await api("/api/link/create", {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId }),
    });
    document.getElementById("link-telegram-code").textContent = res.code;

    const openBtn = document.getElementById("link-telegram-open-btn");
    const hint = document.getElementById("link-telegram-manual-hint");
    if (res.deep_link) {
      openBtn.href = res.deep_link;
      openBtn.classList.remove("hidden");
      hint.textContent = `Or send /link ${res.code} to the bot manually.`;
    } else {
      openBtn.classList.add("hidden");
      hint.textContent = `Open our Telegram bot and send: /link ${res.code}`;
    }

    document.getElementById("link-telegram-start").classList.add("hidden");
    document.getElementById("link-telegram-pending").classList.remove("hidden");
    startLinkPolling(res.code);
  } catch (e) {
    toast(e.message || "Couldn't generate a code - please try again.", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Code";
  }
}

function startLinkPolling(code) {
  clearInterval(linkPollTimer);
  linkPollTimer = setInterval(async () => {
    if (document.getElementById("link-telegram-modal").classList.contains("hidden")) {
      clearInterval(linkPollTimer);
      return;
    }
    let res;
    try {
      res = await api(`/api/link/status/${code}`);
    } catch (e) {
      return; // transient network hiccup - next tick retries
    }
    if (res.status === "linked") {
      clearInterval(linkPollTimer);
      await completeAccountLink(res);
    } else if (res.status === "expired") {
      clearInterval(linkPollTimer);
      document.getElementById("link-telegram-status").innerHTML =
        "⚠️ Code expired - close this and generate a new one.";
    }
  }, 3000);
}

async function completeAccountLink(res) {
  localStorage.setItem("ethio_bingo_linked_player_id", res.player_id);
  localStorage.setItem("ethio_bingo_web_session_token", res.session_token);
  state.playerId = res.player_id;
  state.webSessionToken = res.session_token;
  state.telegramId = res.player_id.replace(/^tg_/, "");

  document.getElementById("link-telegram-pending").classList.add("hidden");
  document.getElementById("link-telegram-success").classList.remove("hidden");
  updateLinkTelegramVisibility();

  // Everything from here on (wallet, session, profile fields) needs to
  // reflect the newly-linked identity, not the old anonymous one.
  await Promise.all([refreshWallet(), bootstrapSession()]);
  populateProfileDrawer();
  toast("Telegram account linked!", "success");

  setTimeout(() => closeModal("link-telegram-modal"), 1800);
}

async function populateProfileDrawer() {
  const fields = document.getElementById("profile-fields");
  fields.innerHTML = "";
  const loadingMsg = document.createElement("p");
  loadingMsg.className = "muted small";
  loadingMsg.textContent = "Loading...";
  fields.appendChild(loadingMsg);

  const tgUser = tg?.initDataUnsafe?.user;
  let profile = null;
  try {
    profile = await api(`/api/profile/${state.playerId}`);
  } catch (e) {
    fields.innerHTML = "";
    const errorMsg = document.createElement("p");
    errorMsg.className = "muted small";
    errorMsg.textContent = isIdentityError(e)
      ? "Session needs refresh — close and reopen the app from Telegram."
      : "Profile info unavailable — it will update automatically.";
    fields.appendChild(errorMsg);
    // Silently retry in the background — no button, no friction.
    setTimeout(() => populateProfileDrawer(), 8000);
    return;
  }

  fields.innerHTML = "";
  const frag = document.createDocumentFragment();

  // Helper to build a section
  const addSection = (title, items) => {
    const head = document.createElement("div");
    head.className = "profile-section-title";
    head.textContent = title;
    frag.appendChild(head);

    const group = document.createElement("div");
    group.className = "profile-group";
    items.forEach(([label, value, extraClass]) => {
      const field = document.createElement("div");
      field.className = "profile-field";
      const lbl = document.createElement("span");
      lbl.className = "label";
      lbl.textContent = label;
      const val = document.createElement("span");
      val.className = "value" + (extraClass ? ` ${extraClass}` : "");
      val.textContent = value;
      field.append(lbl, val);
      group.appendChild(field);
    });
    frag.appendChild(group);
  };

  addSection("Identity", [
    ["Name", tgUser ? [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") : profile.display_name || "-"],
    ["Username", tgUser?.username ? `@${tgUser.username}` : "-"],
    ["User ID", String(tgUser?.id || profile.telegram_id || "-")],
  ]);

  addSection("Account", [
    ["Contact", profile.phone_number || "Not shared"],
    ["Status", profile.is_registered ? "Registered" : "Unregistered", profile.is_registered ? "success" : ""],
  ]);

  addSection("Wallet", [
    ["Total Balance", `${profile.balance} ETB`, "highlight"],
    ["Withdrawable", `${profile.won_balance} ETB`, "success"],
    ["Bonus Credit", `${profile.bonus_balance} ETB`],
    ["Lifetime In", `${profile.lifetime_deposited} ETB`],
  ]);

  fields.appendChild(frag);
}

async function openReferralModal() {
  openModal("referral-modal");
  const content = document.getElementById("referral-modal-content");
  content.innerHTML = '<div class="loader" style="margin: 2rem auto;"></div>';

  try {
    const ref = await api(`/api/referral-link/${state.playerId}`);
    content.innerHTML = "";

    // Stats row
    const statsRow = document.createElement("div");
    statsRow.className = "referral-stats-row";
    statsRow.innerHTML = `
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.total_invited || 0}</span>
        <span class="ref-stat-lbl">Total Invited</span>
      </div>
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.referral_count}/${ref.max_referrals}</span>
        <span class="ref-stat-lbl">Paid Invites</span>
      </div>
      <div class="ref-stat">
        <span class="ref-stat-val">${ref.bonus_per_referral} ETB</span>
        <span class="ref-stat-lbl">Per Invite</span>
      </div>
    `;
    content.appendChild(statsRow);

    if (true) { // Always show referral link and share button so users can always share their link (Issue 2)
      // Referral link copy area
      const label = document.createElement("label");
      label.className = "field-label";
      label.textContent = "Your Referral Link";

      const linkWrap = document.createElement("div");
      linkWrap.className = "referral-link-wrap";

      const linkInput = document.createElement("input");
      linkInput.type = "text";
      linkInput.readOnly = true;
      linkInput.className = "referral-link-input";
      linkInput.value = ref.referral_link;

      const copyBtn = document.createElement("button");
      copyBtn.className = "referral-copy-btn";
      copyBtn.textContent = "Copy";

      copyBtn.addEventListener("click", async () => {
        try {
          if (navigator.clipboard) {
            await navigator.clipboard.writeText(ref.referral_link);
          } else {
            linkInput.select();
            document.execCommand("copy");
          }
          copyBtn.textContent = "Copied!";
          setTimeout(() => { copyBtn.textContent = "Copy"; }, 2000);
          toast("Copied!", "success");
        } catch (_) {
          toast("Could not copy", "error");
        }
      });

      linkWrap.append(linkInput, copyBtn);
      content.append(label, linkWrap);

      // Share via Telegram button
      const shareBtn = document.createElement("button");
      shareBtn.className = "referral-share-btn";
      shareBtn.textContent = "📤 Share via Telegram";
      shareBtn.addEventListener("click", () => {
        const freeCredit = ref.free_credit_amount || 50;
        const shareText = `🎮 Join me on Safari Games! 🎪\n\nI'm playing Ethio Bingo, the ultimate live 75-ball bingo game! Play with real people, win awesome payouts, and claim your ${freeCredit} ETB FREE welcome credit immediately! 💰\n\n👇 TAP HERE TO PLAY NOW AND CLAIM YOUR FREE CREDIT! 👇`;
        const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(ref.referral_link)}&text=${encodeURIComponent(shareText)}`;
        if (tg?.openTelegramLink) {
          tg.openTelegramLink(shareUrl);
        } else {
          window.open(shareUrl, "_blank");
        }
      });
      content.appendChild(shareBtn);
    }
    if (ref.slots_remaining <= 0) {
      const maxMsg = document.createElement("p");
      maxMsg.className = "muted small";
      maxMsg.style.textAlign = "center";
      maxMsg.style.marginTop = "1rem";
      maxMsg.textContent = `You've reached the maximum of ${ref.max_referrals} referrals. Well done! 🎉`;
      content.appendChild(maxMsg);
    }
  } catch (err) {
    content.innerHTML = `<p class="muted small" style="text-align: center; padding: 1rem 0;">Failed to load referral stats. Please make sure you are registered through the Telegram bot first.</p>`;
  }
}

function openSupport() {
  const link = getSupportLink();
  if (tg?.openTelegramLink) {
    tg.openTelegramLink(link);
  } else {
    window.open(link, "_blank");
  }
}

// ---------------------------------------------------------------------
// Wire up
// ---------------------------------------------------------------------
function wireEvents() {
  // The full wallet/profile UI (deposit, withdraw, history, referral,
  // linking a Telegram account) moved to the game-selection hub (/app) -
  // it's account-level, not Bingo-specific, and the profile button now
  // lives only in that hub's header. The listeners below that reference
  // profile-btn/deposit-modal/etc. are harmless no-ops here (every one
  // uses `?.`, so a missing element just means "nothing to wire") - kept
  // as-is rather than stripped out under time pressure, since ripping out
  // battle-tested payment-flow code is exactly the kind of edit that
  // deserves its own careful pass, not a rushed one bundled into a
  // routing change. TODO: once the hub is verified working end-to-end,
  // delete the now-dead deposit/withdraw/history/referral/link-telegram
  // function bodies from this file entirely.
  document.getElementById("game-select-btn")?.addEventListener("click", () => {
    window.location.href = "/app";
  });

  // Profile drawer: open/close
  document.getElementById("profile-btn")?.addEventListener("click", openProfileDrawer);
  document.getElementById("profile-close-btn")?.addEventListener("click", closeProfileDrawer);
  document.getElementById("profile-backdrop")?.addEventListener("click", closeProfileDrawer);

  // Deposit & Withdraw are now inside the profile drawer
  document.getElementById("profile-deposit-btn")?.addEventListener("click", () => {
    closeProfileDrawer();
    openDepositModal();
  });
  document.getElementById("profile-withdraw-btn")?.addEventListener("click", () => {
    closeProfileDrawer();
    openWithdrawModal();
  });
  document.getElementById("profile-referral-btn")?.addEventListener("click", () => {
    closeProfileDrawer();
    openReferralModal();
  });
  document.getElementById("link-telegram-row")?.addEventListener("click", () => {
    closeProfileDrawer();
    openLinkTelegramModal();
  });
  document.getElementById("link-telegram-generate-btn")?.addEventListener("click", generateLinkCode);

  document.getElementById("support-btn")?.addEventListener("click", openSupport);
  // Refresh buttons are removed — the game is fully real-time via WebSocket
  // and the fast polling fallback. No manual refresh needed.
  document.getElementById("balance-btn")?.addEventListener("click", openHistoryModal);
  document.getElementById("deposit-submit-btn")?.addEventListener("click", submitDeposit);
  document.getElementById("save-address-btn")?.addEventListener("click", saveWithdrawAddress);
  document.getElementById("withdraw-submit-btn")?.addEventListener("click", submitWithdrawal);
  document.querySelectorAll(".modal-close").forEach((btn) =>
    btn.addEventListener("click", () => closeModal(btn.dataset.close))
  );
  document.getElementById("rooms-btn")?.addEventListener("click", () => {
    // Only block navigation if the user has active cards in a running game.
    // If they have no cards (e.g. they joined a running room as a spectator,
    // or just browsed in), let them go back freely.
    if (state.room?.state === "running" && state.myCards?.length > 0) {
      toast("ይህ ዙር ካለቀ በኋላ ክፍል መቀየር ይችላሉ።", "info");
      return;
    }
    switchToTrackSelect();
  });
  document.getElementById("winner-close-btn")?.addEventListener("click", goToLobby);
  document.getElementById("winner-close-x")?.addEventListener("click", goToLobby);
  wireDepositScreenshotInput();
  wireAutoGrowTextareas();
  document.getElementById("auto-bingo-toggle")?.addEventListener("change", async (e) => {
    state.autoBingo = e.target.checked;
    if (state.autoBingo && state.room) {
      // Catch up on every number already called while the toggle was off -
      // maybeAutoMark is a no-op unless state.autoBingo is true, so nothing
      // marked itself until this moment.
      (state.room.called_numbers || []).forEach((n) => maybeAutoMark(n));
      renderMyCards();
    }
    try {
      await api(`/api/player/${state.playerId}/auto-bingo`, {
        method: "POST",
        body: JSON.stringify({ enabled: state.autoBingo }),
      });
    } catch (e) { /* preference just won't persist this tick */ }
  });
}

async function main() {
  try {
    initIdentity();
    wireEvents();
    document.getElementById("top-bar").classList.remove("hidden");
    await Promise.all([refreshWallet(), loadPrefs()]);
    try {
      const limits = await api(`/api/wallet/${state.playerId}/limits`);
      state.supportContact = limits.support_contact || "@safari_support_1";
    } catch (e) {
      state.supportContact = "@safari_support_1";
    }
    await switchToTrackSelect();
    startPolling();
    setInterval(refreshWallet, 8000);
  } catch (e) {
    console.error(e);
    showLoadError(e);
  }
}

function showLoadError(e) {
  const view = document.getElementById("loading-view");
  view.innerHTML = "";

  const icon = document.createElement("p");
  icon.style.fontSize = "2.5rem";
  icon.textContent = "⚠️";

  const title = document.createElement("h3");
  title.style.marginBottom = "0.5rem";
  title.textContent = "Failed to load the game";

  const msg = document.createElement("p");
  msg.className = "muted small";
  msg.style.maxWidth = "320px";
  msg.style.textAlign = "center";
  msg.style.wordBreak = "break-word";
  msg.textContent = (e && e.message) || e;

  const btn = document.createElement("button");
  btn.id = "retry-btn";
  btn.className = "primary-btn";
  btn.style.marginTop = "1rem";
  btn.style.maxWidth = "200px";
  btn.textContent = "Retry";
  btn.addEventListener("click", () => location.reload());

  view.append(icon, title, msg, btn);
}

main();
