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
  myCard: null,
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
  claimed: false,
};

// ---------------------------------------------------------------------
// BINGO letter formatting - standard 75-ball ranges, matching the column
// layout the backend already generates cards with (CardGenerator):
// B 1-15, I 16-30, N 31-45, G 46-60, O 61-75.
// ---------------------------------------------------------------------
const BINGO_LETTERS = ["B", "I", "N", "G", "O"];
const BINGO_COLUMN_SIZE = 15;

function bingoLetterFor(number) {
  const idx = Math.min(Math.floor((number - 1) / BINGO_COLUMN_SIZE), BINGO_LETTERS.length - 1);
  return BINGO_LETTERS[Math.max(idx, 0)];
}

function formatCall(number) {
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
    let id = localStorage.getItem("safric_bingo_web_id");
    if (!id) {
      id = `web_${crypto.randomUUID()}`;
      localStorage.setItem("safric_bingo_web_id", id);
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
  const res = await fetch(`${API}${path}`, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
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
  document.getElementById("auto-bingo-toggle").classList.toggle("on", state.autoBingo);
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

  const frag = document.createDocumentFragment();
  for (let n = 1; n <= 100; n++) {
    const btn = document.createElement("button");
    btn.className = "cartela-cell";
    btn.textContent = n;
    const mine = takenBy[n]?.id === state.playerId;
    if (mine) btn.classList.add("mine");
    else if (taken.has(n)) btn.classList.add("taken");
    btn.disabled = taken.has(n) && !mine;
    btn.title = taken.has(n) ? (mine ? "Your cartela" : `Taken by ${takenBy[n]?.name || "another player"}`) : "Tap to reserve";
    btn.addEventListener("click", () => onPickCartela(n));
    frag.appendChild(btn);
  }
  grid.appendChild(frag);
}

async function onPickCartela(n) {
  try {
    const result = await api(`/api/session/${state.room.id}/select-cartela`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, cartela_number: n }),
    });
    state.myCard = result.card;
    state.room = { ...state.room, ...result.room };
    document.getElementById("my-selection-bar").classList.remove("hidden");
    document.getElementById("my-cartela-number").textContent = n;
    renderCartelaGrid();
    connectWebSocket();
    startPolling();
  } catch (e) {
    toast(e.message, "error");
  }
}

async function onReleaseCartela() {
  try {
    await api(`/api/session/${state.room.id}/release-cartela`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId }),
    });
    state.myCard = null;
    document.getElementById("my-selection-bar").classList.add("hidden");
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

  if (room.state === "waiting") {
    showView("lobby-view");
    renderCartelaGrid();
    const mine = room.players.find((p) => p.id === state.playerId);
    if (mine) {
      if (!state.myCard) {
        const cardRes = await api(`/api/session/${room.id}/my-card?player_id=${state.playerId}`);
        state.myCard = cardRes.card;
      }
      document.getElementById("my-selection-bar").classList.remove("hidden");
      document.getElementById("my-cartela-number").textContent = mine.cartela_number;
    } else {
      document.getElementById("my-selection-bar").classList.add("hidden");
    }
    document.getElementById("lobby-status").textContent = room.players.length
      ? `${room.players.length} player(s) have reserved a cartela.`
      : "Be the first to pick a cartela and the round will begin.";
  } else if (room.state === "running") {
    const cardRes = await api(`/api/session/${room.id}/my-card?player_id=${state.playerId}`);
    if (cardRes.card) {
      state.myCard = cardRes.card;
      state.claimed = false;
      showView("game-view");
      renderGameScreen();
    } else {
      // Not part of this round - spectator-friendly waiting message.
      showView("lobby-view");
      document.getElementById("lobby-status").textContent = "A round is already in progress - the board will refresh when it ends.";
      document.getElementById("cartela-grid").innerHTML = "";
      document.getElementById("my-selection-bar").classList.add("hidden");
    }
  } else {
    // finished / any other transient state - fall back to lobby view;
    // the next poll/ws message will move on once a fresh round exists.
    showView("lobby-view");
    if (wasRunning) document.getElementById("lobby-status").textContent = "Round ended - waiting for the next one to open.";
  }
  connectWebSocket();
  startPolling();
}

function renderGameScreen() {
  document.getElementById("prize-pool").textContent = state.room.prize_pool;
  renderCalledNumbers(state.room.called_numbers || []);
  renderMyCard();
}

function renderCalledNumbers(numbers) {
  const current = document.getElementById("current-call");
  const latest = numbers.length ? formatCall(numbers[numbers.length - 1]) : "-";
  if (current.textContent !== latest) {
    current.textContent = latest;
    current.classList.add("pulse");
    setTimeout(() => current.classList.remove("pulse"), 200);
  }
  const history = document.getElementById("called-history");
  history.innerHTML = numbers
    .slice()
    .reverse()
    .slice(0, 20)
    .map((n) => `<span class="called-chip">${formatCall(n)}</span>`)
    .join("");
}

function renderMyCard() {
  const el = document.getElementById("my-card");
  el.innerHTML = "";
  if (!state.myCard) return;

  const header = document.createElement("div");
  header.className = "card-header-row";
  BINGO_LETTERS.forEach((letter, i) => {
    const cell = document.createElement("div");
    cell.className = `card-header-cell col-${i}`;
    cell.textContent = letter;
    header.appendChild(cell);
  });
  el.appendChild(header);

  const grid = state.myCard.grid;
  const table = document.createElement("div");
  table.className = "card-grid";
  grid.forEach((row) => {
    row.forEach((cell) => {
      const cellEl = document.createElement("div");
      cellEl.className = "card-cell";
      if (cell.free) cellEl.classList.add("free");
      if (cell.marked) cellEl.classList.add("marked");
      cellEl.textContent = cell.free ? "★" : cell.value;
      cellEl.addEventListener("click", () => toggleMark(cell, cellEl));
      table.appendChild(cellEl);
    });
  });
  el.appendChild(table);
}

function toggleMark(cell, cellEl) {
  if (cell.free) return;
  const called = new Set(state.room.called_numbers || []);
  if (!called.has(cell.value)) {
    toast("That number hasn't been called yet.", "error");
    return;
  }
  cell.marked = !cell.marked;
  cellEl.classList.toggle("marked", cell.marked);
  maybeAutoClaim();
}

function maybeAutoClaim() {
  if (state.autoBingo && !state.claimed) {
    onClaimBingo(true);
  }
}

async function onClaimBingo(silent = false) {
  if (!state.myCard || state.claimed) return;
  try {
    const result = await api(`/api/session/${state.room.id}/claim`, {
      method: "POST",
      body: JSON.stringify({ player_id: state.playerId, card_id: state.myCard.id }),
    });
    if (result.valid) {
      state.claimed = true;
      document.getElementById("game-message").textContent = `🎉 BINGO! You won ${result.payout} ETB!`;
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
    loadSession();
    return;
  }

  if (room.state === "waiting" && room.taken_cartelas.length !== priorTaken) {
    if (document.getElementById("lobby-view").classList.contains("active")) {
      renderCartelaGrid();
      document.getElementById("lobby-status").textContent = `${room.players.length} player(s) have reserved a cartela.`;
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
        document.getElementById("lobby-status").textContent = `${msg.taken_cartelas.length} player(s) have reserved a cartela.`;
      }
      break;
    case "countdown_started":
      startCountdownBanner(msg.seconds);
      break;
    case "player_dropped":
      if (msg.player_id === state.playerId) {
        toast(msg.message, "error");
        state.myCard = null;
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
    case "claim_result":
      if (msg.player_id !== state.playerId && msg.valid) {
        document.getElementById("game-message").textContent = "Another player got BINGO! Round over.";
      }
      break;
  }
}

function maybeAutoMark(number) {
  if (!state.myCard) return;
  let changed = false;
  state.myCard.grid.forEach((row) =>
    row.forEach((cell) => {
      if (!cell.free && cell.value === number && !cell.marked) {
        cell.marked = true;
        changed = true;
      }
    })
  );
  if (changed) {
    renderMyCard();
    maybeAutoClaim();
  }
}

function startCountdownBanner(seconds) {
  clearInterval(state.countdownInterval);
  let remaining = Math.round(seconds);
  const banner = document.getElementById("countdown-banner");
  banner.classList.remove("hidden");
  document.getElementById("countdown-seconds").textContent = remaining;
  document.getElementById("players-joined-count").textContent = state.room?.taken_cartelas?.length || 0;
  state.countdownInterval = setInterval(() => {
    remaining -= 1;
    document.getElementById("countdown-seconds").textContent = Math.max(remaining, 0);
    if (remaining <= 0) clearInterval(state.countdownInterval);
  }, 1000);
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
  list.innerHTML = state.paymentMethods
    .filter((m) => m.supports_deposit)
    .map((m) => `<button class="method-btn" data-key="${m.key}">${m.name}</button>`)
    .join("") || `<p class="muted small">No payment methods are configured yet - please contact support.</p>`;
  list.querySelectorAll(".method-btn").forEach((btn) =>
    btn.addEventListener("click", () => selectDepositMethod(btn.dataset.key))
  );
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
  document.querySelectorAll("#deposit-methods .method-btn").forEach((b) => b.classList.toggle("selected", b.dataset.key === key));
  const method = state.paymentMethods.find((m) => m.key === key);
  const box = document.getElementById("deposit-account-info");
  if (method) {
    box.innerHTML = `<strong>${method.name}</strong><br>` +
      (method.account_holder ? `Name: ${method.account_holder}<br>` : "") +
      `P.number: <strong>${method.account_info}</strong>` +
      (method.instructions ? `<br><span class="muted small">${method.instructions}</span>` : "");
    box.classList.remove("hidden");
  }
}

function wireDepositScreenshotInput() {
  document.getElementById("deposit-screenshot").addEventListener("change", (e) => {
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
  list.innerHTML = state.paymentMethods
    .filter((m) => m.supports_withdrawal)
    .map((m) => `<button class="method-btn" data-key="${m.key}">${m.name}</button>`)
    .join("") || `<p class="muted small">No withdrawal methods are configured yet - please contact support.</p>`;
  list.querySelectorAll(".method-btn").forEach((btn) =>
    btn.addEventListener("click", () => selectWithdrawMethod(btn.dataset.key))
  );
  document.getElementById("withdraw-address-step").classList.remove("hidden");
  document.getElementById("withdraw-form-step").classList.add("hidden");
  try {
    const limits = await api(`/api/wallet/${state.playerId}/limits`);
    document.getElementById("withdraw-limits").textContent = `Min ${limits.min_withdrawal} ETB - Max ${limits.max_withdrawal} ETB`;
  } catch (e) { /* non-fatal */ }
  openModal("withdraw-modal");
}

function selectWithdrawMethod(key) {
  state.selectedWithdrawMethod = key;
  document.querySelectorAll("#withdraw-methods .method-btn").forEach((b) => b.classList.toggle("selected", b.dataset.key === key));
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
  list.innerHTML = res.transactions
    .map(
      (t) => `<div class="history-row">
        <span>${t.type.replace(/_/g, " ")}</span>
        <span class="${t.amount >= 0 ? "positive" : "negative"}">${t.amount >= 0 ? "+" : ""}${t.amount} ETB</span>
        <span class="muted small">${t.status}</span>
      </div>`
    )
    .join("") || `<p class="muted">No transactions yet.</p>`;
  openModal("history-modal");
}

// ---------------------------------------------------------------------
// Wire up
// ---------------------------------------------------------------------
function wireEvents() {
  document.getElementById("release-cartela-btn").addEventListener("click", onReleaseCartela);
  document.getElementById("bingo-btn").addEventListener("click", () => onClaimBingo(false));
  document.getElementById("deposit-btn").addEventListener("click", openDepositModal);
  document.getElementById("withdraw-btn").addEventListener("click", openWithdrawModal);
  document.getElementById("balance-btn").addEventListener("click", openHistoryModal);
  document.getElementById("deposit-submit-btn").addEventListener("click", submitDeposit);
  document.getElementById("save-address-btn").addEventListener("click", saveWithdrawAddress);
  document.getElementById("withdraw-submit-btn").addEventListener("click", submitWithdrawal);
  document.querySelectorAll(".modal-close").forEach((btn) =>
    btn.addEventListener("click", () => closeModal(btn.dataset.close))
  );
  wireDepositScreenshotInput();
  document.getElementById("auto-bingo-toggle").addEventListener("click", async () => {
    state.autoBingo = !state.autoBingo;
    updateAutoBingoBtn();
    if (state.autoBingo) maybeAutoClaim();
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
    await loadSession();
    setInterval(refreshWallet, 15000);
  } catch (e) {
    console.error(e);
    showLoadError(e);
  }
}

function showLoadError(e) {
  const view = document.getElementById("loading-view");
  view.innerHTML = `
    <p style="font-size:2rem;">⚠️</p>
    <p>Failed to load the game.</p>
    <p class="muted small" style="max-width:320px;text-align:center;word-break:break-word;">${(e && e.message) || e}</p>
    <button id="retry-btn" class="primary-btn" style="margin-top:1rem;max-width:200px;">Retry</button>
  `;
  document.getElementById("retry-btn").addEventListener("click", () => location.reload());
}

main();
