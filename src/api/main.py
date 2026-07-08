"""
FastAPI application for Ethio Bingo.

Serves the REST API, WebSocket real-time updates, and the Telegram Mini
App frontend. All persistence goes through the service layer
(`RoomService`, `WalletService`, `AdminService`), which in turn talk to
Cloud Firestore via `src/repositories`.

Game model: there is exactly one live global session at a time (see
`RoomService.get_or_create_waiting_session`). Players pick a cartela
number (1-100) to reserve it for free; everyone who reserved one is
charged together the instant the 30s lobby countdown ends and the round
starts - a single player online is enough, exactly like a physical hall
with one number-caller and any number of cards in play.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, Set

from fastapi import Body, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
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
    TooManyCartelasError,
    WalletService,
)
from src.services.admin_service import AdminService, NotSuperAdminError
from src.services.wallet_service import InvalidAmountError, TransactionNotFoundError, WithdrawalAddressMissingError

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
_admin_service: AdminService | None = None
# room_id -> True while a lobby countdown / auto-draw loop is already
# running for it, so we never double-schedule background tasks.
_active_lobby_timers: Set[str] = set()
_active_draw_loops: Set[str] = set()

# How long every connected player sees the winner + their full card
# before the payout is credited and the next round opens. Kept short and
# fixed rather than configurable, since it's a UX beat, not a game rule.
WINNER_CELEBRATION_SECONDS = 2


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


def get_admin_service() -> AdminService:
    global _admin_service
    if _admin_service is None:
        _admin_service = AdminService()
    return _admin_service


async def require_admin(x_telegram_id: str | None) -> str:
    if not x_telegram_id or not await get_admin_service().is_admin(x_telegram_id):
        raise HTTPException(status_code=403, detail="Admin access required")
    return x_telegram_id


async def require_super_admin(x_telegram_id: str | None) -> str:
    if not x_telegram_id or not await get_admin_service().is_super_admin(x_telegram_id):
        raise HTTPException(status_code=403, detail="Super admin access required")
    return x_telegram_id


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_firebase()
    try:
        await get_admin_service().ensure_super_admin_bootstrapped()
        await get_admin_service().ensure_default_payment_methods()
    except Exception:  # noqa: BLE001
        logger.exception("Startup admin/payment bootstrap failed (Firestore not reachable yet?)")
    try:
        await resume_active_room_if_needed()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to resume the active room after restart")
    logger.info("Ethio Bingo API starting up")
    yield
    logger.info("Ethio Bingo API shutting down")


async def resume_active_room_if_needed():
    """A round's countdown/draw loop lives as an in-process asyncio task,
    tracked only in memory. If the process restarts (a crash, a deploy, or
    the dev auto-reloader) while a round is mid-countdown or mid-draw, that
    task is gone - but Firestore still says the round is "waiting" or
    "running", so it would otherwise sit there forever with no numbers
    being drawn until the process happens to restart again. This resumes
    it immediately on startup instead."""
    room_service = get_room_service()
    room = await room_service.rooms.get_latest()
    if not room:
        return

    if room.state == "running":
        logger.info("Resuming auto-draw loop for room %s after restart", room.id)
        if room.id not in _active_draw_loops:
            _active_draw_loops.add(room.id)
            asyncio.create_task(auto_draw_task(room.id))
    elif room.state == "finishing" and room.pending_winner:
        # A restart happened mid-celebration - we can't resume a sleep
        # across a process restart, so finalize immediately rather than
        # leaving the round stuck in "finishing" forever with no one able
        # to start the next round.
        logger.info("Resuming stuck 'finishing' room %s after restart - finalizing immediately", room.id)
        pending = room.pending_winner
        await get_room_service().finalize_win(room.id, pending["player_id"], pending["card_id"])
    elif room.state == "waiting" and room.taken_cartelas and room.countdown_started_at:
        started_at = room.countdown_started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
        remaining = max(room.countdown_seconds - elapsed, 0)
        logger.info("Resuming lobby countdown for room %s (%.0fs remaining) after restart", room.id, remaining)
        if room.id not in _active_lobby_timers:
            _active_lobby_timers.add(room.id)
            asyncio.create_task(lobby_countdown_task(room.id, initial_wait=remaining))


app = FastAPI(title="Ethio Bingo API", version="4.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Without this, an unhandled error (e.g. a Firestore config problem)
    just returns a bare 500 with no detail, and the Mini App shows a dead
    generic error with nothing to debug from - especially bad since this
    runs inside Telegram's mobile WebView where there's no devtools
    console to check. Logging the full traceback server-side and always
    surfacing a real (if generic) message to the client makes failures
    diagnosable instead of a black box."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    from fastapi.responses import JSONResponse

    detail = str(exc) if settings.debug else "Internal server error - please try again."
    return JSONResponse(status_code=500, content={"detail": detail})

app.mount("/static", StaticFiles(directory="src/static"), name="static")
templates = Jinja2Templates(directory="src/templates")

UPLOADS_DIR = "src/static/uploads/deposits"
os.makedirs(UPLOADS_DIR, exist_ok=True)


def _save_screenshot(data_url: str) -> str:
    """Decodes a data URL (e.g. "data:image/jpeg;base64,...") uploaded from
    the Mini App's deposit form and saves it to disk so admins can view it
    when reviewing the deposit. Returns the served URL.

    NOTE: this saves to local container disk, which is fine for review
    purposes but is NOT persisted across redeploys/restarts unless a
    volume is mounted at src/static/uploads - for long-term storage, point
    this at S3/Cloud Storage instead."""
    import base64
    import re
    import uuid

    match = re.match(r"^data:(image/\w+);base64,(.+)$", data_url)
    if not match:
        raise ValueError("screenshot_base64 must be an image data URL")
    mime, encoded = match.groups()
    ext = mime.split("/")[-1].replace("jpeg", "jpg")
    if len(encoded) > 8_000_000:  # ~6MB decoded ceiling, generous for a phone screenshot
        raise ValueError("Screenshot is too large")
    try:
        raw = base64.b64decode(encoded)
    except Exception:
        raise ValueError("Invalid image data")
    filename = f"{uuid.uuid4()}.{ext}"
    with open(os.path.join(UPLOADS_DIR, filename), "wb") as f:
        f.write(raw)
    return f"/static/uploads/deposits/{filename}"


@app.get("/")
async def root():
    return {"message": "Ethio Bingo API", "version": "4.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/app", response_class=HTMLResponse)
async def mini_app(request: Request):
    """Serve the Telegram Mini App frontend."""
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/admin", response_class=HTMLResponse)
async def admin_app(request: Request):
    """Serve the admin panel (client-side gated by Telegram id check against
    the /api/admin/* endpoints - see AdminService)."""
    return templates.TemplateResponse("admin.html", {"request": request})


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
        "cards_per_player": room.cards_per_player,
        "players": players or [],
    }


async def _players_in_room(room_id: str) -> list:
    cards = await get_room_service().cards.list_by_room(room_id)
    player_repo = PlayerRepository()
    out = []
    for c in cards:
        try:
            p = await player_repo.get_by_id(c.owner_id)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to load player %s for room %s", c.owner_id, room_id)
            p = None
        out.append({
            "id": c.owner_id,
            "name": p.display_name if p else "Player",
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


@app.get("/api/session/{room_id}/my-card")
async def get_my_card(room_id: str, player_id: str):
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    if not cards:
        return {"card": None}
    card = cards[0]
    return {"card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number}}


@app.get("/api/session/{room_id}/my-cards")
async def get_my_cards(room_id: str, player_id: str):
    """Returns ALL cartelas this player holds in the round (up to
    `cards_per_player`, currently 2) - players may optionally play two
    cartelas at once."""
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    return {
        "cards": [
            {"id": c.id, "grid": c.grid, "variant": c.variant, "cartela_number": c.cartela_number}
            for c in cards
        ]
    }


@app.post("/api/session/{room_id}/select-cartela")
async def select_cartela(room_id: str, payload: dict = Body(...)):
    """Body: {player_id, cartela_number}. Just reserves the cartela and
    generates the player's card - nothing is charged until the round
    actually starts (see lobby_countdown_task)."""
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
    except TooManyCartelasError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InsufficientBalanceError:
        raise HTTPException(status_code=402, detail="Insufficient balance - please deposit to join")

    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)

    await manager.broadcast(room_id, {
        "type": "player_joined",
        "player": {"id": player_id, "name": player.display_name if player else "Player", "cartela_number": cartela_number},
        "taken_cartelas": room.taken_cartelas,
    })

    # Kick off the lobby countdown the moment the first player joins.
    if room_id not in _active_lobby_timers:
        _active_lobby_timers.add(room_id)
        asyncio.create_task(lobby_countdown_task(room_id))

    return {
        "message": "Cartela reserved",
        "card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number},
        "room": _room_summary(room),
    }


@app.post("/api/session/{room_id}/release-cartela")
async def release_cartela(room_id: str, payload: dict = Body(...)):
    """Body: {player_id, card_id?}. Lets a player change their mind before
    the round starts - free to do since nothing was charged yet. If
    card_id is omitted, releases every cartela the player holds."""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")
    try:
        room = await get_room_service().release_cartela(room_id, player_id, card_id=card_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await manager.broadcast(room_id, {"type": "player_left", "player_id": player_id, "taken_cartelas": room.taken_cartelas})
    return {"room": _room_summary(room)}


@app.post("/api/session/{room_id}/claim")
async def claim_bingo(room_id: str, payload: dict = Body(...)):
    """Submit a bingo claim. Body: {player_id, card_id}

    Winner flow: the instant a claim is valid AND wins the settlement race
    (see RoomService.attempt_claim), the winner + their full card is
    broadcast to every connected player immediately. Only after a fixed
    2-second celebration window does the payout actually get credited and
    the round close out - giving everyone a moment to see who won and what
    their card looked like before the next round starts."""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id or not card_id:
        raise HTTPException(status_code=400, detail="player_id and card_id are required")

    try:
        outcome = await get_room_service().attempt_claim(room_id, player_id, card_id)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    if not outcome.is_valid or not outcome.won_lock:
        return {"valid": False, "message": outcome.message, "payout": 0}

    player = await PlayerRepository().get_by_id(player_id)
    player_name = player.display_name if player else "Player"
    card_payload = {
        "cartela_number": outcome.card.cartela_number,
        "grid": outcome.card.grid,
    }

    # Broadcast to EVERY connected client (including the winner) before
    # the delay, so the celebration is visible globally the instant the
    # win happens, not after the payout is settled.
    await manager.broadcast(room_id, {
        "type": "winner_announced",
        "player_id": player_id,
        "player_name": player_name,
        "card": card_payload,
        "celebration_seconds": WINNER_CELEBRATION_SECONDS,
    })

    await asyncio.sleep(WINNER_CELEBRATION_SECONDS)

    payout = await get_room_service().finalize_win(room_id, player_id, card_id)

    await manager.broadcast(room_id, {
        "type": "game_finished",
        "player_id": player_id,
        "player_name": player_name,
        "card": card_payload,
        "payout": payout,
    })

    return {"valid": True, "message": "Bingo! Valid winning pattern.", "status": "accepted", "payout": payout}


# ---------------------------------------------------------------------------
# Wallet: balance, deposits, withdrawals
# ---------------------------------------------------------------------------

@app.get("/api/wallet/{player_id}")
async def get_wallet(player_id: str):
    wallet = await get_wallet_service().get_or_create_wallet(player_id)
    return {
        "player_id": player_id,
        "balance": wallet.balance,
        "bonus_balance": wallet.bonus_balance,
        "won_balance": wallet.won_balance,
        "lifetime_deposited": wallet.lifetime_deposited,
    }


@app.get("/api/payment-methods")
async def list_payment_methods():
    methods = await get_admin_service().list_payment_methods(active_only=True)
    return {
        "methods": [
            {
                "id": m.id,
                "key": m.key,
                "name": m.name,
                "account_info": m.account_info,
                "account_holder": m.account_holder,
                "instructions": m.instructions,
                "supports_deposit": m.supports_deposit,
                "supports_withdrawal": m.supports_withdrawal,
            }
            for m in methods
        ]
    }


@app.get("/api/wallet/{player_id}/limits")
async def get_wallet_limits(player_id: str):
    s = await get_admin_service().get_settings()
    return {
        "min_deposit": s.min_deposit,
        "max_deposit": s.max_deposit,
        "min_withdrawal": s.min_withdrawal,
        "max_withdrawal": s.max_withdrawal,
        "stake_amount": s.stake_amount,
    }


@app.post("/api/wallet/{player_id}/deposit")
async def request_deposit(player_id: str, payload: dict = Body(...)):
    """Body: {amount, payment_method, screenshot_base64?}. Player says they
    already sent the money; an admin approves it after checking their own
    account. `screenshot_base64` is an optional data URL
    (e.g. "data:image/jpeg;base64,...") of the payment confirmation."""
    amount = payload.get("amount")
    payment_method = payload.get("payment_method")
    screenshot_base64 = payload.get("screenshot_base64")
    if amount is None or not payment_method:
        raise HTTPException(status_code=400, detail="amount and payment_method are required")
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="amount must be a number")

    screenshot_url = None
    if screenshot_base64:
        try:
            screenshot_url = _save_screenshot(screenshot_base64)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    try:
        txn = await get_wallet_service().request_deposit(
            player_id, amount, payment_method, screenshot_url=screenshot_url
        )
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {"message": "Deposit request submitted - awaiting admin approval", "transaction_id": txn.id, "amount": amount}


@app.get("/api/wallet/{player_id}/withdrawal-accounts")
async def get_withdrawal_accounts(player_id: str):
    player = await PlayerRepository().get_by_id(player_id)
    return {"accounts": player.withdrawal_accounts if player else {}}


@app.post("/api/wallet/{player_id}/withdrawal-accounts")
async def set_withdrawal_account(player_id: str, payload: dict = Body(...)):
    """Body: {method_key, address}. Players must set this once per method
    before they can withdraw through it."""
    method_key = payload.get("method_key")
    address = payload.get("address")
    if not method_key or not address:
        raise HTTPException(status_code=400, detail="method_key and address are required")
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found - please open the game via Telegram /start first")
    await player_repo.set_withdrawal_account(player_id, method_key, address)
    return {"message": "Withdrawal address saved"}


@app.post("/api/wallet/{player_id}/withdraw")
async def request_withdrawal(player_id: str, payload: dict = Body(...)):
    """Body: {amount, payment_method, legal_name}. Uses the withdrawal
    address already saved for that method."""
    amount = payload.get("amount")
    payment_method = payload.get("payment_method")
    legal_name = payload.get("legal_name")
    if amount is None or not payment_method or not legal_name:
        raise HTTPException(status_code=400, detail="amount, payment_method and legal_name are required")
    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="amount must be a number")

    player = await PlayerRepository().get_by_id(player_id)
    address = (player.withdrawal_accounts or {}).get(payment_method) if player else None
    if not address:
        raise HTTPException(status_code=400, detail=f"Set your {payment_method} withdrawal address first")

    try:
        txn = await get_wallet_service().request_withdrawal(player_id, amount, payment_method, legal_name, address)
    except WithdrawalAddressMissingError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InsufficientBalanceError as e:
        raise HTTPException(status_code=402, detail=str(e))

    return {"message": "Withdrawal request submitted - awaiting admin approval", "transaction_id": txn.id, "amount": amount}


@app.get("/api/wallet/{player_id}/transactions")
async def get_transactions(player_id: str, limit: int = 20):
    txns = await get_wallet_service().transaction_repo.list_by_player(player_id, limit)
    return {
        "transactions": [
            {
                "id": t.id,
                "type": t.type,
                "amount": t.amount,
                "status": t.status,
                "payment_method": t.payment_method,
                "note": t.note,
                "created_at": t.created_at.isoformat(),
            }
            for t in txns
        ]
    }


# ---------------------------------------------------------------------------
# Player preferences (auto-bingo toggle)
# ---------------------------------------------------------------------------

@app.post("/api/player/{player_id}/auto-bingo")
async def set_auto_bingo(player_id: str, payload: dict = Body(...)):
    enabled = bool(payload.get("enabled"))
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        # Web-only / not-yet-registered players: preference just lives
        # client-side until they register via the bot.
        return {"enabled": enabled, "persisted": False}
    await player_repo.set_auto_bingo(player_id, enabled)
    return {"enabled": enabled, "persisted": True}


@app.get("/api/player/{player_id}")
async def get_player_prefs(player_id: str):
    player = await PlayerRepository().get_by_id(player_id)
    if not player:
        return {"auto_bingo_enabled": False, "display_name": None, "registered": False}
    return {
        "auto_bingo_enabled": player.auto_bingo_enabled,
        "display_name": player.display_name,
        "registered": player.is_registered,
    }


@app.get("/api/profile/{player_id}")
async def get_profile(player_id: str):
    """Everything the profile drawer needs in one call: identity fields
    the backend actually knows (phone, registration status) plus the full
    wallet breakdown (deposited vs. won vs. bonus). Telegram-specific
    fields like username are read client-side from the Mini App's own
    initData instead of round-tripping them here."""
    player = await PlayerRepository().get_by_id(player_id)
    wallet = await get_wallet_service().get_or_create_wallet(player_id)
    return {
        "player_id": player_id,
        "telegram_id": player.telegram_id if player else None,
        "display_name": player.display_name if player else None,
        "phone_number": player.phone_number if player else None,
        "registration_state": player.registration_state if player else "unregistered",
        "is_registered": player.is_registered if player else False,
        "balance": wallet.balance,
        "won_balance": wallet.won_balance,
        "bonus_balance": wallet.bonus_balance,
        "lifetime_deposited": wallet.lifetime_deposited,
    }


# ---------------------------------------------------------------------------
# Admin endpoints - gated by X-Telegram-Id header via AdminService
# ---------------------------------------------------------------------------

@app.get("/api/admin/me")
async def admin_me(x_telegram_id: str | None = Header(default=None)):
    admin_service = get_admin_service()
    is_admin = bool(x_telegram_id) and await admin_service.is_admin(x_telegram_id)
    is_super = bool(x_telegram_id) and await admin_service.is_super_admin(x_telegram_id)
    return {"is_admin": is_admin, "is_super_admin": is_super}


@app.get("/api/admin/admins")
async def admin_list_admins(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    admins = await get_admin_service().list_admins()
    return {"admins": [{"telegram_id": a.telegram_id, "is_super_admin": a.is_super_admin, "added_by": a.added_by} for a in admins]}


@app.post("/api/admin/admins")
async def admin_add_admin(payload: dict = Body(...), x_telegram_id: str | None = Header(default=None)):
    requester = await require_super_admin(x_telegram_id)
    new_id = payload.get("telegram_id")
    if not new_id:
        raise HTTPException(status_code=400, detail="telegram_id is required")
    try:
        admin = await get_admin_service().add_admin(requester, str(new_id))
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"telegram_id": admin.telegram_id}


@app.delete("/api/admin/admins/{telegram_id}")
async def admin_remove_admin(telegram_id: str, x_telegram_id: str | None = Header(default=None)):
    requester = await require_super_admin(x_telegram_id)
    try:
        await get_admin_service().remove_admin(requester, telegram_id)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"message": "Admin removed"}


@app.get("/api/admin/payment-methods")
async def admin_list_payment_methods(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    methods = await get_admin_service().list_payment_methods()
    return {
        "methods": [
            {
                "id": m.id,
                "key": m.key,
                "name": m.name,
                "account_info": m.account_info,
                "account_holder": m.account_holder,
                "instructions": m.instructions,
                "active": m.active,
                "supports_deposit": m.supports_deposit,
                "supports_withdrawal": m.supports_withdrawal,
                "display_order": m.display_order,
            }
            for m in methods
        ]
    }


@app.post("/api/admin/payment-methods")
async def admin_upsert_payment_method(payload: dict = Body(...), x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    method = await get_admin_service().upsert_payment_method(
        key=payload.get("key"),
        name=payload.get("name"),
        account_info=payload.get("account_info"),
        account_holder=payload.get("account_holder"),
        instructions=payload.get("instructions"),
        active=payload.get("active", True),
        supports_deposit=payload.get("supports_deposit", True),
        supports_withdrawal=payload.get("supports_withdrawal", True),
        display_order=payload.get("display_order", 0),
        method_id=payload.get("id"),
    )
    return {"id": method.id}


@app.delete("/api/admin/payment-methods/{method_id}")
async def admin_delete_payment_method(method_id: str, x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    await get_admin_service().delete_payment_method(method_id)
    return {"message": "Payment method deleted"}


@app.get("/api/admin/settings")
async def admin_get_settings(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    s = await get_admin_service().get_settings()
    return s.model_dump()


@app.put("/api/admin/settings")
async def admin_update_settings(payload: dict = Body(...), x_telegram_id: str | None = Header(default=None)):
    requester = await require_super_admin(x_telegram_id)
    try:
        s = await get_admin_service().update_settings(requester, payload)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return s.model_dump()


@app.get("/api/admin/deposits/pending")
async def admin_pending_deposits(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    txns = await get_wallet_service().list_pending_topups()
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": t.amount, "payment_method": t.payment_method, "created_at": t.created_at.isoformat(),
            "screenshot_url": t.screenshot_url,
        })
    return {"deposits": out}


@app.post("/api/admin/deposits/{transaction_id}/approve")
async def admin_approve_deposit(transaction_id: str, x_telegram_id: str | None = Header(default=None)):
    admin_id = await require_admin(x_telegram_id)
    try:
        txn = await get_wallet_service().approve_topup(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.post("/api/admin/deposits/{transaction_id}/reject")
async def admin_reject_deposit(transaction_id: str, payload: dict = Body(default={}), x_telegram_id: str | None = Header(default=None)):
    admin_id = await require_admin(x_telegram_id)
    try:
        txn = await get_wallet_service().reject_topup(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.get("/api/admin/withdrawals/pending")
async def admin_pending_withdrawals(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    txns = await get_wallet_service().list_pending_withdrawals()
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": abs(t.amount), "payment_method": t.payment_method, "legal_name": t.legal_name,
            "withdrawal_address": t.withdrawal_address, "created_at": t.created_at.isoformat(),
        })
    return {"withdrawals": out}


@app.post("/api/admin/withdrawals/{transaction_id}/approve")
async def admin_approve_withdrawal(transaction_id: str, x_telegram_id: str | None = Header(default=None)):
    admin_id = await require_admin(x_telegram_id)
    try:
        txn = await get_wallet_service().approve_withdrawal(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.post("/api/admin/withdrawals/{transaction_id}/reject")
async def admin_reject_withdrawal(transaction_id: str, payload: dict = Body(default={}), x_telegram_id: str | None = Header(default=None)):
    admin_id = await require_admin(x_telegram_id)
    try:
        txn = await get_wallet_service().reject_withdrawal(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.get("/api/admin/report")
async def admin_report(x_telegram_id: str | None = Header(default=None)):
    await require_admin(x_telegram_id)
    room = await get_room_service().get_or_create_waiting_session()
    pending_deposits = await get_wallet_service().list_pending_topups()
    pending_withdrawals = await get_wallet_service().list_pending_withdrawals()
    return {
        "room_state": room.state,
        "players_in_round": len(room.taken_cartelas),
        "prize_pool": room.prize_pool,
        "called_numbers": len(room.called_numbers),
        "pending_deposits": len(pending_deposits),
        "pending_withdrawals": len(pending_withdrawals),
    }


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

async def lobby_countdown_task(room_id: str, initial_wait: float | None = None):
    """Gives players `countdown_seconds` (default 30s) to reserve a cartela
    after the first one joins, then charges everyone who reserved one and
    starts the round. A single player is enough - there's always "the
    house" drawing the balls.

    `initial_wait` overrides the full countdown - used when resuming a
    countdown that was already partway through before a server restart."""
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

    wait_seconds = room.countdown_seconds if initial_wait is None else initial_wait
    await manager.broadcast(room_id, {"type": "countdown_started", "seconds": wait_seconds})
    await asyncio.sleep(wait_seconds)

    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

    _active_lobby_timers.discard(room_id)

    if room.state != "waiting":
        return  # someone else already started/cancelled it

    started_room, dropped = await get_room_service().charge_and_start(room_id)

    if dropped:
        for player_id in dropped:
            await manager.broadcast(room_id, {
                "type": "player_dropped",
                "player_id": player_id,
                "message": "Removed from the round - insufficient balance when the round started.",
            })

    if started_room is None:
        await manager.broadcast(room_id, {
            "type": "round_cancelled",
            "message": "Nobody could be charged when the round started. Pick a cartela to start a new round.",
        })
        return

    await manager.broadcast(room_id, {
        "type": "game_started",
        "room_id": room_id,
        "taken_cartelas": started_room.taken_cartelas,
        "prize_pool": started_room.prize_pool,
    })
    if room_id not in _active_draw_loops:
        _active_draw_loops.add(room_id)
        asyncio.create_task(auto_draw_task(room_id))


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
