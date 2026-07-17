// Safric Bingo - Mini App frontend
// One live global session: pick a cartela (free), watch others join in
// real time, 30s countdown, then everyone reserved gets charged and the
// round starts together - even a single player is enough.
//
// Reliability note: WebSocket push is the primary channel for live
// updates, but Telegram's in-app browser (and some proxies) can drop or
// throttle long-lived sockets without a clean disconnect event. Rather
// than betting the whole game on the socket, a lightweight poll
// (`pollSession`) re-fetches session state every few seconds as a safety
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
  room: null,
  myCards: [], // up to `room.cards_per_player` cartelas (optional 2nd cartela)
  cardsPerPlayer: null, // populated from room data
  ws: null,
  autoBingo: false,
  paymentMethods: [],
  withdrawAccounts: {},
  selectedDepositMethod: null,
  selectedWithdrawMethod: null,
  depositScreenshotDataUrl: null,
  countdownInterval: null,
  countdownRemaining: null,
  pollTimer: null,
  claimedCardIds: new Set(),
  supportContact: "@safari_support_1",
  celebrating: false,
  // Room id whose winner overlay the player already closed manually - lets
  // us show the "waiting for next round" lobby state instead of
  // re-popping the same celebration for the rest of the (short) window
  // where the backend still considers that round "the" active session.
  dismissedWinnerRoomId: null,
};

// A room counts as "celebrating a winner" once a claim has been paid out
// (winners recorded), for as long as the backend keeps it as the active
// session ("finishing", and briefly "finished" right after). Used by both
// the initial session load and the polling fallback so a winner is never
// silently skipped, regardless of which one first observes the state.
function roomIsCelebratingWinner(room) {
  return (
    !!room &&
    (room.state === "finishing" || room.state === "finished") &&
    Array.isArray(room.winners) &&
    room.winners.length > 0
  );
}

// ---------------------------------------------------------------------
// BINGO letter formatting - standard 75-ball ranges, matching the column
// layout the backend already generates cards with (CardGenerator):
// B 1-15, I 16-30, N 31-45, G 46-60, O 61-75.
// ---------------------------------------------------------------------
const BINGO_LETTERS = ["B", "I", "N", "G", "O"];
const BINGO_COLUMN_SIZE = 15;
const BINGO_MIN_BALL = 1;
const BINGO_MAX_BALL = 75;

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
  } else {
    let id = localStorage.getItem("ethio_bingo_web_id");
    if (!id) {
      id = `web_${crypto.randomUUID()}`;
      localStorage.setItem("ethio_bingo_web_id", id);
    }
    state.playerId = id;
  }
}

// ---------------------------------------------------------------------
// View + toast helpers
// ---------------------------------------------------------------------
function showView(id) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById(id)?.classList.add("active");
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
  // Telegram's own signed initData string - the backend verifies this
  // cryptographically to confirm the caller really is the Telegram user
  // behind `state.playerId`, rather than trusting a bare id. Omitted for
  // web-only (non-Telegram) sessions, which have no signature to send.
  if (tg?.initData) headers["X-Telegram-Init-Data"] = tg.initData;
  const res = await fetch(`${API}${path}`, { ...options, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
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
// ---------------------------------------------------------------------
function renderCartelaGrid() {
  const grid = document.getElementById("cartela-grid");
  grid.innerHTML = "";
  const taken = new Set(state.room?.taken_cartelas || []);
  const players = state.room?.players || [];
  const takenBy = {};
  players.forEach((p) => (takenBy[p.cartela_number] = p));
  const atLimit = state.myCards.length >= state.cardsPerPlayer;
  const maxNum = state.room?.cartela_max || state.room?.number_range_max || 250;

  const frag = document.createDocumentFragment();
  for (let n = 1; n <= maxNum; n++) {
    const btn = document.createElement("button");
    btn.className = "cartela-cell";
    btn.textContent = n;
    const mine = takenBy[n]?.id === state.playerId;
    if (mine) btn.classList.add("mine");
    else if (taken.has(n)) btn.classList.add("taken");
    btn.disabled = (taken.has(n) && !mine) || (!mine && atLimit);
    btn.title = mine
      ? "Your cartela"
      : taken.has(n)
        ? `Taken by ${takenBy[n]?.name || "another player"}`
        : atLimit
          ? `You already have ${state.cardsPerPlayer} cartelas this round`
          : "Tap to reserve";
    btn.addEventListener("click", () => onPickCartela(n, btn));
    frag.appendChild(btn);
  }
  grid.appendChild(frag);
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
  // optimistically so the user sees instant feedback.
  if (!btn) return;
  if (btn.disabled) return;
  btn.disabled = true;
  btn.classList.add("mine", "pending");

  try {
    const result = await api(`/api/session/${state.room.id}/select-cartela`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, cartela_number: n }),
    });
    state.myCards.push(result.card);
    state.room = { ...state.room, ...result.room };
    renderCartelaPreview();
    renderCartelaGrid();
    connectWebSocket();
    startPolling();
  } catch (e) {
    // Revert optimistic state on failure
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
    await loadSession();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ---------------------------------------------------------------------
// Session / game loop
// ---------------------------------------------------------------------
async function loadSession() {
  const room = await api("/api/session");
  const wasRunning = state.room?.state === "running";
  state.room = room;
  state.cardsPerPlayer = room.cards_per_player || 2;

  if (room.state === "waiting") {
    showView("lobby-view");
    const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
    state.myCards = cardsRes.cards;
    renderCartelaPreview();
    renderCartelaGrid();
    const uniquePlayers = new Set(room.players.map((p) => p.id)).size;
    document.getElementById("lobby-status").textContent = uniquePlayers
      ? `${uniquePlayers} player(s) have reserved a cartela.`
      : "Be the first to pick a cartela and the round will begin.";
    // Show the lobby countdown immediately (works with or without WebSocket).
    showCountdownFromServer();
  } else if (room.state === "running") {
    const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
    if (cardsRes.cards.length) {
      state.myCards = cardsRes.cards;
      state.claimedCardIds = new Set();
      showView("game-view");
      renderGameScreen();
    } else {
      // Not part of this round - show a rich waiting screen with live game info.
      showWaitingScreen(room);
    }
  } else if (roomIsCelebratingWinner(room) && room.id !== state.dismissedWinnerRoomId) {
    // A winner celebration is in progress (or was just recorded) - show
    // it instead of yanking the player to the lobby. This is exactly the
    // path taken when the app is reloaded/reopened mid-celebration (very
    // common in Telegram's WebView, which frequently suspends and resumes
    // the page), so it must never be skipped.
    try {
      const cardsRes = await api(`/api/session/${room.id}/my-cards?player_id=${state.playerId}`);
      state.myCards = cardsRes.cards;
    } catch (e) { /* not fatal - the overlay can still fetch the winning card by id */ }
    showWinnerFromRoom(room);
  } else {
    // Already-dismissed celebration / any other transient state - fall
    // back to lobby view; the next poll/ws message will move on once a
    // fresh round exists.
    showView("lobby-view");
    if (wasRunning || roomIsCelebratingWinner(room)) {
      document.getElementById("lobby-status").textContent = "Round ended - waiting for the next one to open.";
    }
  }
  connectWebSocket();
  startPolling();
}

function renderGameScreen() {
  document.getElementById("prize-pool").textContent = state.room.prize_pool;
  renderCalledNumbers(state.room.called_numbers || []);
  renderMyCards();
}

/** Renders a rich, informative screen for users who joined while a game was already running. */
function showWaitingScreen(room) {
  showView("waiting-view");

  const calledCount = (room.called_numbers || []).length;
  const playerCount = new Set((room.players || []).map((p) => p.id)).size;
  const prizePool   = room.prize_pool || 0;

  const numEl    = document.getElementById("wait-numbers-called");
  const prizeEl  = document.getElementById("wait-prize-pool");
  const playerEl = document.getElementById("wait-players");

  if (numEl)    numEl.textContent    = calledCount;
  if (prizeEl)  prizeEl.textContent  = `${prizePool} ETB`;
  if (playerEl) playerEl.textContent = playerCount;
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
  if (!card || state.claimedCardIds.has(card.id)) return;
  try {
    const result = await api(`/api/session/${state.room.id}/claim`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, card_id: card.id }),
    });
    if (result.valid) {
      state.claimedCardIds.add(card.id);
      document.getElementById("game-message").textContent =
        `🎉 BINGO on Cartela #${card.cartela_number}! You won ${result.payout} ETB!`;
      refreshWallet();
    } else if (!silent) {
      document.getElementById("game-message").textContent = `Not a valid bingo yet: ${result.message}`;
    }
  } catch (e) {
    if (!silent) toast(e.message, "error");
  }
}

// ---------------------------------------------------------------------
// Polling fallback - the safety net that guarantees "must reload to see
// updates" can never happen again, independent of WebSocket health.
// ---------------------------------------------------------------------
function startPolling() {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(pollSession, 4000);
}

async function pollSession() {
  if (!state.room) return;
  try {
    const room = await api(`/api/session/${state.room.id}`);
    applyRoomUpdate(room);
  } catch (e) { /* transient network hiccup - next tick will retry */ }
}

function applyRoomUpdate(room) {
  const priorState = state.room?.state;
  const priorCalled = state.room?.called_numbers?.length || 0;
  const priorTaken = state.room?.taken_cartelas?.length || 0;
  state.room = { ...state.room, ...room };

  if (priorState !== room.state) {
    // Don't yank the user back to the lobby while a winner celebration is
    // on screen - let it play out, then it will call loadSession() itself.
    if (state.celebrating) return;
    // The round reached a terminal winner state. If we somehow missed the
    // WebSocket `winner_announced`/`game_finished` messages (e.g. socket
    // dropped), surface the winner from polled room data so it's never
    // skipped silently - unless the player already manually closed this
    // exact round's celebration, in which case just move on to the lobby.
    if (roomIsCelebratingWinner(room) && room.id !== state.dismissedWinnerRoomId) {
      showWinnerFromRoom(room);
      return;
    }
    loadSession();
    return;
  }

  if (room.state === "waiting" && room.taken_cartelas.length !== priorTaken) {
    if (document.getElementById("lobby-view").classList.contains("active")) {
      renderCartelaGrid();
      const uniquePlayers = new Set(room.players.map((p) => p.id)).size;
      document.getElementById("lobby-status").textContent = `${uniquePlayers} player(s) have reserved a cartela.`;
    }
  }

  // Show the lobby countdown even without a WebSocket `countdown_started`
  // message - derive it from the server timestamp on every poll.
  if (room.state === "waiting" && room.countdown_started_at) {
    if (document.getElementById("lobby-view").classList.contains("active")) {
      showCountdownFromServer();
    }
  }

  if (room.state === "running" && room.called_numbers.length !== priorCalled) {
    const newNumbers = room.called_numbers.slice(priorCalled);
    if (document.getElementById("game-view").classList.contains("active")) {
      renderCalledNumbers(room.called_numbers);
    }
    newNumbers.forEach((n) => maybeAutoMark(n));
  }
}

// ---------------------------------------------------------------------
// WebSocket - fast-path real-time updates (polling above is the fallback)
// ---------------------------------------------------------------------
function connectWebSocket() {
  if (!state.room) return;
  if (state.ws && state.ws._roomId === state.room.id && state.ws.readyState === WebSocket.OPEN) return;
  state.ws?.close();

  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws/${state.room.id}`);
  ws._roomId = state.room.id;
  state.ws = ws;

  ws.onmessage = (evt) => {
    try {
      handleWsMessage(JSON.parse(evt.data));
    } catch (e) { /* ignore malformed frame */ }
  };
  ws.onclose = () => {
    if (state.ws === ws) setTimeout(() => connectWebSocket(), 2000);
  };
  ws.onerror = () => ws.close();
}

function handleWsMessage(msg) {
  switch (msg.type) {
    case "player_joined":
    case "player_left":
      state.room.taken_cartelas = msg.taken_cartelas;
      if (document.getElementById("lobby-view").classList.contains("active")) {
        renderCartelaGrid();
        document.getElementById("lobby-status").textContent = `${msg.taken_cartelas.length} cartela(s) reserved so far.`;
      }
      break;
    case "countdown_started":
      startCountdownBanner(msg.seconds);
      break;
    case "player_dropped":
      if (msg.player_id === state.playerId) {
        toast(msg.message, "error");
        state.myCards = [];
      }
      break;
    case "round_cancelled":
      toast(msg.message, "error");
      loadSession();
      break;
    case "game_started":
      document.getElementById("countdown-banner").classList.add("hidden");
      loadSession();
      break;
    case "number_drawn": {
      const priorCount = state.room.called_numbers?.length || 0;
      if (!state.room.called_numbers.includes(msg.number)) {
        state.room.called_numbers = [...state.room.called_numbers, msg.number];
      }
      if (document.getElementById("game-view").classList.contains("active")) {
        renderCalledNumbers(state.room.called_numbers);
      }
      if (state.room.called_numbers.length > priorCount) maybeAutoMark(msg.number);
      break;
    }
    case "winner_announced":
      showWinnerOverlay(msg);
      break;
    case "game_finished":
      // If we missed the winner_announced message (WS gap), surface the
      // winner screen now so the result is never silently skipped.
      if (!state.celebrating && msg.player_name && msg.card) showWinnerOverlay(msg);
      updateWinnerOverlayWithPayout(msg);
      break;
  }
}

function showWinnerOverlay(msg) {
  const isMe = msg.player_id === state.playerId;
  // Block polling from yanking us back to the lobby while the celebration
  // plays - otherwise the winner screen flashes and disappears instantly.
  state.celebrating = true;
  // This is a brand-new celebration broadcast - any earlier dismissal
  // (from a previous round) no longer applies.
  state.dismissedWinnerRoomId = null;
  document.getElementById("winner-name").textContent = isMe ? "You" : msg.player_name;

  const cartelaNum = msg.card?.cartela_number || "-";
  const patternText = msg.pattern_name ? ` with ${msg.pattern_name}` : "";
  document.getElementById("winner-subtitle").textContent = `got BINGO on Cartela #${cartelaNum}${patternText}!`;

  const cardEl = document.getElementById("winner-card");
  cardEl.innerHTML = "";
  // Build compact winner card - CSS .winner-card wraps it for correct sizing
  if (msg.card && msg.card.grid) {
    cardEl.appendChild(buildCardElement({ grid: msg.card.grid, cartela_number: cartelaNum }, { compact: true }));
  }

  document.getElementById("winner-overlay").classList.remove("hidden");

  // The payout is credited to the wallet BEFORE this broadcast is even
  // sent (see the backend's claim_bingo handler), so the real amount is
  // already known - show it immediately instead of waiting for a second
  // "game_finished" message.
  if (msg.payout != null) {
    updateWinnerOverlayWithPayout(msg);
  } else {
    document.getElementById("winner-payout").classList.add("hidden");
    document.getElementById("winner-breakdown").classList.add("hidden");
  }

  // Mark this card as claimed locally so this client's own auto-bingo
  // doesn't keep firing while the celebration plays out.
  if (isMe && msg.card) {
    const matchedCard = state.myCards.find((c) => c.cartela_number === msg.card.cartela_number);
    if (matchedCard) {
      state.claimedCardIds.add(matchedCard.id);
    }
  }
}

function updateWinnerOverlayWithPayout(msg) {
  const payoutEl = document.getElementById("winner-payout");
  const breakdownEl = document.getElementById("winner-breakdown");
  const isMe = msg.player_id === state.playerId;

  if (msg.payout == null) {
    // Payout not known yet - only possible in the vanishingly brief gap
    // between a claim locking in the win and the payout being credited.
    // Never show a raw "undefined ETB".
    payoutEl.textContent = "Confirming your payout...";
    payoutEl.classList.remove("hidden");
    breakdownEl.classList.add("hidden");
    return;
  }

  payoutEl.textContent = isMe ? `You won ${msg.payout} ETB!` : `${msg.player_name} won ${msg.payout} ETB`;
  payoutEl.classList.remove("hidden");

  // Full transparency: show exactly how the payout was derived from the
  // round's prize pool, so the number is never a mystery.
  if (msg.prize_pool != null && msg.prize_pool > 0) {
    document.getElementById("winner-breakdown-pool").textContent = `${msg.prize_pool} ETB`;
    const pct = Math.round((msg.payout / msg.prize_pool) * 100);
    document.getElementById("winner-breakdown-ratio").textContent = `${msg.payout} ETB (${pct}%)`;
    breakdownEl.classList.remove("hidden");
  } else {
    breakdownEl.classList.add("hidden");
  }

  // The winner's own wallet already has the money by the time this fires -
  // refresh the displayed balance so the top bar reflects it immediately.
  if (isMe) refreshWallet();
}

// Polling / reload fallback used whenever the WebSocket winner messages
// were missed (or the app loaded/reopened mid-celebration): reconstructs
// the winner overlay from room data. We can show the full highlighted
// card if this client happens to hold the winning cartela (state.myCards);
// otherwise we still announce who won, which cartela, and the payout.
// Never silently jumps to the lobby.
function showWinnerFromRoom(room) {
  // Prefer the finalized `winners` entry - the payout is credited
  // synchronously as part of the claim, so by the time a room is
  // "finishing" or "finished" the real amount is already known. Fall back
  // to `pending_winner` only for the vanishingly brief instant before that.
  const finalized = room.winners && room.winners.length ? room.winners[room.winners.length - 1] : null;
  const pending = room.pending_winner;
  const winner = finalized || pending;
  if (!winner) return;

  const player = (room.players || []).find((p) => p.id === winner.player_id);
  const playerName = player ? player.name : (winner.player_name || "Player");
  const isMe = winner.player_id === state.playerId;
  const cartelaNumber = winner.cartela_number;

  const patternId = room.pattern || "any_line";
  const patternMap = {
    "any_line": "a Line, Diagonal, or 4 Corners",
    "any_line_or_corners": "a Line, Diagonal, or 4 Corners",
    "horizontal_line": "a Horizontal Line",
    "vertical_line": "a Vertical Line",
    "diagonal": "a Diagonal Line",
    "four_corners": "4 Corners",
    "full_house": "a Full House"
  };
  const patternName = patternMap[patternId] || patternId.replace(/_/g, " ");
  const patternText = patternName ? ` with ${patternName}` : "";

  state.celebrating = true;
  document.getElementById("winner-name").textContent = isMe ? "You" : playerName;
  document.getElementById("winner-subtitle").textContent = `got BINGO on Cartela #${cartelaNumber}${patternText}!`;

  const cardEl = document.getElementById("winner-card");
  cardEl.innerHTML = "";
  const myCard = state.myCards.find((c) => c.cartela_number === cartelaNumber);
  if (myCard) {
    cardEl.appendChild(buildCardElement({ grid: myCard.grid, cartela_number: cartelaNumber }, { compact: true }));
  } else if (winner.card_id) {
    // Fetch the winner's card details asynchronously from the new API endpoint!
    api(`/api/session/${room.id}/card/${winner.card_id}`)
      .then((res) => {
        if (res && res.grid) {
          cardEl.innerHTML = "";
          cardEl.appendChild(buildCardElement({ grid: res.grid, cartela_number: cartelaNumber }, { compact: true }));
        }
      })
      .catch((err) => {
        console.error("Failed to fetch winner card:", err);
      });
  }
  document.getElementById("winner-overlay").classList.remove("hidden");

  updateWinnerOverlayWithPayout({
    player_id: winner.player_id,
    player_name: playerName,
    payout: finalized ? finalized.payout : null,
    prize_pool: finalized ? (finalized.prize_pool ?? room.prize_pool) : room.prize_pool,
  });
}

// Manual close - the ONLY way the winner overlay ever goes away. There is
// no auto-dismiss timer: the player decides when they're done looking at
// who won, their card, and the payout breakdown.
function closeWinnerOverlay() {
  document.getElementById("winner-overlay").classList.add("hidden");
  state.celebrating = false;
  // Remember this round so the polling fallback / a reload doesn't pop the
  // same celebration right back up while the backend still briefly treats
  // it as "the" active session.
  state.dismissedWinnerRoomId = state.room?.id || null;
  loadSession();
}

function maybeAutoMark(number) {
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
  let remaining = Math.round(seconds);
  const banner = document.getElementById("countdown-banner");
  banner.classList.remove("hidden");
  document.getElementById("countdown-seconds").textContent = remaining;
  document.getElementById("players-joined-count").textContent = uniquePlayerCount();
  state.countdownInterval = setInterval(() => {
    remaining -= 1;
    document.getElementById("countdown-seconds").textContent = Math.max(remaining, 0);
    if (remaining <= 0) clearInterval(state.countdownInterval);
  }, 1000);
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
  const remaining = Math.max(Math.round(room.countdown_seconds - elapsed), 0);
  startCountdownBanner(remaining);
}

// ---------------------------------------------------------------------
// Deposit modal
// ---------------------------------------------------------------------
function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
function closeModal(id) { document.getElementById(id).classList.add("hidden"); }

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
      const btn = document.createElement("button");
      btn.className = "method-btn";
      btn.textContent = name;
      btn.addEventListener("click", () => {
        document.querySelectorAll("#deposit-methods .method-btn").forEach(b => b.classList.remove("selected"));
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
    const nameStrong = document.createElement("strong");
    nameStrong.textContent = method.name;
    box.appendChild(nameStrong);
    box.appendChild(document.createElement("br"));
    box.appendChild(document.createTextNode(`Name: ${method.account_holder || "N/A"}`));
    box.appendChild(document.createElement("br"));
    box.appendChild(document.createTextNode("P.number: "));
    const copySpan = document.createElement("span");
    copySpan.className = "copyable";
    copySpan.dataset.copy = method.account_info;
    copySpan.title = "Tap to copy";
    copySpan.textContent = `${method.account_info} 📋`;
    box.appendChild(copySpan);
    if (method.instructions) {
      box.appendChild(document.createElement("br"));
      const instrSpan = document.createElement("span");
      instrSpan.className = "muted small";
      instrSpan.textContent = method.instructions;
      box.appendChild(instrSpan);
    }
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

async function submitDeposit() {
  const amount = Number(document.getElementById("deposit-amount").value);
  if (!state.selectedDepositMethod) return toast("Choose a payment method first", "error");
  if (!amount) return toast("Enter an amount", "error");
  const btn = document.getElementById("deposit-submit-btn");
  btn.disabled = true;
  try {
    const res = await api(`/api/wallet/${state.playerId}/deposit`, {
      method: "POST",
      body: JSON.stringify({
        amount,
        payment_method: state.selectedDepositMethod,
        screenshot_base64: state.depositScreenshotDataUrl || undefined,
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
    const groups = {};
    methods.forEach(m => {
      if (!groups[m.name]) groups[m.name] = [];
      groups[m.name].push(m);
    });

    Object.keys(groups).sort().forEach(name => {
      const group = groups[name];
      const btn = document.createElement("button");
      btn.className = "method-btn";
      btn.textContent = name;
      btn.addEventListener("click", () => {
        document.querySelectorAll("#withdraw-methods .method-btn").forEach(b => b.classList.remove("selected"));
        btn.classList.add("selected");
        if (group.length === 1) {
          selectWithdrawMethod(group[0].key);
        } else {
          showWithdrawAccountSelector(name, group);
        }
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

  const title = document.createElement("p");
  title.className = "small muted";
  title.style.marginBottom = "8px";
  title.textContent = `Choose ${name} account:`;
  box.appendChild(title);

  const grid = document.createElement("div");
  grid.style.display = "grid";
  grid.style.gap = "8px";

  accounts.forEach(m => {
    const btn = document.createElement("button");
    btn.className = "secondary-btn";
    btn.style.fontSize = "0.85rem";
    btn.style.padding = "10px";
    btn.textContent = `${m.account_holder} (${m.account_info})`;
    btn.addEventListener("click", () => selectDepositMethod(m.key));
    grid.appendChild(btn);
  });
  box.appendChild(grid);
}

function showWithdrawAccountSelector(name, accounts) {
  const step = document.getElementById("withdraw-address-step");
  // Clear any previous selector if it exists
  const old = step.querySelector(".account-selector");
  if (old) old.remove();

  const container = document.createElement("div");
  container.className = "account-selector";
  container.style.marginTop = "12px";

  const title = document.createElement("p");
  title.className = "small muted";
  title.style.marginBottom = "8px";
  title.textContent = `Select ${name} provider:`;
  container.appendChild(title);

  const grid = document.createElement("div");
  grid.style.display = "grid";
  grid.style.gap = "8px";

  accounts.forEach(m => {
    const btn = document.createElement("button");
    btn.className = "secondary-btn";
    btn.style.fontSize = "0.85rem";
    btn.style.padding = "10px";
    btn.textContent = m.account_holder;
    btn.addEventListener("click", () => selectWithdrawMethod(m.key));
    grid.appendChild(btn);
  });
  container.appendChild(grid);
  step.appendChild(container);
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
  populateProfileDrawer();
}

function closeProfileDrawer() {
  document.getElementById("profile-backdrop").classList.add("hidden");
  document.getElementById("profile-drawer").classList.remove("open");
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
    errorMsg.textContent = "Couldn't load profile info.";
    fields.appendChild(errorMsg);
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

  document.getElementById("support-btn")?.addEventListener("click", openSupport);
  document.getElementById("balance-btn")?.addEventListener("click", openHistoryModal);
  document.getElementById("deposit-submit-btn")?.addEventListener("click", submitDeposit);
  document.getElementById("save-address-btn")?.addEventListener("click", saveWithdrawAddress);
  document.getElementById("withdraw-submit-btn")?.addEventListener("click", submitWithdrawal);
  document.querySelectorAll(".modal-close").forEach((btn) =>
    btn.addEventListener("click", () => closeModal(btn.dataset.close))
  );
  document.getElementById("winner-close-btn")?.addEventListener("click", closeWinnerOverlay);
  document.getElementById("winner-close-x")?.addEventListener("click", closeWinnerOverlay);
  wireDepositScreenshotInput();
  document.getElementById("auto-bingo-toggle")?.addEventListener("change", async (e) => {
    state.autoBingo = e.target.checked;
    if (state.autoBingo) state.myCards.forEach((card) => maybeAutoClaim(card));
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
    await loadSession();
    setInterval(refreshWallet, 15000);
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
