// Safari Bingo - Main Application JavaScript

// Error Handling
window.onerror = function(msg, url, lineNo, columnNo, error) {
    console.error('Global Error:', msg, 'at', url, 'line', lineNo);
    return false;
};

// Initialize Telegram Web App
const tg = window.Telegram?.WebApp || null;

// Application State
const state = {
    playerId: null,
    roomId: null,
    currentCard: null,
    calledNumbers: [],
    session: null,
    ws: null,
    pingInterval: null,
    countdownTimer: null,
};

const API_BASE = window.location.origin;
const CARTELA_MIN = 1;
const CARTELA_MAX = 100;

function alertUser(message) {
    console.log('Alerting user:', message);
    if (tg?.showAlert) {
        tg.showAlert(message);
    } else {
        alert(message);
    }
}

function getLocalPlayerId() {
    const key = 'ethio_bingo_player_id';
    try {
        const existing = localStorage.getItem(key);
        if (existing) return existing;

        let generated;
        if (typeof crypto !== 'undefined' && crypto.randomUUID) {
            generated = `web_${crypto.randomUUID()}`;
        } else {
            generated = `web_${Math.random().toString(36).substring(2, 15)}_${Date.now()}`;
        }

        localStorage.setItem(key, generated);
        return generated;
    } catch (e) {
        return `temp_${Math.random().toString(36).substring(2, 15)}`;
    }
}

// Screen Management
function showScreen(screenId) {
    const screens = document.querySelectorAll('.screen');
    screens.forEach(screen => {
        screen.classList.remove('active');
        screen.style.display = 'none';
    });
    const target = document.getElementById(screenId);
    if (target) {
        target.classList.add('active');
        target.style.display = 'block';
    }
}

// ---------------------------------------------------------------------------
// Number call-out sound: spoken "B 17" style announcement via the Web
// Speech API, so no audio asset files are needed.
// ---------------------------------------------------------------------------
function letterFor(num) {
    if (num <= 15) return 'B';
    if (num <= 30) return 'I';
    if (num <= 45) return 'N';
    if (num <= 60) return 'G';
    return 'O';
}

function announceNumber(num) {
    try {
        if (!('speechSynthesis' in window)) return;
        const utter = new SpeechSynthesisUtterance(`${letterFor(num)} ${num}`);
        utter.rate = 0.9;
        window.speechSynthesis.cancel(); // don't queue up if calls come fast
        window.speechSynthesis.speak(utter);
    } catch (e) {
        console.warn('Speech synthesis unavailable', e);
    }
}

// Initialize Application
async function init() {
    try {
        if (tg) {
            tg.ready();
            tg.expand();
        }

        const user = tg?.initDataUnsafe?.user;
        state.playerId = user ? `tg_${user.id}` : getLocalPlayerId();

        if (tg?.colorScheme === 'dark') {
            document.body.classList.add('telegram-dark');
        }

        setupEventListeners();
        await refreshWallet();
        await loadSession();
    } catch (error) {
        console.error('Init error:', error);
        showScreen('lobby-screen');
        alertUser('Welcome to Safari Bingo!');
    }
}

function setupEventListeners() {
    const btnClaim = document.getElementById('btn-claim');
    if (btnClaim) btnClaim.onclick = claimBingo;

    const btnNewGame = document.getElementById('btn-new-game');
    if (btnNewGame) btnNewGame.onclick = () => {
        showScreen('lobby-screen');
        loadSession();
    };
}

async function refreshWallet() {
    try {
        const res = await fetch(`${API_BASE}/api/wallet/${state.playerId}`);
        const data = await res.json();
        const el = document.getElementById('wallet-balance');
        if (el) el.textContent = data.balance;
    } catch (e) {
        console.error('Wallet fetch error', e);
    }
}

// ---------------------------------------------------------------------------
// Session (the single global round)
// ---------------------------------------------------------------------------

async function loadSession() {
    try {
        const res = await fetch(`${API_BASE}/api/session`);
        const session = await res.json();
        state.session = session;
        state.roomId = session.id;

        document.getElementById('stake-amount').textContent = session.stake_amount;
        renderPlayers(session.players);

        connectWebSocket(session.id);

        if (session.state === 'running') {
            // Do we already have a card in this round? (e.g. reloaded page)
            const cardRes = await fetch(`${API_BASE}/api/session/${session.id}/my-card?player_id=${encodeURIComponent(state.playerId)}`);
            const cardData = await cardRes.json();
            if (cardData.card) {
                state.currentCard = cardData.card;
                state.calledNumbers = session.called_numbers || [];
                showGameScreen();
                return;
            }
            showSpectateView(session);
        } else {
            showLobbyWaiting(session);
        }
    } catch (error) {
        console.error('Load session error:', error);
        showScreen('lobby-screen');
    }
}

function showScreen_lobby() { showScreen('lobby-screen'); }

function showLobbyWaiting(session) {
    showScreen('lobby-screen');
    document.getElementById('lobby-waiting').style.display = 'block';
    document.getElementById('lobby-spectate').style.display = 'none';
    renderCartelaGrid(session.taken_cartelas || []);
}

function showSpectateView(session) {
    showScreen('lobby-screen');
    document.getElementById('lobby-waiting').style.display = 'none';
    document.getElementById('lobby-spectate').style.display = 'block';
    const strip = document.getElementById('spectate-called-strip');
    if (strip) {
        strip.innerHTML = '';
        (session.called_numbers || []).forEach(n => addCalledChip(strip, n));
    }
}

function renderCartelaGrid(taken) {
    const grid = document.getElementById('cartela-grid');
    if (!grid) return;
    grid.innerHTML = '';
    for (let n = CARTELA_MIN; n <= CARTELA_MAX; n++) {
        const btn = document.createElement('button');
        btn.className = 'cartela-btn';
        btn.textContent = n;
        if (taken.includes(n)) {
            btn.classList.add('taken');
            btn.disabled = true;
        } else {
            btn.onclick = () => selectCartela(n);
        }
        grid.appendChild(btn);
    }
}

function renderPlayers(players) {
    const container = document.getElementById('players-container');
    const count = document.getElementById('player-count');
    if (count) count.textContent = (players || []).length;
    if (!container) return;
    container.innerHTML = '';
    (players || []).forEach(p => {
        const el = document.createElement('div');
        el.className = 'player-item';
        el.innerHTML = `<div class="player-avatar">${(p.name || '?').charAt(0).toUpperCase()}</div><div>${p.name} (#${p.cartela_number})</div>`;
        container.appendChild(el);
    });
}

async function selectCartela(cartelaNumber) {
    try {
        const res = await fetch(`${API_BASE}/api/session/${state.roomId}/select-cartela`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ player_id: state.playerId, cartela_number: cartelaNumber }),
        });
        const data = await res.json();
        if (!res.ok) {
            alertUser(data.detail || 'Could not select that cartela.');
            return;
        }
        state.currentCard = data.card;
        await refreshWallet();
        document.getElementById('lobby-status').textContent =
            `You picked cartela #${cartelaNumber}. Waiting for the round to start...`;
        renderCartelaGrid(data.room.taken_cartelas || []);
        renderPlayers((state.session && state.session.players) || []);
    } catch (error) {
        console.error('Select cartela error:', error);
        alertUser('Failed to select cartela.');
    }
}

// ---------------------------------------------------------------------------
// WebSocket
// ---------------------------------------------------------------------------

function connectWebSocket(roomId) {
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${wsProtocol}//${window.location.host}/ws/${roomId}`;

    if (state.ws) state.ws.close();
    state.ws = new WebSocket(wsUrl);

    state.ws.onopen = () => console.log('WS Connected');
    state.ws.onmessage = (e) => {
        try {
            handleWebSocketMessage(JSON.parse(e.data));
        } catch (err) {}
    };

    if (state.pingInterval) clearInterval(state.pingInterval);
    state.pingInterval = setInterval(() => {
        if (state.ws && state.ws.readyState === WebSocket.OPEN) {
            state.ws.send(JSON.stringify({ type: 'ping' }));
        }
    }, 30000);
}

function handleWebSocketMessage(msg) {
    switch (msg.type) {
        case 'countdown_started':
            startCountdownBanner(msg.seconds);
            break;
        case 'player_joined':
            document.getElementById('lobby-status').textContent =
                `${msg.player.name} joined with cartela #${msg.player.cartela_number}. Prize pool: ${msg.prize_pool} ETB`;
            renderCartelaGrid(msg.taken_cartelas || []);
            break;
        case 'round_cancelled':
            alertUser(msg.message);
            loadSession();
            break;
        case 'game_started':
            if (state.currentCard) {
                showGameScreen();
            } else {
                showSpectateView(state.session || {});
            }
            break;
        case 'number_drawn':
            addCalledNumber(msg.number);
            updateLastNumber(msg.number);
            announceNumber(msg.number);
            if (tg?.HapticFeedback) tg.HapticFeedback.impactOccurred('light');
            break;
        case 'claim_result':
            handleClaimResult(msg);
            break;
    }
}

function startCountdownBanner(seconds) {
    const statusEl = document.getElementById('lobby-status');
    if (state.countdownTimer) clearInterval(state.countdownTimer);
    let remaining = seconds;
    const tick = () => {
        if (statusEl) statusEl.textContent = `Round starts in ${remaining}s if enough players have joined...`;
        remaining -= 1;
        if (remaining < 0) clearInterval(state.countdownTimer);
    };
    tick();
    state.countdownTimer = setInterval(tick, 1000);
}

// ---------------------------------------------------------------------------
// Game screen - manual marking only, the bot never auto-marks a cell
// ---------------------------------------------------------------------------

function showGameScreen() {
    showScreen('game-screen');
    document.getElementById('my-cartela-number').textContent = state.currentCard.cartela_number;
    renderCard(state.currentCard);
    const strip = document.getElementById('called-numbers-strip');
    if (strip) {
        strip.innerHTML = '';
        (state.calledNumbers || []).forEach(n => addCalledChip(strip, n));
        const counter = document.getElementById('numbers-called');
        if (counter) counter.textContent = state.calledNumbers.length;
        if (state.calledNumbers.length) updateLastNumber(state.calledNumbers[state.calledNumbers.length - 1]);
    }
}

function renderCard(card) {
    const container = document.getElementById('card-container');
    if (!container || !card) return;
    container.innerHTML = '';

    const cardDiv = document.createElement('div');
    cardDiv.className = 'bingo-card';

    const header = document.createElement('div');
    header.className = 'card-header';
    ['B', 'I', 'N', 'G', 'O'].forEach(l => {
        const el = document.createElement('div');
        el.className = 'card-column-label';
        el.textContent = l;
        header.appendChild(el);
    });
    cardDiv.appendChild(header);

    const grid = document.createElement('div');
    grid.className = 'card-grid card-grid-75';

    card.grid.forEach((row) => {
        row.forEach((cell) => {
            const el = document.createElement('div');
            el.className = 'card-cell';
            if (cell.free) {
                // The center cell shows the player's own cartela number,
                // not a generic "FREE" label, and always counts as marked.
                el.classList.add('free');
                el.textContent = cell.value;
            } else {
                el.textContent = cell.value;
                if (cell.marked) el.classList.add('marked');
                // Players mark their own cards - the bot never does this
                // automatically, even if the number was already called.
                el.onclick = () => {
                    cell.marked = !cell.marked;
                    renderCard(card);
                };
            }
            grid.appendChild(el);
        });
    });

    cardDiv.appendChild(grid);
    container.appendChild(cardDiv);
}

function addCalledChip(strip, num) {
    const el = document.createElement('div');
    el.className = 'called-number-chip';
    el.textContent = `${letterFor(num)}${num}`;
    strip.appendChild(el);
    strip.scrollLeft = strip.scrollWidth;
}

function addCalledNumber(num) {
    state.calledNumbers.push(num);
    const strip = document.getElementById('called-numbers-strip');
    if (strip) addCalledChip(strip, num);
    const counter = document.getElementById('numbers-called');
    if (counter) counter.textContent = state.calledNumbers.length;
}

function updateLastNumber(num) {
    const el = document.getElementById('last-number');
    if (el) el.textContent = `${letterFor(num)}-${num}`;
}

async function claimBingo() {
    try {
        const response = await fetch(`${API_BASE}/api/session/${state.roomId}/claim`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ player_id: state.playerId, card_id: state.currentCard.id }),
        });
        const data = await response.json();
        if (data.valid) {
            if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred('success');
        } else {
            if (tg?.HapticFeedback) tg.HapticFeedback.notificationOccurred('error');
            alertUser(data.message);
        }
    } catch (e) {
        alertUser('Claim failed.');
    }
}

function handleClaimResult(msg) {
    if (!msg.valid) {
        if (msg.player_id === state.playerId) alertUser(msg.message);
        return;
    }
    const titleEl = document.getElementById('winner-title');
    const msgEl = document.getElementById('winner-message');
    if (msg.player_id === state.playerId) {
        if (titleEl) titleEl.textContent = '🎊 BINGO! You won! 🎊';
        if (msgEl) msgEl.textContent = `Payout: ${msg.payout} ETB has been added to your wallet.`;
        refreshWallet();
    } else {
        if (titleEl) titleEl.textContent = '🎉 Round over';
        if (msgEl) msgEl.textContent = 'Another player got Bingo first. Better luck in the next round!';
    }
    showScreen('winner-screen');
}

// Start App
init();
