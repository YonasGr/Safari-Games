"""
FastAPI application for Ethio Bingo.

Serves the REST API, WebSocket real-time updates, and the Telegram Mini
App frontend. All persistence goes through `RoomService`, which in turn
talks to Cloud Firestore via `src/repositories`.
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
from src.services import InvalidStateError, RoomNotFoundError, RoomService

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WebSocket connection manager - broadcasts room events to connected clients.
# Kept in-process (as in the original design); Firestore is the source of
# truth so a restart never loses game state, only live socket connections.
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

# RoomService (and the Firestore client it depends on) is created lazily on
# first use, not at import time - this keeps `import src.api.main` cheap
# and side-effect-free (useful for tests, tooling, etc.).
_room_service: RoomService | None = None


def get_room_service() -> RoomService:
    global _room_service
    if _room_service is None:
        _room_service = RoomService()
    return _room_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_firebase()
    logger.info("Ethio Bingo API starting up")
    yield
    logger.info("Ethio Bingo API shutting down")


app = FastAPI(title="Ethio Bingo API", version="2.0.0", lifespan=lifespan)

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
    return {"message": "Ethio Bingo API", "version": "2.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/app", response_class=HTMLResponse)
async def mini_app(request: Request):
    """Serve the Telegram Mini App frontend."""
    return templates.TemplateResponse("index.html", {"request": request})


# ---------------------------------------------------------------------------
# Room management endpoints
# ---------------------------------------------------------------------------

@app.post("/api/rooms")
async def create_room(payload: dict = Body(...)):
    """Create a new game room.

    Body: {variant, cards_per_player, pattern, auto_draw, draw_interval, player_id}
    """
    try:
        room = await get_room_service().create_room(
            host_id=payload.get("player_id"),
            variant=payload.get("variant", "75"),
            cards_per_player=payload.get("cards_per_player", 1),
            pattern=payload.get("pattern", "horizontal_line"),
            auto_draw=payload.get("auto_draw", True),
            draw_interval=payload.get("draw_interval", 5),
        )
        return {
            "room_id": room.id,
            "room_code": room.room_code,
            "variant": room.variant,
            "state": room.state,
            "pattern": room.pattern.get("id"),
            "created_at": room.created_at.isoformat(),
        }
    except Exception as e:  # noqa: BLE001
        logger.exception("Failed to create room")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/rooms/{room_id}")
async def get_room(room_id: str):
    """Get room details, including the list of players currently seated."""
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Room not found")

    cards = await get_room_service().cards.list_by_room(room_id)
    player_ids = list({c.owner_id for c in cards})

    player_repo = PlayerRepository()
    players = [p for p in [await player_repo.get_by_id(pid) for pid in player_ids] if p]

    return {
        "id": room.id,
        "host_id": room.host_id,
        "variant": room.variant,
        "state": room.state,
        "pattern": room.pattern,
        "called_numbers": room.called_numbers,
        "winners": room.winners,
        "players": [{"id": p.id, "name": p.display_name} for p in players],
        "auto_draw": room.auto_draw,
        "draw_interval": room.draw_interval,
    }


@app.post("/api/rooms/{room_id}/join")
async def join_room(room_id: str, payload: dict = Body(...)):
    """Join a game room. Body: {player_id}"""
    player_id = payload.get("player_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")

    try:
        room, cards = await get_room_service().join_room(room_id, player_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Room not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))

    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)

    await manager.broadcast(room_id, {
        "type": "player_joined",
        "player": {"id": player_id, "name": player.display_name if player else player_id},
    })

    return {
        "message": "Joined room successfully",
        "cards": [{"id": c.id, "grid": c.grid, "variant": c.variant} for c in cards],
    }


@app.post("/api/rooms/{room_id}/start")
async def start_game(room_id: str):
    """Host starts the game. Kicks off auto-draw if the room is configured for it."""
    try:
        room = await get_room_service().start_game(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Room not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await manager.broadcast(room_id, {"type": "game_started", "room_id": room_id})

    if room.auto_draw:
        asyncio.create_task(auto_draw_task(room_id))

    return {"message": "Game started", "state": "running"}


@app.post("/api/rooms/{room_id}/draw")
async def manual_draw(room_id: str):
    """Manually draw the next number (used when auto_draw is disabled)."""
    try:
        number, sequence = await get_room_service().draw_number(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Room not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if number is None:
        return {"message": "No more numbers to draw"}

    await manager.broadcast(room_id, {"type": "number_drawn", "number": number, "sequence": sequence})
    return {"number": number, "sequence": sequence}


@app.post("/api/rooms/{room_id}/claim")
async def claim_bingo(room_id: str, payload: dict = Body(...)):
    """Submit a bingo claim. Body: {player_id, card_id}"""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id or not card_id:
        raise HTTPException(status_code=400, detail="player_id and card_id are required")

    try:
        is_valid, message, claim = await get_room_service().claim_bingo(room_id, player_id, card_id)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    await manager.broadcast(room_id, {
        "type": "claim_result",
        "player_id": player_id,
        "valid": is_valid,
        "message": message,
    })

    return {"valid": is_valid, "message": message, "status": claim.status}


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
    """Real-time channel for room events (number drawn, claims, players joining)."""
    await manager.connect(websocket, room_id)
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, room_id)


async def auto_draw_task(room_id: str):
    """Background task that draws numbers on a timer until the pool is
    empty or the room stops running."""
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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)
