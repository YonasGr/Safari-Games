"""
FastAPI application for Safari Bingo.

Serves the REST API, WebSocket real-time updates, and the Telegram Mini
App frontend. All persistence goes through `RoomService` / `WalletService`,
which in turn talk to Cloud Firestore via `src/repositories`.

Game model: there is exactly one live global session at a time (see
`RoomService.get_or_create_waiting_session`). Players pick a cartela
number (1-100) to join, which charges their wallet the stake; once enough
players have joined (or the lobby countdown ends), the round starts
automatically and runs until someone claims a valid bingo.
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, Set

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.core.config import settings
from src.core.firebase import init_firebase
from src.repositories import PlayerRepository
from src.services import (
    CartelaTakenError,
    InsufficientBalanceError,
    InvalidStateError,
    RoomNotFoundError,
    RoomService,
    WalletService,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WebSocket connection manager - broadcasts session events to connected
# clients. Kept in-process; Firestore is the source of truth so a restart
# never loses game state, only live socket connections.
# ---------------------------------------------------------------------------
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, Set[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, room_id: str):
        await websocket.accept()
        self.active_connections.setdefault(room_id, set()).add(websocket)

    def disconnect(self, websocket: WebSocket, room_id: str):
        if room_id in self.active_connections:
            self.active_connections[room_id].discard(websocket)
            if not self.active_connections[room_id]:
                del self.active_connections[room_id]

    async def broadcast(self, room_id: str, message: dict):
        dead = set()
        for connection in self.active_connections.get(room_id, set()):
            try:
                await connection.send_json(message)
            except Exception:
                dead.add(connection)
        for connection in dead:
            self.disconnect(connection, room_id)


manager = ConnectionManager()

# Lazily-created singletons - keeps `import src.api.main` cheap and
# side-effect-free (useful for tests, tooling, etc.).
_room_service: RoomService | None = None
_wallet_service: WalletService | None = None
# room_id -> True while a lobby countdown / auto-draw loop is already
# running for it, so we never double-schedule background tasks.
_active_lobby_timers: Set[str] = set()
_active_draw_loops: Set[str] = set()


def get_room_service() -> RoomService:
    global _room_service
    if _room_service is None:
        _room_service = RoomService()
    return _room_service


def get_wallet_service() -> WalletService:
    global _wallet_service
    if _wallet_service is None:
        _wallet_service = WalletService()
    return _wallet_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_firebase()
    logger.info("Safari Bingo API starting up")
    yield
    logger.info("Safari Bingo API shutting down")


app = FastAPI(title="Safari Bingo API", version="3.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="src/static"), name="static")
templates = Jinja2Templates(directory="src/templates")


@app.get("/")
async def root():
    return {"message": "Safari Bingo API", "version": "3.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/app", response_class=HTMLResponse)
async def mini_app(request: Request):
    """Serve the Telegram Mini App frontend."""
    return templates.TemplateResponse("index.html", {"request": request})


def _room_summary(room, players=None) -> dict:
    return {
        "id": room.id,
        "state": room.state,
        "variant": room.variant,
        "pattern": room.pattern.get("id"),
        "called_numbers": room.called_numbers,
        "winners": room.winners,
        "stake_amount": room.stake_amount,
        "prize_pool": room.prize_pool,
        "taken_cartelas": room.taken_cartelas,
        "min_players_to_start": room.min_players_to_start,
        "countdown_seconds": room.countdown_seconds,
        "draw_interval": room.draw_interval,
        "players": players or [],
    }


async def _players_in_room(room_id: str) -> list:
    cards = await get_room_service().cards.list_by_room(room_id)
    player_repo = PlayerRepository()
    out = []
    for c in cards:
        p = await player_repo.get_by_id(c.owner_id)
        out.append({
            "id": c.owner_id,
            "name": p.display_name if p else c.owner_id,
            "cartela_number": c.cartela_number,
        })
    return out


# ---------------------------------------------------------------------------
# Global session endpoints
# ---------------------------------------------------------------------------

@app.get("/api/session")
async def get_session():
    """Always returns *the* current global session - waiting, running, or
    (briefly, right after a win) finished. The mini app polls/loads this on
    open to decide whether to show the cartela picker or a spectate view."""
    room = await get_room_service().get_or_create_waiting_session()
    players = await _players_in_room(room.id)
    return _room_summary(room, players)


@app.get("/api/session/{room_id}")
async def get_session_by_id(room_id: str):
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    players = await _players_in_room(room_id)
    return _room_summary(room, players)


@app.get("/api/wallet/{player_id}")
async def get_wallet(player_id: str):
    wallet = await get_wallet_service().get_or_create_wallet(player_id)
    return {"player_id": player_id, "balance": wallet.balance}


@app.get("/api/session/{room_id}/my-card")
async def get_my_card(room_id: str, player_id: str):
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    if not cards:
        return {"card": None}
    card = cards[0]
    return {"card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number}}


@app.post("/api/session/{room_id}/select-cartela")
async def select_cartela(room_id: str, payload: dict = Body(...)):
    """Body: {player_id, cartela_number}. Charges the stake and generates
    the player's card for this round."""
    player_id = payload.get("player_id")
    cartela_number = payload.get("cartela_number")
    if not player_id or cartela_number is None:
        raise HTTPException(status_code=400, detail="player_id and cartela_number are required")

    try:
        cartela_number = int(cartela_number)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="cartela_number must be an integer")

    try:
        room, card = await get_room_service().select_cartela(room_id, player_id, cartela_number)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CartelaTakenError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InsufficientBalanceError:
        raise HTTPException(status_code=402, detail="Insufficient balance - please top up to join")

    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)

    await manager.broadcast(room_id, {
        "type": "player_joined",
        "player": {"id": player_id, "name": player.display_name if player else player_id, "cartela_number": cartela_number},
        "taken_cartelas": room.taken_cartelas,
        "prize_pool": room.prize_pool,
    })

    # Kick off the lobby countdown the moment the first player joins.
    if room_id not in _active_lobby_timers:
        _active_lobby_timers.add(room_id)
        asyncio.create_task(lobby_countdown_task(room_id))

    return {
        "message": "Cartela selected",
        "card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number},
        "room": _room_summary(room),
    }


@app.post("/api/session/{room_id}/claim")
async def claim_bingo(room_id: str, payload: dict = Body(...)):
    """Submit a bingo claim. Body: {player_id, card_id}"""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id or not card_id:
        raise HTTPException(status_code=400, detail="player_id and card_id are required")

    try:
        is_valid, message, claim, payout = await get_room_service().claim_bingo(room_id, player_id, card_id)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    await manager.broadcast(room_id, {
        "type": "claim_result",
        "player_id": player_id,
        "valid": is_valid,
        "message": message,
        "payout": payout,
    })

    return {"valid": is_valid, "message": message, "status": claim.status, "payout": payout}


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
    """Real-time channel for session events (number drawn, claims, players joining)."""
    await manager.connect(websocket, room_id)
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, room_id)


# ---------------------------------------------------------------------------
# Background tasks
# ---------------------------------------------------------------------------

async def lobby_countdown_task(room_id: str):
    """Gives players `countdown_seconds` to pick a cartela after the first
    one joins, then either starts the round (enough players) or cancels
    and refunds everyone (not enough players) so the room resets."""
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

    await manager.broadcast(room_id, {"type": "countdown_started", "seconds": room.countdown_seconds})
    await asyncio.sleep(room.countdown_seconds)

    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

    _active_lobby_timers.discard(room_id)

    if room.state != "waiting":
        return  # someone else already started/cancelled it

    if len(room.taken_cartelas) >= room.min_players_to_start:
        room = await get_room_service().start_game(room_id)
        await manager.broadcast(room_id, {"type": "game_started", "room_id": room_id})
        if room_id not in _active_draw_loops:
            _active_draw_loops.add(room_id)
            asyncio.create_task(auto_draw_task(room_id))
    else:
        await get_room_service().cancel_round(room_id)
        await manager.broadcast(room_id, {
            "type": "round_cancelled",
            "message": "Not enough players joined - stakes refunded. Pick a cartela to start a new round.",
        })


async def auto_draw_task(room_id: str):
    """Background task that draws numbers on a timer until the pool is
    empty, someone wins, or the room stops running."""
    try:
        while True:
            try:
                room = await get_room_service().get_room(room_id)
            except RoomNotFoundError:
                break

            if room.state != "running":
                break

            try:
                number, sequence = await get_room_service().draw_number(room_id)
            except InvalidStateError:
                break

            if number is None:
                break

            await manager.broadcast(room_id, {"type": "number_drawn", "number": number, "sequence": sequence})
            await asyncio.sleep(room.draw_interval)
    finally:
        _active_draw_loops.discard(room_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)
