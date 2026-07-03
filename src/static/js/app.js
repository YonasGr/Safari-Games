// Ethio Bingo - Main Application JavaScript

// Error Handling
window.onerror = function(msg, url, lineNo, columnNo, error) {
    console.error('Global Error:', msg, 'at', url, 'line', lineNo);
    // Show on screen for mobile debugging if needed
    // alert('Error: ' + msg + '\nLine: ' + lineNo);
    return false;
};

// Initialize Telegram Web App
const tg = window.Telegram?.WebApp || null;

// Application State
const state = {
    roomId: null,
    playerId: null,
    cards: [],
    currentCard: null,
    calledNumbers: [],
    isHost: false,
    ws: null,
    pingInterval: null
};

// API Base URL
const API_BASE = window.location.origin;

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
    console.log('Showing screen:', screenId);
    const screens = document.querySelectorAll('.screen');
    screens.forEach(screen => {
        screen.classList.remove('active');
        screen.style.display = 'none'; // Extra safety
    });

    const target = document.getElementById(screenId);
    if (target) {
        target.classList.add('active');
        target.style.display = 'block'; // Ensure it's visible
    } else {
        console.error('Screen not found:', screenId);
    }
}

function hideScreen(screenId) {
    console.log('Hiding screen:', screenId);
    const screen = document.getElementById(screenId);
    if (screen) {
        screen.classList.remove('active');
        screen.style.display = 'none';
    }
}

// Event Listeners Setup
function setupEventListeners() {
    console.log('Setting up event listeners...');
    const btnCreate = document.getElementById('btn-create');
    if (btnCreate) btnCreate.onclick = () => createRoom('75');

    const btnQuickPlay = document.getElementById('btn-quick-play');
    if (btnQuickPlay) btnQuickPlay.onclick = quickPlay;

    const btnStart = document.getElementById('btn-start');
    if (btnStart) btnStart.onclick = startGame;

    const btnClaim = document.getElementById('btn-claim');
    if (btnClaim) btnClaim.onclick = claimBingo;

    const btnNewGame = document.getElementById('btn-new-game');
    if (btnNewGame) btnNewGame.onclick = () => {
        location.reload();
    };
}

// Initialize Application
async function init() {
    try {
        console.log('Init started');

        if (tg) {
            tg.ready();
            tg.expand();
        }

        // Immediately show lobby if we are not doing a specific action
        const urlParams = new URLSearchParams(window.location.search);
        const action = urlParams.get('action');
        const roomCode = urlParams.get('room');
        const variant = urlParams.get('variant') || '75';

        if (!action && !roomCode) {
            showScreen('lobby-screen');
        }

        // Setup Player ID
        const user = tg?.initDataUnsafe?.user;
        if (user) {
            state.playerId = `tg_${user.id}`;
        } else {
            state.playerId = getLocalPlayerId();
        }
        
        // Apply theme
        if (tg?.colorScheme === 'dark') {
            document.body.classList.add('telegram-dark');
        }
        
        setupEventListeners();
        
        // Handle actions
        if (action === 'create') {
            showScreen('lobby-screen');
            await createRoom(variant);
        } else if (roomCode) {
            showScreen('lobby-screen');
            await joinRoomByCode(roomCode);
        }
        
        console.log('Init finished');
    } catch (error) {
        console.error('Init error:', error);
        showScreen('lobby-screen');
        alertUser('Welcome to Ethio Bingo!');
    }
}

// Room Management
async function createRoom(variant = '75') {
    try {
        const response = await fetch(`${API_BASE}/api/rooms`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                variant: variant,
                cards_per_player: 1,
                pattern: 'horizontal_line',
                auto_draw: true,
                draw_interval: 5,
                player_id: state.playerId
            })
        });
        
        if (!response.ok) throw new Error('Create room failed');

        const data = await response.json();
        state.roomId = data.room_id;
        state.isHost = true;
        
        document.getElementById('room-code').textContent = data.room_code;
        document.getElementById('room-variant').textContent = `${variant}-Ball`;
        document.getElementById('room-pattern').textContent = 'Horizontal Line';
        document.getElementById('room-info').style.display = 'block';
        document.getElementById('btn-start').style.display = 'block';
        
        await joinRoom(state.roomId);
    } catch (error) {
        console.error('Create room error:', error);
        alertUser('Failed to create room.');
    }
}

async function joinRoomByCode(roomCode) {
    try {
        await joinRoom(roomCode);
    } catch (error) {
        console.error('Join room error:', error);
        alertUser('Room not found.');
    }
}

async function joinRoom(roomId) {
    try {
        const response = await fetch(`${API_BASE}/api/rooms/${roomId}/join`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ player_id: state.playerId })
        });
        
        if (!response.ok) throw new Error('Join room failed');

        const data = await response.json();
        state.cards = data.cards;
        state.currentCard = data.cards[0];
        state.roomId = roomId;
        
        connectWebSocket(roomId);
        showScreen('lobby-screen');
    } catch (error) {
        console.error('Join room error:', error);
        throw error;
    }
}

async function quickPlay() {
    await createRoom('75');
    setTimeout(() => startGame(), 1000);
}

async function startGame() {
    try {
        const response = await fetch(`${API_BASE}/api/rooms/${state.roomId}/start`, {
            method: 'POST'
        });
        
        if (response.ok) {
            showGameScreen();
        }
    } catch (error) {
        console.error('Start game error:', error);
        alertUser('Failed to start game.');
    }
}

// WebSocket
function connectWebSocket(roomId) {
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${wsProtocol}//${window.location.host}/ws/${roomId}`;
    
    if (state.ws) state.ws.close();
    state.ws = new WebSocket(wsUrl);
    
    state.ws.onopen = () => console.log('WS Connected');
    state.ws.onmessage = (e) => {
        try {
            const msg = JSON.parse(e.data);
            handleWebSocketMessage(msg);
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
        case 'game_started': showGameScreen(); break;
        case 'number_drawn':
            addCalledNumber(msg.number);
            updateLastNumber(msg.number);
            autoMarkCard(msg.number);
            break;
        case 'claim_result': handleClaimResult(msg); break;
        case 'player_joined': addPlayerToList(msg.player); break;
    }
}

function showGameScreen() {
    showScreen('game-screen');
    renderCard(state.currentCard);
}

function renderCard(card) {
    const container = document.getElementById('card-container');
    if (!container || !card) return;
    container.innerHTML = '';

    const variant = card.variant || '75';
    const cardDiv = document.createElement('div');
    cardDiv.className = 'bingo-card';
    
    if (variant === '75') {
        const header = document.createElement('div');
        header.className = 'card-header';
        ['B', 'I', 'N', 'G', 'O'].forEach(l => {
            const el = document.createElement('div');
            el.className = 'card-column-label';
            el.textContent = l;
            header.appendChild(el);
        });
        cardDiv.appendChild(header);
    }
    
    const grid = document.createElement('div');
    grid.className = `card-grid card-grid-${variant}`;
    
    card.grid.forEach((row, ri) => {
        row.forEach((cell, ci) => {
            const el = document.createElement('div');
            el.className = 'card-cell';
            if (cell.free) {
                el.classList.add('free');
                el.textContent = 'FREE';
            } else if (cell.value === null) {
                el.classList.add('blank');
            } else {
                el.textContent = cell.value;
                if (cell.marked) el.classList.add('marked');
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

function autoMarkCard(num) {
    if (!state.currentCard) return;
    let up = false;
    state.currentCard.grid.forEach(r => r.forEach(c => {
        if (c.value === num && !c.marked) { c.marked = true; up = true; }
    }));
    if (up) {
        renderCard(state.currentCard);
        if (tg?.HapticFeedback) tg.HapticFeedback.impactOccurred('light');
    }
}

function addCalledNumber(num) {
    state.calledNumbers.push(num);
    const strip = document.getElementById('called-numbers-strip');
    if (strip) {
        const el = document.createElement('div');
        el.className = 'called-number-chip';
        el.textContent = num;
        strip.appendChild(el);
        strip.scrollLeft = strip.scrollWidth;
    }
    const counter = document.getElementById('numbers-called');
    if (counter) counter.textContent = state.calledNumbers.length;
}

function updateLastNumber(num) {
    const el = document.getElementById('last-number');
    if (el) el.textContent = num;
}

async function claimBingo() {
    try {
        const response = await fetch(`${API_BASE}/api/rooms/${state.roomId}/claim`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ player_id: state.playerId, card_id: state.currentCard.id })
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
    if (msg.valid) {
        const el = document.getElementById('winner-message');
        if (el) el.textContent = msg.player_id === state.playerId ? 'You won!' : 'Another player won.';
        showScreen('winner-screen');
    }
}

function addPlayerToList(p) {
    const container = document.getElementById('players-container');
    if (!container) return;
    const el = document.createElement('div');
    el.className = 'player-item';
    el.innerHTML = `<div class="player-avatar">${p.name.charAt(0).toUpperCase()}</div><div>${p.name}</div>`;
    container.appendChild(el);
}

// Start App
init();
