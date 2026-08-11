"""
FastAPI application for Safric Bingo.

Serves the REST API, WebSocket real-time updates, and the Telegram Mini
App frontend. All persistence goes through the service layer
(`RoomService`, `WalletService`, `AdminService`), which in turn talk to
Postgres (Supabase) via `src/repositories`.

Game model: there is exactly one live global session at a time (see
`RoomService.get_or_create_waiting_session`). Players pick a cartela
number (1-100) to reserve it for free; everyone who reserved one is
charged together the instant the 30s lobby countdown ends and the round
starts - a single player online is enough, exactly like a physical hall
with one number-caller and any number of cards in play.
"""
import asyncio
import base64
import logging
import os
import random
import re
import secrets
import string
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional, Set
from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.core.config import settings
from src.core.db import close_db, init_db
from src.core.admin_auth import ADMIN_SESSION_TTL_SECONDS, create_admin_session, verify_admin_session, verify_totp
from src.core.telegram_auth import extract_telegram_id
from src.models.schemas import (
    KENO_DRAW_COUNT,
    KENO_MAX_PICKS,
    KENO_MIN_PICKS,
    KENO_TOTAL_NUMBERS,
    MAX_ACTIVE_LINES,
    PARTIAL_MATCH_SYMBOLS,
    SLOT_SYMBOLS,
    WILD_SYMBOL,
    LinkCode,
)
from src.repositories import LinkCodeRepository, PaymentMethodRepository, PlayerRepository
from src.services import (
    CartelaTakenError,
    InsufficientBalanceError,
    InvalidStateError,
    KenoService,
    KenoUnavailableError,
    RoomNotFoundError,
    RoomService,
    SlotsService,
    SlotsUnavailableError,
    TooManyCartelasError,
    WalletService,
)
from src.services.admin_service import AdminService, NotSuperAdminError
from src.services.aviator_service import (
    AlreadyBetError,
    AviatorService,
    AviatorUnavailableError,
    InvalidRoundStateError,
    NoActiveBetError,
)
from src.services.bot_service import BotService
from src.services.broadcast_service import BroadcastPhoto, BroadcastService, BroadcastValidationError, validate_buttons
from src.services.sms_parser import extract_verification_url
from src.services.wallet_service import DuplicateTransactionError, InvalidAmountError, TransactionNotFoundError, WithdrawalAddressMissingError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WebSocket connection manager - broadcasts session events to connected
# clients. Kept in-process; the database is the source of truth so a
# restart never loses game state, only live socket connections.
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
        connections = tuple(self.active_connections.get(room_id, set()))

        async def send(connection: WebSocket) -> WebSocket | None:
            try:
                await connection.send_json(message)
            except Exception:
                return connection
            return None

        # A slow mobile connection must not make every other player wait for
        # its socket write.  Send all frames concurrently, then prune failed
        # sockets after the fan-out completes.
        dead = [socket for socket in await asyncio.gather(*(send(c) for c in connections)) if socket]
        for connection in dead:
            self.disconnect(connection, room_id)


manager = ConnectionManager()

# Lazily-created singletons - keeps `import src.api.main` cheap and
# side-effect-free (useful for tests, tooling, etc.).
_room_service: RoomService | None = None
_wallet_service: WalletService | None = None
_admin_service: AdminService | None = None
_link_codes: LinkCodeRepository | None = None
# room_id -> True while a lobby countdown / auto-draw loop is already
# running for it, so we never double-schedule background tasks.
_active_lobby_timers: Set[str] = set()
_active_draw_loops: Set[str] = set()

# Tie-break-only fairness window: when two or more auto-eligible cards
# complete a winning pattern on the exact same drawn number, anyone who
# won within this many seconds is tried LAST among the tied candidates
# (see auto_draw_task). This never blocks a genuine win - a recent
# winner still wins if they're the only one who completed the pattern -
# it only stops them from sweeping every close race.
RECENT_WINNER_DEPRIORITIZE_SECONDS = 15 * 60
# room_id -> True while a background bot-fill task is already trickling
# bots into that room, so a burst of /api/session polls doesn't launch
# several overlapping fill tasks for the same room.
_active_bot_fills: Set[str] = set()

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


_slots_service: SlotsService | None = None


def get_slots_service() -> SlotsService:
    global _slots_service
    if _slots_service is None:
        _slots_service = SlotsService()
    return _slots_service


_keno_service: KenoService | None = None


def get_keno_service() -> KenoService:
    global _keno_service
    if _keno_service is None:
        _keno_service = KenoService()
    return _keno_service


_aviator_service: AviatorService | None = None


def get_aviator_service() -> AviatorService:
    global _aviator_service
    if _aviator_service is None:
        _aviator_service = AviatorService()
    return _aviator_service


# Set by aviator_round_task, read by every /api/aviator/* route - the
# single shared round's current state. Same "one global session" model
# as RoomService.get_or_create_waiting_session, just held in memory
# instead of looked up per-request since there's only ever one round.
_current_aviator_round = None


def get_admin_service() -> AdminService:
    global _admin_service
    if _admin_service is None:
        _admin_service = AdminService()
    return _admin_service


def get_link_codes() -> LinkCodeRepository:
    global _link_codes
    if _link_codes is None:
        _link_codes = LinkCodeRepository()
    return _link_codes


_bot_service = None


def get_bot_service() -> BotService:
    global _bot_service
    if _bot_service is None:
        _bot_service = BotService()
    return _bot_service


async def _resolve_telegram_id(
    x_telegram_init_data: str | None,
) -> str | None:
    """Only Telegram's signed, fresh initData may establish an admin identity."""
    if x_telegram_init_data:
        return extract_telegram_id(x_telegram_init_data)
    return None


async def require_admin_dep(request: Request) -> str:
    telegram_id = verify_admin_session(request.cookies.get("admin_session"))
    if not telegram_id or not await get_admin_service().is_admin(telegram_id):
        raise HTTPException(status_code=403, detail="Admin access required")
    return telegram_id


async def require_super_admin_dep(request: Request) -> str:
    telegram_id = verify_admin_session(request.cookies.get("admin_session"))
    if not telegram_id or not await get_admin_service().is_super_admin(telegram_id):
        raise HTTPException(status_code=403, detail="Super admin access required")
    return telegram_id


async def _require_player_identity(
    player_id: str,
    x_telegram_init_data: str | None,
) -> None:
    """Every money or account action needs a verified Telegram identity.

    Anonymous ``web_*`` accounts had no proof-of-possession at all and are
    deliberately disabled during the incident response. Players must open
    the Mini App from Telegram.
    """
    if not player_id.startswith("tg_"):
        raise HTTPException(status_code=403, detail="Open the app from Telegram to verify your identity")
    verified_id = extract_telegram_id(x_telegram_init_data)
    if not verified_id or f"tg_{verified_id}" != player_id:
        raise HTTPException(
            status_code=403,
            detail="Identity verification failed - please reopen the app from Telegram.",
        )


async def _reject_if_banned(player_id: str) -> None:
    """Blocks a banned player from money-moving and game-join actions.
    Set via the admin panel (see /api/admin/users/{id}/ban) - most
    commonly after repeated fake deposit screenshots or claimed amounts
    that don't match what was actually sent."""
    player = await PlayerRepository().get_by_id(player_id)
    if player and player.is_banned:
        raise HTTPException(
            status_code=403,
            detail="Your account has been suspended. Contact support if you believe this is a mistake.",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("MOCK_DB") != "1":
        await init_db()
        try:
            await get_admin_service().ensure_super_admin_bootstrapped()
        except Exception:  # noqa: BLE001
            logger.exception("Startup admin bootstrap failed (database not reachable yet?)")
        try:
            await resume_active_room_if_needed()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to resume the active room after restart")
        # Aviator rounds are short-lived (single-digit seconds) and hold no
        # mid-round state worth resuming after a restart - unlike Bingo's
        # countdown/draw loop above, it's simplest and safest to just start
        # a fresh WAITING round every time the process comes up.
        asyncio.create_task(aviator_round_task())
    logger.info("Safric Bingo API starting up")
    yield
    if os.environ.get("MOCK_DB") != "1":
        await close_db()
    logger.info("Safric Bingo API shutting down")


async def resume_active_room_if_needed():
    """A round's countdown/draw loop lives as an in-process asyncio task,
    tracked only in memory. If the process restarts (a crash, a deploy, or
    the dev auto-reloader) while a round is mid-countdown or mid-draw, that
    task is gone - but the database still says the round is "waiting" or
    "running", so it would otherwise sit there forever with no numbers
    being drawn until the process happens to restart again. This resumes
    it immediately on startup instead - for each of the 3 independent
    lobby tracks, since each can have its own in-flight round."""
    room_service = get_room_service()
    for track in RoomService.TRACKS:
        room = await room_service.rooms.get_latest(track)
        if not room:
            continue

        if room.state == "running":
            logger.info("Resuming auto-draw loop for room %s (%s) after restart", room.id, track)
            if room.id not in _active_draw_loops:
                _active_draw_loops.add(room.id)
                asyncio.create_task(auto_draw_task(room.id))
        elif room.state == "waiting" and room.taken_cartelas and room.countdown_started_at:
            started_at = room.countdown_started_at
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
            remaining = max(room.countdown_seconds - elapsed, 0)
            logger.info(
                "Resuming lobby countdown for room %s (%s, %.0fs remaining) after restart",
                room.id, track, remaining,
            )
            if room.id not in _active_lobby_timers:
                _active_lobby_timers.add(room.id)
                asyncio.create_task(lobby_countdown_task(room.id, initial_wait=remaining))


app = FastAPI(title="Safric Bingo API", version="4.0.0", lifespan=lifespan)

cors_origins = [settings.public_base_url.rstrip("/")] if settings.public_base_url else []
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)

@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Security response headers. Rate limiting is handled at the Azure API
    Management / reverse-proxy layer – the old in-process sliding-window
    limiter was a Supabase-era safety valve that caused 429 errors during
    normal gameplay now that the DB and API are co-located in Azure UAE North."""
    response = await call_next(request)
    response.headers.update({
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https:; connect-src 'self' wss: https:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    })
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Without this, an unhandled error (e.g. a database config problem)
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

# Bump this on ANY frontend change. It is injected into the static asset URLs
# in index.html so clients always fetch fresh CSS/JS after a deploy. Without
# it, Telegram's WebView / CDN aggressively caches /static/* and old bugs
# (broken grid, missing winner screen) appear to "never get fixed".
APP_VERSION = "11"

from fastapi.staticfiles import StaticFiles as _StaticFiles
class CacheStaticFiles(_StaticFiles):
    """Cache fingerprinted application assets, but never payment uploads.

    The deploy workflow rewrites every CSS/JS URL with the commit SHA, so
    these files are safe to cache aggressively.  The previous `no-store`
    policy made every Telegram launch download the same assets again.
    """
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path.startswith("uploads/"):
            resp.headers.update({"Cache-Control": "no-store, must-revalidate"})
        else:
            resp.headers.update({"Cache-Control": "public, max-age=31536000, immutable"})
        return resp

app.mount("/static", CacheStaticFiles(directory="src/static"), name="static")
templates = Jinja2Templates(directory="src/templates")

UPLOADS_DIR = Path("uploads/deposits")
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_SIGNATURES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n", "image/webp": b"RIFF"}


def _decode_image_data_url(data_url: str, *, max_bytes: int, field_name: str) -> tuple[str, bytes, str]:
    """Decode a small, validated JPEG/PNG/WebP data URL without trusting its MIME label."""
    match = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)", data_url or "")
    if not match:
        raise ValueError(f"{field_name} must be a JPEG, PNG, or WebP image")
    mime, encoded = match.groups()
    if len(encoded) > ((max_bytes + 2) // 3) * 4 + 4:
        raise ValueError(f"{field_name} is too large")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError(f"{field_name} contains invalid image data") from exc
    if len(raw) > max_bytes:
        raise ValueError(f"{field_name} is too large")
    if not raw.startswith(IMAGE_SIGNATURES[mime]) or (mime == "image/webp" and raw[8:12] != b"WEBP"):
        raise ValueError(f"{field_name} content does not match its declared type")
    return mime, raw, mime.split("/")[-1].replace("jpeg", "jpg")


def _save_screenshot(data_url: str) -> str:
    """Decodes a data URL (e.g. "data:image/jpeg;base64,...") uploaded from
    the Mini App's deposit form and saves it to long-term storage (Azure Storage
    with local fallback) so admins can view it when reviewing the deposit.
    Returns the served URL."""
    _, raw, ext = _decode_image_data_url(data_url, max_bytes=6_000_000, field_name="Screenshot")
    filename = f"{uuid.uuid4()}.{ext}"
    from src.services.screenshot_storage import save_screenshot
    save_screenshot(filename, raw)
    return f"/api/admin/uploads/{filename}"


@app.get("/")
async def root():
    return {"message": "Safric Bingo API", "version": "4.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/app", response_class=HTMLResponse)
async def mini_app(request: Request):
    """Serve the game-selection screen - the shared entry point for every
    game (Bingo, Fruit Reels, Keno). Each game itself lives at its own
    route (/bingo, /slots, /keno) with its own header; this page is just
    the hub that gets a player to the right one, plus the one place the
    profile/wallet (deposit, withdraw, balance) lives, since that's
    account-level, not specific to any one game."""
    return templates.TemplateResponse("index.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/bingo", response_class=HTMLResponse)
async def bingo_app(request: Request):
    """Serve the Safari Bingo Mini App frontend."""
    return templates.TemplateResponse("bingo.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/slots", response_class=HTMLResponse)
async def fruit_slots_app(request: Request):
    """Serve the Fruit Slots Mini App frontend. The page itself renders
    for anyone - real gating (admin-only while in testing, see
    slots_settings.admin_only_mode) happens server-side on every
    /api/slots/* call, exactly like the rest of this app's security model
    (see _require_player_identity). A logged-out or non-admin visitor
    simply sees a clear "not available yet" state instead of a working
    game, rather than the page failing to load at all."""
    return templates.TemplateResponse("fruitslots.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/admin", response_class=HTMLResponse)
async def admin_app(request: Request):
    """Serve the admin panel (client-side gated by Telegram id check against
    the /api/admin/* endpoints - see AdminService)."""
    return templates.TemplateResponse("admin.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/keno", response_class=HTMLResponse)
async def keno_app(request: Request):
    """Serve the Keno Master Mini App frontend. Same "page always loads,
    gating happens on every /api/keno/* call" model as /slots above (see
    keno_settings.admin_only_mode / KenoService.assert_can_play)."""
    return templates.TemplateResponse("keno.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/aviator", response_class=HTMLResponse)
async def aviator_app(request: Request):
    """Serve the Aviator Mini App frontend. Same "page always loads,
    gating happens on every /api/aviator/* call" model as /slots and
    /keno above (see aviator_settings.admin_only_mode /
    AviatorService.assert_can_play)."""
    return templates.TemplateResponse("aviator.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/api/aviator/state")
async def aviator_state(
    player_id: str | None = None,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Current round's public state plus live multiplier, recent history,
    account balance, my recent bets, top wins, and round bets."""
    svc = get_aviator_service()
    if _current_aviator_round is None:
        raise HTTPException(status_code=503, detail="Aviator is starting up, try again in a moment.")
    
    settings_ = await svc.get_settings()
    allowed, reason = True, None
    banned = False
    user_balance = 0

    player_repo = PlayerRepository()

    if player_id:
        try:
            await _require_player_identity(player_id, x_telegram_init_data)
            telegram_id = player_id.removeprefix("tg_")
            await svc.assert_can_play(telegram_id, settings_)
            player = await player_repo.get_by_id(player_id)
            if player and player.is_banned:
                allowed, banned = False, True
                reason = "Your account has been suspended. Contact support if you believe this is a mistake."
            wallet = await get_wallet_service().get_or_create_wallet(player_id)
            user_balance = wallet.balance
        except AviatorUnavailableError as e:
            allowed, reason = False, str(e)
        except HTTPException as e:
            allowed, reason = False, e.detail
    else:
        if not settings_.enabled:
            allowed, reason = False, "Aviator is temporarily unavailable. Please check back soon."
        elif settings_.admin_only_mode:
            allowed, reason = False, "Aviator is currently in private testing and isn't open to everyone yet."

    data = svc.to_public_dict(_current_aviator_round)
    data["live_multiplier"] = svc.live_multiplier(_current_aviator_round)
    data["elapsed_seconds"] = svc.elapsed_seconds(_current_aviator_round)
    data["history"] = await svc.recent_history(limit=20)
    data["allowed"] = allowed
    data["banned"] = banned
    data["reason"] = reason
    data["enabled"] = settings_.enabled
    data["admin_only_mode"] = settings_.admin_only_mode
    data["min_bet"] = settings_.min_bet
    data["max_bet"] = settings_.max_bet
    data["user_balance"] = user_balance

    # Active bets in current round (for live social feed & client sync)
    round_bets = await svc.bets.list_for_round(_current_aviator_round.id)
    bets_data = []
    for b in round_bets:
        p = await player_repo.get_by_id(b.player_id)
        name = p.display_name if p else (f"Player {b.player_id[-4:]}" if len(b.player_id) >= 4 else "Player")
        bd = b.model_dump(mode="json")
        bd["player_name"] = name
        bets_data.append(bd)
    data["round_bets"] = bets_data

    if player_id:
        data["my_active_bets"] = [b.model_dump(mode="json") for b in round_bets if b.player_id == player_id and b.status == "pending"]
        my_recent = await svc.bets.list_recent_for_player(player_id, limit=30)
        data["my_recent_bets"] = [b.model_dump(mode="json") for b in my_recent]

    top_wins = await svc.bets.list_top_wins(limit=30)
    top_wins_data = []
    for b in top_wins:
        p = await player_repo.get_by_id(b.player_id)
        name = p.display_name if p else (f"Player {b.player_id[-4:]}" if len(b.player_id) >= 4 else "Player")
        bd = b.model_dump(mode="json")
        bd["player_name"] = name
        top_wins_data.append(bd)
    data["top_wins"] = top_wins_data

    return data


@app.get("/api/aviator/my-bets")
async def aviator_my_bets(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    svc = get_aviator_service()
    bets = await svc.bets.list_recent_for_player(player_id, limit=limit)
    return {"bets": [b.model_dump(mode="json") for b in bets]}


@app.get("/api/aviator/top-wins")
async def aviator_top_wins(limit: int = 30):
    svc = get_aviator_service()
    top_wins = await svc.bets.list_top_wins(limit=limit)
    player_repo = PlayerRepository()
    top_wins_data = []
    for b in top_wins:
        p = await player_repo.get_by_id(b.player_id)
        name = p.display_name if p else (f"Player {b.player_id[-4:]}" if len(b.player_id) >= 4 else "Player")
        bd = b.model_dump(mode="json")
        bd["player_name"] = name
        top_wins_data.append(bd)
    return {"top_wins": top_wins_data}


@app.get("/api/aviator/round/{round_id}/verify")
async def aviator_verify_round(round_id: str):
    svc = get_aviator_service()
    round_ = await svc.rounds.get(round_id)
    if not round_:
        raise HTTPException(status_code=404, detail="Round not found")
    if round_.status != "crashed":
        raise HTTPException(status_code=409, detail="This round hasn't finished yet - seed is revealed after it crashes.")
    return {
        "round_id": round_.id,
        "server_seed": round_.server_seed,
        "server_seed_hash": round_.server_seed_hash,
        "house_edge_percent": round_.house_edge_percent,
        "crash_point": round_.crash_point,
    }


@app.get("/api/aviator/history")
async def aviator_history(limit: int = 30):
    svc = get_aviator_service()
    return {"history": await svc.recent_history(limit=limit)}


@app.post("/api/aviator/bet")
async def aviator_place_bet(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    player_id = payload.get("player_id")
    stake = payload.get("stake")
    auto_cashout_at = payload.get("auto_cashout_at")
    bet_slot = int(payload.get("bet_slot", 1))
    if not player_id or stake is None:
        raise HTTPException(status_code=400, detail="player_id and stake are required")
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)

    try:
        stake = int(stake)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="stake must be an integer")

    svc = get_aviator_service()
    if _current_aviator_round is None:
        raise HTTPException(status_code=503, detail="Aviator is starting up, try again in a moment.")

    try:
        bet = await svc.place_bet(player_id, _current_aviator_round, stake, auto_cashout_at=auto_cashout_at, bet_slot=bet_slot)
    except AviatorUnavailableError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except InvalidRoundStateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except AlreadyBetError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InsufficientBalanceError:
        raise HTTPException(status_code=402, detail="Insufficient balance - please deposit to play")

    player = await PlayerRepository().get_by_id(player_id)
    player_name = player.display_name if player else (f"Player {player_id[-4:]}" if len(player_id) >= 4 else "Player")
    wallet = await get_wallet_service().get_or_create_wallet(player_id)

    await manager.broadcast(
        "aviator",
        {
            "type": "bet_placed",
            "bet_id": bet.id,
            "player_id": player_id,
            "player_name": player_name,
            "stake": stake,
            "bet_slot": bet.bet_slot,
            "auto_cashout_at": bet.auto_cashout_at,
        },
    )
    res_data = bet.model_dump(mode="json")
    res_data["user_balance"] = wallet.balance
    return res_data


@app.post("/api/aviator/cashout")
async def aviator_cashout(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    player_id = payload.get("player_id")
    bet_slot = int(payload.get("bet_slot", 1))
    bet_id = payload.get("bet_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")
    await _require_player_identity(player_id, x_telegram_init_data)

    svc = get_aviator_service()
    if _current_aviator_round is None:
        raise HTTPException(status_code=503, detail="Aviator is starting up, try again in a moment.")

    try:
        bet = await svc.cashout(player_id, _current_aviator_round, bet_slot=bet_slot, bet_id=bet_id)
    except InvalidRoundStateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except NoActiveBetError as e:
        raise HTTPException(status_code=404, detail=str(e))

    player = await PlayerRepository().get_by_id(player_id)
    player_name = player.display_name if player else (f"Player {player_id[-4:]}" if len(player_id) >= 4 else "Player")
    wallet = await get_wallet_service().get_or_create_wallet(player_id)

    await manager.broadcast(
        "aviator",
        {
            "type": "cashed_out",
            "bet_id": bet.id,
            "player_id": player_id,
            "player_name": player_name,
            "multiplier": bet.cashed_out_at,
            "payout": bet.payout,
            "bet_slot": bet.bet_slot,
        },
    )
    res_data = bet.model_dump(mode="json")
    res_data["user_balance"] = wallet.balance
    return res_data


def _reshape_winners(winners: list) -> list:
    """Backward-compat only: rooms created before the Supabase migration
    (back when this ran on Firestore, which disallows an array directly
    containing another array) stored the winning card's grid flattened to
    a single 25-entry list. New rows store `grid` as a normal nested 5x5
    array directly - Postgres JSONB has no such restriction. This just
    makes sure any old, already-migrated rows still render correctly."""
    reshaped = []
    for w in winners:
        w = dict(w)
        flat = w.pop("grid_flat", None)
        if flat and "grid" not in w:
            w["grid"] = [flat[i:i + 5] for i in range(0, 25, 5)]
        reshaped.append(w)
    return reshaped


async def _room_summary(room, player_count: int = 0) -> dict:
    # Players should see what a winner actually walks away with, not the
    # raw total stakes collected - the platform keeps a cut, so the
    # in-game "Prize pool" figure is the pool after that deduction.
    payout_ratio = await get_room_service().get_payout_ratio()
    real_prize = round(room.prize_pool * payout_ratio)
    winners = _reshape_winners(room.winners)
    # Results created before winner names began being persisted need the same
    # clear attribution as new rounds. This is one batch lookup and only runs
    # for legacy winner records, not on every active-game refresh.
    missing_name_ids = [w.get("player_id") for w in winners if w.get("player_id") and not w.get("player_name")]
    if missing_name_ids:
        players = await PlayerRepository().list_by_ids(missing_name_ids)
        names = {player.id: player.display_name for player in players}
        for winner in winners:
            if not winner.get("player_name"):
                winner["player_name"] = names.get(winner.get("player_id"), winner.get("player_id", "Player"))
    return {
        "id": room.id,
        "state": room.state,
        "variant": room.variant,
        "pattern": room.pattern.get("id"),
        "called_numbers": room.called_numbers,
        "winners": winners,
        "end_reason": getattr(room, "end_reason", None),
        "advanced": getattr(room, "advanced", False),
        "stake_amount": room.stake_amount,
        "prize_pool": real_prize,
        "taken_cartelas": room.taken_cartelas,
        "min_players_to_start": room.min_players_to_start,
        "countdown_seconds": room.countdown_seconds,
        "lobby_lock_seconds": RoomService.LOBBY_LOCK_SECONDS,
        "countdown_started_at": room.countdown_started_at.isoformat() if getattr(room, "countdown_started_at", None) else None,
        "server_time": datetime.now(timezone.utc).isoformat(),
        "draw_interval": room.draw_interval,
        "cards_per_player": room.cards_per_player,
        "cartela_min": getattr(room, "cartela_min", 1),
        "cartela_max": getattr(room, "cartela_max", 250),
        # Kept as an empty legacy field for old clients.  Returning every
        # player/card on each refresh was the production N+1 query source.
        "players": [],
        "player_count": player_count,
    }


async def _player_count_in_room(room_id: str) -> int:
    """One aggregate query for the hot session route (never card grids/N+1)."""
    return await get_room_service().cards.count_players_by_room(room_id)


# ---------------------------------------------------------------------------
# Global session endpoints
# ---------------------------------------------------------------------------

@app.get("/api/session")
async def get_session(track: str = "real_10"):
    """Always returns *the* current session for one lobby track - waiting,
    running, or an ended round that hasn't been advanced past yet (see
    the /advance endpoint). The mini app polls/loads this per-track to
    decide whether to show the cartela picker, the live game, or the
    results screen for a round that just ended on that track."""
    if track not in RoomService.TRACKS:
        raise HTTPException(status_code=400, detail=f"Unknown track '{track}'")
    room = await get_room_service().get_or_create_waiting_session(track)
    if room.state == "waiting" and room.id not in _active_bot_fills:
        _active_bot_fills.add(room.id)

        async def _run_bot_fill(room_id: str):
            try:
                await get_bot_service().fill_room_with_bots(get_room_service(), room_id)
            finally:
                _active_bot_fills.discard(room_id)

        asyncio.create_task(_run_bot_fill(room.id))
    player_count = await _player_count_in_room(room.id)
    return await _room_summary(room, player_count)


@app.get("/api/lobby")
async def get_lobby():
    """All 3 lobby tracks at once (real_10, real_50, bonus) - powers the
    lobby screen the mini app shows first, where the player picks which
    room to join. Each track's session is independent and concurrently
    live; this just fetches all 3 in parallel."""
    room_service = get_room_service()

    async def _track_summary(track: str):
        room = await room_service.get_or_create_waiting_session(track)
        player_count = await _player_count_in_room(room.id)
        return await _room_summary(room, player_count)

    summaries = await asyncio.gather(*(_track_summary(t) for t in RoomService.TRACKS))
    return {track: summary for track, summary in zip(RoomService.TRACKS, summaries)}


@app.get("/api/session/{room_id}")
async def get_session_by_id(room_id: str):
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    player_count = await _player_count_in_room(room_id)
    return await _room_summary(room, player_count)


@app.get("/api/session/{room_id}/my-card")
async def get_my_card(
    room_id: str,
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    if not cards:
        return {"card": None}
    card = cards[0]
    return {"card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number}}


@app.get("/api/session/{room_id}/my-cards")
async def get_my_cards(
    room_id: str,
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Returns ALL cartelas this player holds in the round (up to
    `cards_per_player`, currently 2) - players may optionally play two
    cartelas at once."""
    await _require_player_identity(player_id, x_telegram_init_data)
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    return {
        "cards": [
            {"id": c.id, "grid": c.grid, "variant": c.variant, "cartela_number": c.cartela_number}
            for c in cards
        ]
    }


@app.get("/api/session/{room_id}/card/{card_id}")
async def get_room_card(room_id: str, card_id: str):
    """Returns the card details for any specific card ID in a given room.
    Used by spectators and other players to display the winner's card grid."""
    card = await get_room_service().cards.get(card_id)
    if not card or card.room_id != room_id:
        raise HTTPException(status_code=404, detail="Card not found")
    return {
        "id": card.id,
        "grid": card.grid,
        "variant": card.variant,
        "cartela_number": card.cartela_number,
    }


@app.get("/api/session/recent")
async def recent_games(limit: int = 10):
    "Return recently finished/current games for the user's history tab."
    rooms = await get_room_service().rooms.list_recent(limit=limit)
    out = []
    for r in rooms:
        out.append({
            "id": r.id,
            "state": r.state,
            "started_at": r.created_at.isoformat() if r.created_at else None,
            "ended_at": r.updated_at.isoformat() if getattr(r, "updated_at", None) else None,
            "winners": _reshape_winners(r.winners or []),
            "prize_pool": r.prize_pool or 0,
            "stake_amount": r.stake_amount or 0,
        })
    return {"games": out}


@app.post("/api/session/{room_id}/select-cartela")
async def select_cartela(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Body: {player_id, cartela_number}. Just reserves the cartela and
    generates the player's card - nothing is charged until the round
    actually starts (see lobby_countdown_task)."""
    player_id = payload.get("player_id")
    cartela_number = payload.get("cartela_number")
    if not player_id or cartela_number is None:
        raise HTTPException(status_code=400, detail="player_id and cartela_number are required")
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)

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
        try:
            failed_room = await get_room_service().get_room(room_id)
            track = failed_room.track
        except RoomNotFoundError:
            track = "real_10"
        if track == "bonus":
            raise HTTPException(
                status_code=402,
                detail="Not enough bonus balance to join. Earn bonus credit through referrals or promotions, then come back.",
            )
        raise HTTPException(status_code=402, detail="Insufficient balance - please deposit to join")

    # Telling every OTHER connected player "someone just took a cartela"
    # is not something the tapping player needs to wait on - do it in the
    # background so their own response (and the UI feedback tied to it)
    # comes back the instant their reservation is actually confirmed.
    asyncio.create_task(_broadcast_cartela_picked(room_id, player_id, cartela_number, room.taken_cartelas))

    # Kick off the lobby countdown the moment the first player joins.
    if room_id not in _active_lobby_timers:
        _active_lobby_timers.add(room_id)
        asyncio.create_task(lobby_countdown_task(room_id))

    return {
        "message": "Cartela reserved",
        "card": {"id": card.id, "grid": card.grid, "variant": card.variant, "cartela_number": card.cartela_number},
        "room": await _room_summary(room),
    }


async def _broadcast_cartela_picked(room_id: str, player_id: str, cartela_number: int, taken_cartelas: list):
    try:
        player = await PlayerRepository().get_by_id(player_id)
        await manager.broadcast(room_id, {
            "type": "player_joined",
            "player": {"id": player_id, "name": player.display_name if player else "Player", "cartela_number": cartela_number},
            "taken_cartelas": taken_cartelas,
        })
    except Exception:
        logger.exception("Failed to broadcast cartela pick for room %s", room_id)


@app.post("/api/session/{room_id}/release-cartela")
async def release_cartela(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Body: {player_id, card_id?}. Lets a player change their mind before
    the round starts - free to do since nothing was charged yet. If
    card_id is omitted, releases every cartela the player holds."""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")
    await _require_player_identity(player_id, x_telegram_init_data)
    try:
        room = await get_room_service().release_cartela(room_id, player_id, card_id=card_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    except InvalidStateError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await manager.broadcast(room_id, {"type": "player_left", "player_id": player_id, "taken_cartelas": room.taken_cartelas})
    return {"room": await _room_summary(room)}


@app.post("/api/session/{room_id}/claim")
async def claim_bingo(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Submit a bingo claim. Body: {player_id, card_id}

    Fully atomic and fully synchronous: by the time this returns
    `valid: true`, the round has already ended, the winner's wallet
    already has the payout, and every field the results screen needs
    (card, pattern, payout, prize pool) is already known and broadcast.
    There is no follow-up step, no background task, and no delay - so
    there's nothing for a poll or a page reload to ever catch mid-way."""
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id or not card_id:
        raise HTTPException(status_code=400, detail="player_id and card_id are required")
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)

    # Store the display name in the immutable winner record. The room
    # summary deliberately omits every player during normal live polling,
    # so the result screen cannot reliably recover it from a players list.
    player = await PlayerRepository().get_by_id(player_id)
    player_name = player.display_name if player else player_id

    try:
        outcome = await get_room_service().claim_win(room_id, player_id, card_id, player_name=player_name)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    if not outcome.is_valid or not outcome.won:
        return {"valid": False, "message": outcome.message, "payout": 0}

    # From this exact point on, the win is ALREADY fully committed by
    # claim_win above - the payout is in the wallet and the round is
    # "ended" in the database. Nothing below this line is allowed to turn
    # a real, already-paid win into an error response: at worst, the
    # live broadcast to OTHER connected players is skipped (they'll still
    # pick up the result on their next poll tick or reload, via the exact
    # same authoritative room data), while the winner still gets told
    # what they've already won.
    pattern_name = outcome.winner.get("pattern", "a winning pattern") if outcome.winner else "a winning pattern"
    try:
        pattern_map = {
            "any_line": "a Line, Diagonal, or 4 Corners",
            "any_line_or_corners": "a Line, Diagonal, or 4 Corners",
            "horizontal_line": "a Horizontal Line",
            "vertical_line": "a Vertical Line",
            "diagonal": "a Diagonal Line",
            "four_corners": "4 Corners",
            "full_house": "a Full House",
        }
        pattern_id = outcome.winner["pattern"]
        pattern_name = pattern_map.get(pattern_id, pattern_id.replace("_", " ").title())

        # Broadcast to EVERY connected client (including the winner) with
        # everything already final - nothing estimated, nothing pending.
        await manager.broadcast(room_id, {
            "type": "winner_announced",
            "player_id": player_id,
            "player_name": player_name,
            "card": {"cartela_number": outcome.card.cartela_number, "grid": outcome.card.grid},
            "pattern_name": pattern_name,
            "payout": outcome.payout,
            "prize_pool": outcome.winner["prize_pool"],
        })
    except Exception:
        logger.exception(
            "Post-win broadcast/formatting failed for room %s (payout already committed, not affected)",
            room_id,
        )

    return {
        "valid": True,
        "message": "Bingo! Valid winning pattern.",
        "status": "accepted",
        "payout": outcome.payout,
        "prize_pool": outcome.winner.get("prize_pool", 0) if outcome.winner else 0,
    }


@app.post("/api/session/{room_id}/advance")
async def advance_round(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Called when a player clicks "Go to Lobby" on the results screen -
    the ONLY way a round that has ended ever gets replaced by a new one.
    There is no timer anywhere in this flow; every player closes their
    own results screen whenever they're ready, and each of those clicks
    calls this endpoint. It's safe to call from multiple players at
    once - the first call creates the next round, everyone else just gets
    handed that same new round."""
    player_id = payload.get("player_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")
    await _require_player_identity(player_id, x_telegram_init_data)
    try:
        await get_room_service().get_room(room_id)  # 404s cleanly if it never existed
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    next_room = await get_room_service().advance_round(room_id)
    return {"room": await _room_summary(next_room)}


# ---------------------------------------------------------------------------
# Wallet: balance, deposits, withdrawals
# ---------------------------------------------------------------------------

@app.get("/api/wallet/{player_id}")
async def get_wallet(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    wallet = await get_wallet_service().get_or_create_wallet(player_id)
    return {
        "player_id": player_id,
        "balance": wallet.balance,
        "bonus_balance": wallet.bonus_balance,
        "won_balance": wallet.won_balance,
        "lifetime_deposited": wallet.lifetime_deposited,
    }


LINK_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I - easy to type/read out loud
LINK_CODE_TTL_MINUTES = 10


@app.post("/api/link/create")
async def create_link_code(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Disabled during the security incident response.
    (Profile -> "Link Telegram Account"). Only makes sense for a
    `web_<uuid>` session that has no Telegram identity yet - a `tg_`
    session is already a verified Telegram account, nothing to link."""
    raise HTTPException(status_code=410, detail="Browser account linking is disabled; open the app from Telegram")
    player_id = payload.get("player_id")
    if not player_id or not player_id.startswith("web_"):
        raise HTTPException(status_code=400, detail="Account linking is only for web sessions")
    await _require_player_identity(player_id, x_telegram_init_data)

    code = "".join(random.choices(LINK_CODE_ALPHABET, k=6))
    record = LinkCode(
        code=code,
        web_player_id=player_id,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=LINK_CODE_TTL_MINUTES),
    )
    await get_link_codes().create(record)

    bot_username = settings.telegram_bot_username.strip()
    deep_link = f"https://t.me/{bot_username}?start=link_{code}" if bot_username else None

    return {
        "code": code,
        "deep_link": deep_link,
        "expires_in_seconds": LINK_CODE_TTL_MINUTES * 60,
    }


@app.get("/api/link/status/{code}")
async def link_status(code: str):
    """Step 2: the web page polls this while the player is over in
    Telegram sending the code to the bot. Once the bot's `/link`
    handling marks the code `linked` (see telegram_bot.py's
    `_complete_account_link`), this hands the web page its new identity
    and a long-lived session token to authenticate with from then on -
    the one time this ever happens outside a real initData check."""
    raise HTTPException(status_code=410, detail="Browser account linking is disabled; open the app from Telegram")
    record = await get_link_codes().get_by_code(code.strip().upper())
    if not record:
        raise HTTPException(status_code=404, detail="Unknown or expired link code")

    expires_at = record.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if record.status == "pending" and expires_at and expires_at < datetime.now(timezone.utc):
        return {"status": "expired"}

    if record.status != "linked":
        return {"status": "pending"}

    return {
        "status": "linked",
        "player_id": record.linked_player_id,
        "session_token": record.session_token,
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
    # No player-specific data returned here (just the current global
    # config), so this one is intentionally left unauthenticated.
    s = await get_admin_service().get_settings()
    return {
        "min_deposit": s.min_deposit,
        "max_deposit": s.max_deposit,
        "min_withdrawal": s.min_withdrawal,
        "max_withdrawal": s.max_withdrawal,
        "stake_amount": s.stake_amount,
        "support_contact": s.support_contact,
    }


@app.post("/api/wallet/{player_id}/deposit")
async def request_deposit(
    player_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Body: {amount, payment_method, sms_text, screenshot_base64}. Player says they
    already sent the money; an admin approves it after checking their own
    account. SMS text and a screenshot are mandatory; a verification URL
    is optional because some payment providers omit it."""
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)
    amount = payload.get("amount")
    payment_method = payload.get("payment_method")
    sms_text = payload.get("sms_text")
    screenshot_base64 = payload.get("screenshot_base64")

    if amount is None or not payment_method:
        raise HTTPException(status_code=400, detail="amount and payment_method are required")
    if not sms_text or not sms_text.strip():
        raise HTTPException(status_code=400, detail="Please paste the full payment SMS message received from your payment app.")
    if not screenshot_base64:
        raise HTTPException(
            status_code=400,
            detail="A transaction screenshot is required to submit a deposit. "
                   "Please attach a screenshot of your payment confirmation.",
        )

    url = extract_verification_url(sms_text)

    try:
        amount = int(amount)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="amount must be a number")

    try:
        screenshot_url = _save_screenshot(screenshot_base64)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        txn = await get_wallet_service().request_deposit(
            player_id, amount, payment_method, screenshot_url=screenshot_url,
            sms_text=sms_text.strip(), payment_verification_url=url
        )
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except DuplicateTransactionError as e:
        raise HTTPException(status_code=409, detail=str(e))

    return {"message": "Deposit request submitted - awaiting admin approval", "transaction_id": txn.id, "amount": amount}


@app.get("/api/wallet/{player_id}/withdrawal-accounts")
async def get_withdrawal_accounts(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    player = await PlayerRepository().get_by_id(player_id)
    return {"accounts": player.withdrawal_accounts if player else {}}


@app.post("/api/wallet/{player_id}/withdrawal-accounts")
async def set_withdrawal_account(
    player_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Body: {method_key, address}. Players must set this once per method
    before they can withdraw through it."""
    await _require_player_identity(player_id, x_telegram_init_data)
    method_key = payload.get("method_key")
    address = payload.get("address")
    if not method_key or not address:
        raise HTTPException(status_code=400, detail="method_key and address are required")
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found - please open the game via Telegram /start first")
    method = await PaymentMethodRepository().get_by_key(method_key)
    if not method or not method.active or not method.supports_withdrawal:
        raise HTTPException(status_code=400, detail="Choose an active withdrawal payment method")
    await player_repo.set_withdrawal_account(player_id, method_key, address)
    return {"message": "Withdrawal address saved"}


@app.post("/api/wallet/{player_id}/withdraw")
async def request_withdrawal(
    player_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Body: {amount, payment_method, legal_name}. Uses the withdrawal
    address already saved for that method."""
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)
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
    method = await PaymentMethodRepository().get_by_key(payment_method)
    if not method or not method.active or not method.supports_withdrawal:
        raise HTTPException(status_code=400, detail="Choose an active withdrawal payment method")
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
async def get_transactions(
    player_id: str,
    limit: int = 20,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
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
async def set_auto_bingo(
    player_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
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
async def get_player_prefs(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    player = await PlayerRepository().get_by_id(player_id)
    if not player:
        return {"auto_bingo_enabled": False, "display_name": None, "registered": False}
    return {
        "auto_bingo_enabled": player.auto_bingo_enabled,
        "display_name": player.display_name,
        "registered": player.is_registered,
    }


@app.get("/api/profile/{player_id}")
async def get_profile(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Everything the profile drawer needs in one call: identity fields
    the backend actually knows (phone, registration status) plus the full
    wallet breakdown (deposited vs. won vs. bonus). Telegram-specific
    fields like username are read client-side from the Mini App's own
    initData instead of round-tripping them here."""
    await _require_player_identity(player_id, x_telegram_init_data)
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
        "referral_count": player.referral_count if player else 0,
        "referred_by": player.referred_by if player else None,
    }


@app.get("/api/referral-link/{player_id}")
async def get_referral_link(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Returns the player's unique referral link and current referral stats."""
    await _require_player_identity(player_id, x_telegram_init_data)
    player = await PlayerRepository().get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    from src.services.notifications import get_bot_username
    from src.services.referral_service import ReferralService

    bot_username = await get_bot_username()
    stats = await ReferralService().get_stats(player, bot_username)
    return stats


# ---------------------------------------------------------------------------
# Admin endpoints - gated by verified Telegram identity (see
# require_admin_dep / require_super_admin_dep above)
# ---------------------------------------------------------------------------

@app.post("/api/admin/login")
async def admin_login(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Login exists only inside Telegram and requires a per-admin TOTP factor."""
    telegram_id = await _resolve_telegram_id(x_telegram_init_data)
    admin_service = get_admin_service()
    if not telegram_id or not await admin_service.is_admin(telegram_id) or not verify_totp(telegram_id, str(payload.get("totp_code", ""))):
        raise HTTPException(status_code=403, detail="Telegram verification and a valid authenticator code are required")
    from fastapi.responses import JSONResponse
    response = JSONResponse({"is_admin": True, "is_super_admin": await admin_service.is_super_admin(telegram_id)})
    response.set_cookie(
        "admin_session", create_admin_session(telegram_id), max_age=ADMIN_SESSION_TTL_SECONDS,
        httponly=True, secure=True, samesite="strict", path="/api/admin",
    )
    return response


@app.post("/api/admin/logout")
async def admin_logout():
    from fastapi.responses import JSONResponse
    response = JSONResponse({"message": "Logged out"})
    response.delete_cookie("admin_session", path="/api/admin")
    return response


@app.get("/api/admin/me")
async def admin_me(admin_id: str = Depends(require_admin_dep)):
    admin_service = get_admin_service()
    return {"is_admin": True, "is_super_admin": await admin_service.is_super_admin(admin_id)}


@app.get("/api/admin/uploads/{filename}")
async def admin_deposit_screenshot(filename: str, admin_id: str = Depends(require_admin_dep)):
    """Payment evidence must never be available from the public static mount."""
    if Path(filename).name != filename or not filename.endswith((".jpg", ".png", ".webp")):
        raise HTTPException(status_code=404, detail="Screenshot not found")
    from src.services.screenshot_storage import get_screenshot
    content, mime = get_screenshot(filename)
    if content is None:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return Response(content=content, media_type=mime)


@app.post("/api/admin/broadcasts")
async def admin_broadcast(background_tasks: BackgroundTasks, payload: dict = Body(...), admin_id: str = Depends(require_admin_dep)):
    """Send an announcement to every Telegram player.

    Supports a text message, an optional locally uploaded image, and up to
    three HTTPS buttons. Delivery is rate-limited and individual chat failures
    never stop the remaining recipients.
    """
    from src.repositories.base import BaseRepository
    row = await BaseRepository()._fetchrow("SELECT status FROM broadcast_progress WHERE id = 'active'")
    if row and row["status"] == "running":
        raise HTTPException(status_code=400, detail="Another broadcast is already in progress.")

    text = payload.get("text", "")
    photo_base64 = payload.get("photo_base64")
    buttons = payload.get("buttons")

    photo = None
    if photo_base64:
        try:
            _, raw, ext = _decode_image_data_url(
                str(photo_base64), max_bytes=5_000_000, field_name="Broadcast image"
            )
            photo = BroadcastPhoto(content=raw, filename=f"broadcast.{ext}")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    try:
        if not text and not photo:
            raise BroadcastValidationError("Write a message or attach an image")
        if len(text) > (1024 if photo else 4096):
            raise BroadcastValidationError("Message is too long for this broadcast format")
        validate_buttons(buttons)
    except BroadcastValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    async def run_broadcast_task():
        try:
            await BroadcastService().send(
                text,
                photo=photo,
                buttons=buttons,
            )
        except Exception:
            logger.exception("Background broadcast failed")
            await BaseRepository()._execute("""
                UPDATE broadcast_progress
                SET status = 'failed', updated_at = now()
                WHERE id = 'active'
            """)

    background_tasks.add_task(run_broadcast_task)
    return {"status": "started", "message": "Broadcast started in background."}


@app.get("/api/admin/broadcasts/status")
async def admin_broadcast_status(admin_id: str = Depends(require_admin_dep)):
    """Retrieve the current background broadcast progress metrics."""
    from src.repositories.base import BaseRepository
    row = await BaseRepository()._fetchrow("SELECT * FROM broadcast_progress WHERE id = 'active'")
    if not row:
        return {"status": "idle", "total_users": 0, "sent_users": 0, "delivered_users": 0, "failed_users": 0}
    return {
        "status": row["status"],
        "total_users": row["total_users"],
        "sent_users": row["sent_users"],
        "delivered_users": row["delivered_users"],
        "failed_users": row["failed_users"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None
    }


@app.get("/api/admin/admins")
async def admin_list_admins(admin_id: str = Depends(require_admin_dep)):
    admins = await get_admin_service().list_admins()
    return {"admins": [{"telegram_id": a.telegram_id, "is_super_admin": a.is_super_admin, "added_by": a.added_by} for a in admins]}


@app.post("/api/admin/admins")
async def admin_add_admin(payload: dict = Body(...), requester: str = Depends(require_super_admin_dep)):
    new_id = payload.get("telegram_id")
    if not new_id:
        raise HTTPException(status_code=400, detail="telegram_id is required")
    try:
        admin = await get_admin_service().add_admin(requester, str(new_id))
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"telegram_id": admin.telegram_id}


@app.delete("/api/admin/admins/{telegram_id}")
async def admin_remove_admin(telegram_id: str, requester: str = Depends(require_super_admin_dep)):
    try:
        await get_admin_service().remove_admin(requester, telegram_id)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"message": "Admin removed"}


@app.post("/api/admin/admins/promote")
async def admin_promote_admin(payload: dict = Body(...), requester: str = Depends(require_super_admin_dep)):
    try:
        admin = await get_admin_service().promote_to_super_admin(requester, payload["telegram_id"])
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"id": admin.id, "telegram_id": admin.telegram_id, "is_super_admin": admin.is_super_admin}


@app.get("/api/admin/payment-methods")
async def admin_list_payment_methods(admin_id: str = Depends(require_admin_dep)):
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
async def admin_upsert_payment_method(payload: dict = Body(...), admin_id: str = Depends(require_admin_dep)):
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
async def admin_delete_payment_method(method_id: str, admin_id: str = Depends(require_admin_dep)):
    await get_admin_service().delete_payment_method(method_id)
    return {"message": "Payment method deleted"}


@app.get("/api/admin/settings")
async def admin_get_settings(admin_id: str = Depends(require_admin_dep)):
    s = await get_admin_service().get_settings()
    return s.model_dump()


@app.put("/api/admin/settings")
async def admin_update_settings(payload: dict = Body(...), requester: str = Depends(require_admin_dep)):
    try:
        s = await get_admin_service().update_settings(requester, payload)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return s.model_dump()


@app.get("/api/admin/bot-system/status")
async def admin_get_bot_status(admin_id: str = Depends(require_admin_dep)):
    s = await get_admin_service().get_settings()
    bots = await get_bot_service().ensure_bots_initialized()
    return {
        "tracks": {
            "real_10": {"enabled": s.bot_enabled_real_10, "max_bots": s.max_bots_real_10, "stake_amount": s.stake_amount_real_10},
            "real_50": {"enabled": s.bot_enabled_real_50, "max_bots": s.max_bots_real_50, "stake_amount": s.stake_amount_real_50},
            "bonus": {"enabled": s.bot_enabled_bonus, "max_bots": s.max_bots_bonus, "stake_amount": s.stake_amount_bonus},
        },
        # Legacy fields kept for any older admin-panel build still reading
        # them - they mirror the real_10 track only.
        "bot_system_enabled": s.bot_enabled_real_10,
        "deposits_enabled": s.deposits_enabled,
        "bot_count": len(bots),
        "bots": [b.model_dump() for b in bots],
    }


@app.post("/api/admin/bot-system/toggle")
async def admin_toggle_bot_system(payload: dict = Body(...), requester: str = Depends(require_admin_dep)):
    enabled = bool(payload.get("enabled", False))
    track = payload.get("track", "real_10")
    if track not in RoomService.TRACKS:
        raise HTTPException(status_code=400, detail=f"Unknown track '{track}'")
    s = await get_admin_service().toggle_bot_system(requester, enabled, track=track)
    if enabled:
        room = await get_room_service().get_or_create_waiting_session(track)
        if room.state == "waiting":
            await get_bot_service().fill_room_with_bots(get_room_service(), room.id)
    return {"track": track, "enabled": enabled}


@app.post("/api/admin/deposits/toggle")
async def admin_toggle_deposits(payload: dict = Body(...), requester: str = Depends(require_admin_dep)):
    enabled = bool(payload.get("enabled", True))
    s = await get_admin_service().toggle_deposits(requester, enabled)
    return {"deposits_enabled": s.deposits_enabled}


@app.get("/api/admin/deposits/pending")
async def admin_pending_deposits(admin_id: str = Depends(require_admin_dep)):
    txns = await get_wallet_service().list_pending_topups()
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": t.amount, "payment_method": t.payment_method, "created_at": t.created_at.isoformat(),
            "screenshot_url": t.screenshot_url, "sms_text": t.sms_text,
            "payment_verification_url": t.payment_verification_url, "status": "pending",
        })
    return {"deposits": out}


@app.get("/api/admin/deposits/history")
async def admin_deposits_history(status: Optional[str] = None, limit: int = 200, admin_id: str = Depends(require_admin_dep)):
    txns = await get_wallet_service().list_deposit_history(limit=limit, status_filter=status)
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        status_label = "approved" if t.type == "top_up_approved" else ("rejected" if t.type == "top_up_rejected" else "pending")
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": t.amount, "payment_method": t.payment_method, "created_at": t.created_at.isoformat(),
            "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None,
            "screenshot_url": t.screenshot_url, "sms_text": t.sms_text,
            "payment_verification_url": t.payment_verification_url, "status": status_label,
            "type": t.type, "reviewed_by": t.admin_id, "note": t.note,
        })
    return {"deposits": out}


@app.post("/api/admin/deposits/{transaction_id}/approve")
async def admin_approve_deposit(transaction_id: str, admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().approve_topup(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.post("/api/admin/deposits/{transaction_id}/reject")
async def admin_reject_deposit(transaction_id: str, payload: dict = Body(default={}), admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().reject_topup(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.get("/api/admin/withdrawals/pending")
async def admin_pending_withdrawals(admin_id: str = Depends(require_admin_dep)):
    txns = await get_wallet_service().list_pending_withdrawals()
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": abs(t.amount), "payment_method": t.payment_method, "legal_name": t.legal_name,
            "withdrawal_address": t.withdrawal_address, "created_at": t.created_at.isoformat(),
            "status": "pending",
        })
    return {"withdrawals": out}


@app.get("/api/admin/withdrawals/history")
async def admin_withdrawals_history(status: Optional[str] = None, limit: int = 200, admin_id: str = Depends(require_admin_dep)):
    txns = await get_wallet_service().list_withdrawal_history(limit=limit, status_filter=status)
    player_repo = PlayerRepository()
    out = []
    for t in txns:
        p = await player_repo.get_by_id(t.player_id)
        status_label = "approved" if t.type == "withdrawal_approved" else ("rejected" if t.type == "withdrawal_rejected" else "pending")
        out.append({
            "id": t.id, "player_id": t.player_id, "player_name": p.display_name if p else t.player_id,
            "amount": abs(t.amount), "payment_method": t.payment_method, "legal_name": t.legal_name,
            "withdrawal_address": t.withdrawal_address, "created_at": t.created_at.isoformat(),
            "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None,
            "status": status_label, "type": t.type, "reviewed_by": t.admin_id, "note": t.note,
        })
    return {"withdrawals": out}


@app.post("/api/admin/withdrawals/{transaction_id}/approve")
async def admin_approve_withdrawal(transaction_id: str, admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().approve_withdrawal(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.post("/api/admin/withdrawals/{transaction_id}/reject")
async def admin_reject_withdrawal(transaction_id: str, payload: dict = Body(default={}), admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().reject_withdrawal(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@app.get("/api/admin/users")
async def admin_list_users(limit: int = 200, search: str = "", admin_id: str = Depends(require_admin_dep)):
    """Registered users with their wallet breakdown - for the admin
    panel's Users tab. Ordered most-recently-registered first.
    When `search` is provided the lookup is done server-side against
    telegram_id, display_name, and player id so ALL users are reachable
    regardless of the default page limit."""
    player_repo = PlayerRepository()
    if search.strip():
        rows = await player_repo.search_with_wallets(search.strip(), limit=100)
    else:
        rows = await player_repo.list_all_with_wallets(limit=limit)
    out = [{
        "id": p["id"], "telegram_id": p["telegram_id"],
        "display_name": p["display_name"], "avatar_url": p["avatar_url"], "phone_number": p["phone_number"],
        "payment_name": p["payment_name"],
        "registration_state": p["registration_state"], "balance": p["balance"],
        "won_balance": p["won_balance"], "bonus_balance": p["bonus_balance"],
        "lifetime_deposited": p["lifetime_deposited"], "is_banned": p["is_banned"],
        "ban_reason": p["ban_reason"], "withdrawal_accounts": p["withdrawal_accounts"],
        "auto_bingo_enabled": p["auto_bingo_enabled"], "referred_by": p["referred_by"],
        "referral_count": p["referral_count"], "created_at": p["created_at"].isoformat(),
        "updated_at": p["updated_at"].isoformat(),
    } for p in rows]
    return {"users": out, "total_shown": len(out)}


@app.post("/api/admin/users/{player_id}/ban")
async def admin_ban_user(
    player_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
    """Super-admin-only: suspend a player's account - the enforcement side
    of the "fake screenshots can get you terminated" warning shown at
    deposit time. Blocks deposits, withdrawals, and joining a game; does
    NOT touch their existing wallet balance."""
    reason = (payload or {}).get("reason") or "Suspended by admin"
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    await player_repo.set_banned(player_id, True, reason)
    logger.warning("Admin %s banned player %s: %s", requester, player_id, reason)
    return {"success": True, "player_id": player_id, "is_banned": True, "ban_reason": reason}


@app.post("/api/admin/users/{player_id}/unban")
async def admin_unban_user(
    player_id: str,
    requester: str = Depends(require_super_admin_dep),
):
    """Super-admin-only: lift a suspension."""
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    await player_repo.set_banned(player_id, False)
    logger.warning("Admin %s unbanned player %s", requester, player_id)
    return {"success": True, "player_id": player_id, "is_banned": False}


@app.post("/api/admin/users/{player_id}/reset-balance")
async def admin_reset_user_balance(
    player_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
    """Super-admin-only: update/reset a player's balances."""
    from src.repositories.wallet_repository import WalletRepository
    from src.repositories.transaction_repository import TransactionRepository
    from src.models.schemas import Transaction

    wallet_repo = WalletRepository()
    wallet = await wallet_repo.get_by_player(player_id)
    if not wallet:
        raise HTTPException(status_code=404, detail="Wallet not found")

    new_balance = int(payload.get("balance", 0))
    new_won = int(payload.get("won_balance", 0))
    new_bonus = int(payload.get("bonus_balance", 0))
    note = payload.get("note") or f"Admin reset balance: Real={new_balance}, Won={new_won}, Bonus={new_bonus}"

    await wallet_repo.update(player_id, {
        "balance": new_balance,
        "won_balance": new_won,
        "bonus_balance": new_bonus,
    })

    await TransactionRepository().create(
        Transaction(
            player_id=player_id,
            type="admin_adjustment",
            amount=new_balance - wallet.balance,
            balance_after=new_balance,
            status="completed",
            admin_id=requester,
            note=note,
        )
    )

    return {
        "success": True,
        "player_id": player_id,
        "balance": new_balance,
        "won_balance": new_won,
        "bonus_balance": new_bonus,
    }


@app.get("/api/admin/referrals")
async def admin_list_referrals(admin_id: str = Depends(require_admin_dep)):
    """Returns the full referral tree: every player who was referred, who
    referred them, and how many users each referrer has brought in."""
    from src.services.referral_service import ReferralService

    return await ReferralService().list_all_for_admin()


@app.get("/api/admin/games")
async def admin_list_games(limit: int = 50, state: Optional[str] = None, admin_id: str = Depends(require_admin_dep)):
    """Recent rounds (finished and in-progress) with full winner detail -
    who won, which cartela, how much - for the admin panel's Games tab."""
    rooms = await get_room_service().rooms.list_recent(limit=limit, state_filter=state)
    winner_ids = [w.get("player_id") for room in rooms for w in room.winners if w.get("player_id")]
    players_by_id = {p.id: p for p in await PlayerRepository().list_by_ids(winner_ids)}
    out = []
    for room in rooms:
        winners_detail = []
        for w in room.winners:
            wp = players_by_id.get(w.get("player_id"))
            winners_detail.append({
                "player_id": w.get("player_id"),
                "player_name": wp.display_name if wp else w.get("player_id"),
                "cartela_number": w.get("cartela_number"),
                "payout": w.get("payout"),
                "timestamp": w.get("timestamp"),
            })
        out.append({
            "id": room.id,
            "host_id": room.host_id,
            "variant": room.variant,
            "state": room.state,
            "stake_amount": room.stake_amount,
            "prize_pool": room.prize_pool,
            "players_count": len(room.taken_cartelas),
            "called_numbers_count": len(room.called_numbers),
            "called_numbers": room.called_numbers,
            "draw_pool_remaining": len(room.draw_pool),
            "pattern": room.pattern,
            "cards_per_player": room.cards_per_player,
            "min_players_to_start": room.min_players_to_start,
            "countdown_seconds": room.countdown_seconds,
            "countdown_started_at": room.countdown_started_at.isoformat() if room.countdown_started_at else None,
            "draw_interval": room.draw_interval,
            "auto_draw": room.auto_draw,
            "cartela_min": room.cartela_min,
            "cartela_max": room.cartela_max,
            "taken_cartelas": room.taken_cartelas,
            "advanced": room.advanced,
            "winners": winners_detail,
            "end_reason": getattr(room, "end_reason", None),
            "terminated": bool(getattr(room, "end_reason", None)) and "admin_terminated" in str(getattr(room, "end_reason", "")),
            "created_at": room.created_at.isoformat(),
            "updated_at": room.updated_at.isoformat(),
        })
    return {"games": out, "total_shown": len(out)}


@app.post("/api/admin/games/{room_id}/terminate")
async def admin_terminate_game(
    room_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
    """Super-admin-only: forcibly end a currently running round.

    This is the transparent alternative to deleting the game room from the
    database - the room row is kept, marked `state="ended"` with an
    `end_reason` documenting who terminated it and why, every charged
    stake is refunded (nobody should ever lose money because an admin had
    to step in), and every connected client is notified immediately over
    the websocket so play visibly stops rather than silently vanishing.
    """
    reason = (payload or {}).get("reason") or "Terminated by admin"
    full_reason = f"admin_terminated: {reason} (by {requester})"

    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Game not found")

    if room.state != "running":
        raise HTTPException(
            status_code=400,
            detail=f"Only a running game can be terminated (current state: {room.state})",
        )

    ended_room = await get_room_service().end_round_without_winner(room_id, full_reason)

    await manager.broadcast(room_id, {
        "type": "round_terminated",
        "message": "This round was terminated by an admin. Stakes have been refunded.",
        "reason": reason,
    })

    logger.warning("Admin %s terminated running game %s: %s", requester, room_id, reason)

    return {
        "success": True,
        "room_id": ended_room.id,
        "state": ended_room.state,
        "end_reason": ended_room.end_reason,
    }


@app.delete("/api/admin/games/{room_id}")
async def admin_delete_game(
    room_id: str,
    requester: str = Depends(require_super_admin_dep),
):
    """Super-admin-only: delete a waiting game room and associated card choices."""
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Game not found")

    if room.state != "waiting":
        raise HTTPException(
            status_code=400,
            detail=f"Only a waiting game room can be deleted (current state: {room.state})",
        )

    # Delete any associated cards and the room itself
    await get_room_service().rooms._execute("DELETE FROM cards WHERE room_id = $1", room_id)
    await get_room_service().rooms._execute("DELETE FROM game_rooms WHERE id = $1", room_id)

    logger.warning("Admin %s deleted waiting room %s", requester, room_id)
    return {"success": True, "message": "Waiting room deleted successfully."}


@app.get("/api/admin/report")
async def admin_report(admin_id: str = Depends(require_admin_dep)):
    room_service = get_room_service()
    tracks = {}
    for t in RoomService.TRACKS:
        r = await room_service.get_or_create_waiting_session(t)
        tracks[t] = {
            "room_id": r.id,
            "room_state": r.state,
            "players_in_round": len(r.taken_cartelas),
            "prize_pool": r.prize_pool,
            "called_numbers": len(r.called_numbers),
        }
    room = await room_service.get_or_create_waiting_session("real_10")  # legacy top-level fields below
    pending_deposits = await get_wallet_service().list_pending_topups()
    pending_withdrawals = await get_wallet_service().list_pending_withdrawals()
    recent_games = await get_room_service().rooms.list_recent(limit=200)
    finished_games = [r for r in recent_games if r.state == "ended"]
    total_paid_out = sum(w.get("payout", 0) for r in finished_games for w in r.winners)
    # Build a mini recent-games list for the dashboard card (last 10 rooms, all states)
    recent_list = []
    for r in recent_games[:10]:
        recent_list.append({
            "id": r.id,
            "track": getattr(r, "track", "real_10"),
            "state": r.state,
            "prize_pool": r.prize_pool or 0,
            "players_count": len(r.taken_cartelas),
            "called_numbers_count": len(r.called_numbers),
            "stake_amount": r.stake_amount or 0,
            "winners_count": len(r.winners),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })
    return {
        "tracks": tracks,
        # Legacy top-level fields (real_10 track only) kept for any older
        # admin-panel build still reading them directly.
        "room_id": room.id,
        "room_state": room.state,
        "players_in_round": len(room.taken_cartelas),
        "prize_pool": room.prize_pool,
        "called_numbers": len(room.called_numbers),
        "pending_deposits": len(pending_deposits),
        "pending_withdrawals": len(pending_withdrawals),
        "registered_users": await PlayerRepository().count(),
        "games_played_recent": len(finished_games),
        "total_paid_out_recent": total_paid_out,
        "recent_games_list": recent_list,
    }


# ---------------------------------------------------------------------------
# Economy endpoints
# ---------------------------------------------------------------------------

@app.get("/api/admin/economy")
async def admin_economy_summary(admin_id: str = Depends(require_admin_dep)):
    """Aggregated economy overview: totals, daily time series, top depositors/winners.
    Powers the admin panel's Economy tab."""
    from src.repositories.transaction_repository import TransactionRepository as TR
    from src.repositories.player_repository import PlayerRepository as PR
    txn_repo = TR()
    pr_repo = PR()
    summary, time_series, top_depositors, top_winners, wallet_totals = await asyncio.gather(
        txn_repo.get_economy_summary(),
        txn_repo.get_economy_time_series(days=30),
        txn_repo.get_top_depositors(limit=10),
        txn_repo.get_top_winners(limit=10),
        pr_repo.get_wallet_totals(),
    )
    # Enrich top depositors/winners with display names
    all_ids = list({r["player_id"] for r in top_depositors + top_winners})
    players_by_id = {p.id: p for p in await PR().list_by_ids(all_ids)} if all_ids else {}
    def _name(player_id):
        p = players_by_id.get(player_id)
        return p.display_name if p else player_id

    depositors_out = [
        {
            "player_id": r["player_id"],
            "display_name": _name(r["player_id"]),
            "telegram_id": players_by_id.get(r["player_id"]).telegram_id if players_by_id.get(r["player_id"]) else r["player_id"],
            "total_deposited": r["total_deposited"],
            "deposit_count": r["deposit_count"],
            "last_deposit_at": r["last_deposit_at"].isoformat() if r.get("last_deposit_at") else None,
        }
        for r in top_depositors
    ]
    winners_out = [
        {
            "player_id": r["player_id"],
            "display_name": _name(r["player_id"]),
            "telegram_id": players_by_id.get(r["player_id"]).telegram_id if players_by_id.get(r["player_id"]) else r["player_id"],
            "total_won": r["total_won"],
            "win_count": r["win_count"],
            "last_win_at": r["last_win_at"].isoformat() if r.get("last_win_at") else None,
        }
        for r in top_winners
    ]
    # Calculate net house margin
    stakes = int(summary.get("total_stakes_collected", 0))
    payouts = int(summary.get("total_payouts", 0))
    refunds = int(summary.get("total_refunds", 0))
    net_margin = stakes - payouts - refunds
    time_series_out = [
        {
            "day": str(r["day"]),
            "deposited": int(r["deposited"]),
            "withdrawn": int(r["withdrawn"]),
            "stakes": int(r["stakes"]),
            "payouts": int(r["payouts"]),
            "refunds": int(r["refunds"]),
            "net": int(r["stakes"]) - int(r["payouts"]) - int(r["refunds"]),
        }
        for r in time_series
    ]
    return {
        "summary": {
            "total_deposited": int(summary.get("total_deposited", 0)),
            "total_withdrawn": int(summary.get("total_withdrawn", 0)),
            "total_stakes_collected": stakes,
            "total_payouts": payouts,
            "total_refunds": refunds,
            "net_house_margin": net_margin,
            "total_free_credit_issued": int(summary.get("total_free_credit_issued", 0)),
            "total_referral_bonuses": int(summary.get("total_referral_bonuses", 0)),
            "total_admin_adjustments": int(summary.get("total_admin_adjustments", 0)),
            "active_wallets": int(summary.get("active_wallets", 0)),
            "deposit_count": int(summary.get("deposit_count", 0)),
            "withdrawal_count": int(summary.get("withdrawal_count", 0)),
            "stake_count": int(summary.get("stake_count", 0)),
            "payout_count": int(summary.get("payout_count", 0)),
            # Live wallet totals across all player accounts
            "total_real_balance": int(wallet_totals.get("total_real_balance", 0)),
            "total_bonus_balance": int(wallet_totals.get("total_bonus_balance", 0)),
            "total_won_balance": int(wallet_totals.get("total_won_balance", 0)),
        },
        "time_series": time_series_out,
        "top_depositors": depositors_out,
        "top_winners": winners_out,
    }


@app.get("/api/admin/economy/user/{player_id}")
async def admin_economy_user(player_id: str, admin_id: str = Depends(require_admin_dep)):
    """Full transaction history for a single player. Powers the per-user
    drilldown in the admin panel Economy tab."""
    from src.repositories.transaction_repository import TransactionRepository as TR
    txn_repo = TR()
    player = await PlayerRepository().get_by_id(player_id)
    if not player:
        # Try lookup by telegram_id prefix
        player = await PlayerRepository().get_by_telegram_id(player_id.removeprefix("tg_"))
    transactions = await txn_repo.list_by_player_full(player.id if player else player_id)
    return {
        "player_id": player.id if player else player_id,
        "display_name": player.display_name if player else player_id,
        "telegram_id": player.telegram_id if player else None,
        "transactions": [
            {
                "id": str(t["id"]),
                "type": t["type"],
                "amount": t["amount"],
                "balance_after": t.get("balance_after"),
                "status": t.get("status"),
                "payment_method": t.get("payment_method"),
                "room_id": t.get("room_id"),
                "note": t.get("note"),
                "created_at": t["created_at"].isoformat() if t.get("created_at") else None,
                "resolved_at": t["resolved_at"].isoformat() if t.get("resolved_at") else None,
            }
            for t in transactions
        ],
    }


# ---------------------------------------------------------------------------
# Fruit Slots - a second game. Real balance is shared with Bingo (same
# wallets table); the bonus balance below is Fruit-Slots-only (slots_wallets)
# and never touches Bingo's wallets.bonus_balance. See SlotsService for the
# game/economy logic and supabase/migrations/20260725_add_fruit_slots.sql
# for the schema rationale.
# ---------------------------------------------------------------------------

@app.get("/api/slots/state")
async def slots_state(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Everything the Fruit Slots screen needs on load/poll: whether this
    account is allowed to play right now, the bet limits and paytable,
    and both balances (shared real balance + this game's own bonus
    balance). Always returns 200 even when play isn't allowed - the page
    itself is a legitimate "not available yet" screen, not an error."""
    await _require_player_identity(player_id, x_telegram_init_data)
    telegram_id = player_id.removeprefix("tg_")
    service = get_slots_service()
    settings_ = await service.get_settings()
    allowed, reason = True, None
    try:
        await service.assert_can_play(telegram_id, settings_)
    except SlotsUnavailableError as e:
        allowed, reason = False, str(e)
    banned = False
    player = await PlayerRepository().get_by_id(player_id)
    if player and player.is_banned:
        allowed, banned = False, True
        reason = "Your account has been suspended. Contact support if you believe this is a mistake."
    wallet, slots_wallet = await service.get_balances(player_id)
    return {
        "allowed": allowed,
        "banned": banned,
        "reason": reason,
        "enabled": settings_.enabled,
        "admin_only_mode": settings_.admin_only_mode,
        "coin_bet_options": settings_.coin_bet_options,
        "default_coin_bet": settings_.default_coin_bet,
        "default_active_lines": settings_.default_active_lines,
        "max_active_lines": MAX_ACTIVE_LINES,
        "symbols": SLOT_SYMBOLS,
        "wild_symbol": WILD_SYMBOL,
        "partial_match_symbols": PARTIAL_MATCH_SYMBOLS,
        "payouts": settings_.payouts,
        "real_balance": wallet.balance,
        "won_balance": wallet.won_balance,
        "bonus_balance": slots_wallet.bonus_balance,
    }


@app.post("/api/slots/spin")
async def slots_spin(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Resolve one spin, fully atomically: by the time this returns, the
    stake is already debited, any payout is already credited, and the
    spin is already written to slot_spins - there is nothing left for a
    client-side retry or reload to catch mid-way, mirroring how /claim
    works for Bingo. Betting is coin_bet x active_lines (1..5 lines),
    matching the reference game: each WINNING line pays multiplier x
    coin_bet, not the total stake."""
    player_id = payload.get("player_id")
    coin_bet = payload.get("coin_bet")
    active_lines = payload.get("active_lines")
    if not player_id or not isinstance(coin_bet, int) or not isinstance(active_lines, int):
        raise HTTPException(
            status_code=400, detail="player_id, an integer coin_bet, and an integer active_lines are required"
        )
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)
    telegram_id = player_id.removeprefix("tg_")

    service = get_slots_service()
    try:
        spin = await service.spin(player_id, telegram_id, coin_bet, active_lines)
    except SlotsUnavailableError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InsufficientBalanceError:
        raise HTTPException(status_code=400, detail="Not enough balance for that bet.")

    wallet, slots_wallet = await service.get_balances(player_id)
    return {
        "grid": spin.grid,
        "win_lines": spin.win_lines,
        "coin_bet": spin.coin_bet,
        "active_lines": spin.active_lines,
        "bet_amount": spin.bet_amount,
        "payout_amount": spin.payout_amount,
        "is_win": spin.is_win,
        "funded_by": spin.funded_by,
        "real_balance": wallet.balance,
        "won_balance": wallet.won_balance,
        "bonus_balance": slots_wallet.bonus_balance,
    }


@app.get("/api/slots/history")
async def slots_history(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """A player's own recent spins - shown in the Fruit Slots "My Spins" panel."""
    await _require_player_identity(player_id, x_telegram_init_data)
    spins = await get_slots_service().list_player_history(player_id, limit=min(limit, 100))
    return {
        "spins": [
            {
                "id": s.id,
                "coin_bet": s.coin_bet,
                "active_lines": s.active_lines,
                "bet_amount": s.bet_amount,
                "grid": s.grid,
                "win_lines": s.win_lines,
                "payout_amount": s.payout_amount,
                "is_win": s.is_win,
                "funded_by": s.funded_by,
                "created_at": s.created_at.isoformat(),
            }
            for s in spins
        ]
    }


_SLOTS_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "coin_bet_options", "default_coin_bet", "default_active_lines",
    "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent", "symbol_weights", "payouts",
}


@app.get("/api/admin/slots/settings")
async def admin_get_slots_settings(admin_id: str = Depends(require_admin_dep)):
    """Fruit Slots' own settings - deliberately a separate response/form
    from /api/admin/settings (Bingo's) so the two games are configured
    independently in the admin panel."""
    service = get_slots_service()
    s = await service.get_settings()
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp(s.symbol_weights, s.payouts)
    data["max_active_lines"] = MAX_ACTIVE_LINES
    data["wild_symbol"] = WILD_SYMBOL
    data["partial_match_symbols"] = PARTIAL_MATCH_SYMBOLS
    return data


@app.post("/api/admin/slots/preset")
async def admin_apply_slots_preset(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    preset = payload.get("preset")
    if not preset:
        raise HTTPException(status_code=400, detail="Missing preset name in request body")
    service = get_slots_service()
    try:
        s = await service.apply_preset(preset)
        data = s.model_dump()
        data["updated_at"] = s.updated_at.isoformat()
        data["estimated_rtp"] = service.estimate_rtp(s.symbol_weights, s.payouts)
        return data
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/slots/settings")
async def admin_update_slots_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    """Partial update - only send the fields you're changing. Validates
    the bet options and the paytable/weights before saving, since a
    malformed payout table would break every subsequent spin, not just be
    cosmetically wrong."""
    fields = {k: v for k, v in payload.items() if k in _SLOTS_SETTINGS_FIELDS}
    if not fields:
        raise HTTPException(status_code=400, detail="No recognized settings fields in request body")

    if "daily_loss_limit" in fields and (not isinstance(fields["daily_loss_limit"], int) or fields["daily_loss_limit"] < 0):
        raise HTTPException(status_code=400, detail="daily_loss_limit must be an integer >= 0")

    if "deposit_bonus_percent" in fields:
        pct = fields["deposit_bonus_percent"]
        if not isinstance(pct, int) or not (0 <= pct <= 100):
            raise HTTPException(status_code=400, detail="deposit_bonus_percent must be an integer between 0 and 100")
    if "coin_bet_options" in fields:
        options = fields["coin_bet_options"]
        if not isinstance(options, list) or not options or any(
            (not isinstance(v, int)) or v <= 0 for v in options
        ):
            raise HTTPException(status_code=400, detail="coin_bet_options must be a non-empty list of positive integers")
    if "default_coin_bet" in fields and (not isinstance(fields["default_coin_bet"], int) or fields["default_coin_bet"] <= 0):
        raise HTTPException(status_code=400, detail="default_coin_bet must be a positive integer")
    if "default_active_lines" in fields:
        lines = fields["default_active_lines"]
        if not isinstance(lines, int) or not (1 <= lines <= MAX_ACTIVE_LINES):
            raise HTTPException(status_code=400, detail=f"default_active_lines must be between 1 and {MAX_ACTIVE_LINES}")
    if "symbol_weights" in fields:
        value = fields["symbol_weights"]
        if not isinstance(value, dict) or set(value.keys()) != set(SLOT_SYMBOLS):
            raise HTTPException(
                status_code=400,
                detail=f"symbol_weights must include exactly these symbols: {', '.join(SLOT_SYMBOLS)}",
            )
        if any((not isinstance(v, int)) or v < 0 for v in value.values()):
            raise HTTPException(status_code=400, detail="symbol_weights values must be non-negative integers")
        if sum(max(v, 0) for v in value.values()) <= 0:
            raise HTTPException(status_code=400, detail="At least one symbol must have a positive weight")
    if "payouts" in fields:
        value = fields["payouts"]
        if not isinstance(value, dict) or set(value.keys()) != set(SLOT_SYMBOLS):
            raise HTTPException(
                status_code=400,
                detail=f"payouts must include exactly these symbols: {', '.join(SLOT_SYMBOLS)}",
            )
        for symbol, counts in value.items():
            if not isinstance(counts, dict) or "3" not in counts:
                raise HTTPException(status_code=400, detail=f"payouts.{symbol} must include a \"3\" multiplier")
            allowed_keys = {"1", "2", "3"} if symbol in PARTIAL_MATCH_SYMBOLS else {"3"}
            if not set(counts.keys()) <= allowed_keys:
                raise HTTPException(
                    status_code=400,
                    detail=f"payouts.{symbol} may only use keys {sorted(allowed_keys)}",
                )
            if any((not isinstance(v, int)) or v < 0 for v in counts.values()):
                raise HTTPException(status_code=400, detail=f"payouts.{symbol} values must be non-negative integers")

    service = get_slots_service()
    s = await service.update_settings(fields)
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp(s.symbol_weights, s.payouts)
    return data


@app.get("/api/admin/slots/spins")
async def admin_list_slot_spins(limit: int = 50, wins_only: bool = False, admin_id: str = Depends(require_admin_dep)):
    """Recent spins across all players - the Fruit Slots equivalent of
    /api/admin/games, shown as its own filterable list in the admin
    panel's Games History tab."""
    spins = await get_slots_service().spins.list_recent(limit=min(limit, 200), wins_only=wins_only)
    player_ids = list({s.player_id for s in spins})
    players_by_id = {p.id: p for p in await PlayerRepository().list_by_ids(player_ids)} if player_ids else {}
    return {
        "spins": [
            {
                "id": s.id,
                "player_id": s.player_id,
                "player_name": players_by_id.get(s.player_id).display_name if players_by_id.get(s.player_id) else s.player_id,
                "bet_amount": s.bet_amount,
                "funded_by": s.funded_by,
                "grid": s.grid,
                "win_lines": s.win_lines,
                "payout_amount": s.payout_amount,
                "is_win": s.is_win,
                "real_balance_after": s.real_balance_after,
                "bonus_balance_after": s.bonus_balance_after,
                "created_at": s.created_at.isoformat(),
            }
            for s in spins
        ],
        "total_shown": len(spins),
    }


@app.get("/api/admin/slots/stats")
async def admin_slots_stats(admin_id: str = Depends(require_admin_dep)):
    """Fruit Slots' own dashboard/economy numbers - kept as a distinct
    response from /api/admin/economy so the two games' figures are never
    silently blended together in the UI."""
    service = get_slots_service()
    stats = await service.admin_stats()
    stats["total_bonus_liability"] = await service.slots_wallets.total_bonus_balance()
    return stats


# ---------------------------------------------------------------------------
# Keno Master - a third game. Real balance is shared with Bingo and Fruit
# Slots (same wallets table); the bonus balance below is Keno-only
# (keno_wallets) and never touches wallets.bonus_balance or
# slots_wallets.bonus_balance. See KenoService for the game/economy logic
# and supabase/migrations/20260727_add_keno.sql for the schema rationale,
# in particular why the draw is generated server-side rather than with
# the client-reproducible formula the reference demo used.
# ---------------------------------------------------------------------------

@app.get("/api/keno/state")
async def keno_state(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Polled by the client roughly once a second. Returns which phase
    the current shared round is in (betting / drawing / result), the
    numbers drawn so far for that round (only ever populated once
    betting has actually closed - see KenoService.get_or_advance_round),
    this player's own ticket(s) for the round, and both balances. Always
    200 even when play isn't allowed, same convention as /api/slots/state."""
    await _require_player_identity(player_id, x_telegram_init_data)
    telegram_id = player_id.removeprefix("tg_")
    service = get_keno_service()
    settings_ = await service.get_settings()

    allowed, reason = True, None
    try:
        await service.assert_can_play(telegram_id, settings_)
    except KenoUnavailableError as e:
        allowed, reason = False, str(e)
    banned = False
    player = await PlayerRepository().get_by_id(player_id)
    if player and player.is_banned:
        allowed, banned = False, True
        reason = "Your account has been suspended. Contact support if you believe this is a mistake."

    info = service.round_info(settings_)
    round_ = await service.get_or_advance_round(info["round_id"], info["phase"])
    my_tickets = await service.tickets.list_for_round_and_player(info["round_id"], player_id)
    all_round_tickets = await service.tickets.list_for_round(info["round_id"])
    wallet, keno_wallet = await service.get_balances(player_id)
    recent_rounds = await service.rounds.list_recent(limit=10)

    return {
        "allowed": allowed,
        "banned": banned,
        "reason": reason,
        "enabled": settings_.enabled,
        "admin_only_mode": settings_.admin_only_mode,
        "bet_options": settings_.bet_options,
        "default_bet": settings_.default_bet,
        "max_picks": KENO_MAX_PICKS,
        "min_picks": KENO_MIN_PICKS,
        "total_numbers": KENO_TOTAL_NUMBERS,
        "payouts": settings_.payouts,
        "round_id": info["round_id"],
        "phase": info["phase"],
        "remaining_ms": info["remaining_ms"],
        "bet_window_seconds": info["bet_window_seconds"],
        "draw_interval_seconds": info["draw_interval_seconds"],
        "result_pause_seconds": settings_.result_pause_seconds,
        "draw_count": KENO_DRAW_COUNT,
        "balls_revealed": info["balls_revealed"] if round_.drawn_numbers else 0,
        "drawn_numbers": round_.drawn_numbers or [],
        "my_tickets": [
            {
                "id": t.id,
                "picks": t.picks,
                "bet_amount": t.bet_amount,
                "hits": t.hits,
                "payout_amount": t.payout_amount,
                "is_win": t.is_win,
                "settled": t.settled,
            }
            for t in my_tickets
        ],
        "recent_rounds": [
            {"round_id": r.id, "drawn_numbers": r.drawn_numbers}
            for r in recent_rounds
            if r.id != info["round_id"]
        ][:5],
        "real_balance": wallet.balance,
        "won_balance": wallet.won_balance,
        "bonus_balance": keno_wallet.bonus_balance,
        # Aggregate other players' picks so the betting screen can show
        # a live "who else is playing" panel. We group by player and emit
        # only picks (no amounts, no PII beyond a short opaque token).
        "other_players_picks": [
            {
                "pid": t.player_id[-6:],  # last-6 chars of player_id, opaque
                "picks": t.picks,
            }
            for t in all_round_tickets
            if t.player_id != player_id
        ],
    }


@app.post("/api/keno/ticket")
async def keno_place_ticket(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """Reserve one ticket for the round that's currently accepting bets.
    Debits the stake immediately (real balance first, then this game's
    own bonus balance); the ticket then sits unsettled until its round's
    betting window closes and the server-generated draw resolves it -
    see KenoService._settle_round."""
    player_id = payload.get("player_id")
    picks = payload.get("picks")
    bet_amount = payload.get("bet_amount")
    if not player_id or not isinstance(picks, list) or not isinstance(bet_amount, int):
        raise HTTPException(status_code=400, detail="player_id, a list of picks, and an integer bet_amount are required")
    if not all(isinstance(n, int) for n in picks):
        raise HTTPException(status_code=400, detail="picks must be a list of integers")
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)
    telegram_id = player_id.removeprefix("tg_")

    service = get_keno_service()
    try:
        ticket = await service.place_ticket(player_id, telegram_id, picks, bet_amount)
    except KenoUnavailableError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except InvalidAmountError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InsufficientBalanceError:
        raise HTTPException(status_code=400, detail="Not enough balance for that bet.")

    wallet, keno_wallet = await service.get_balances(player_id)
    return {
        "id": ticket.id,
        "round_id": ticket.round_id,
        "picks": ticket.picks,
        "bet_amount": ticket.bet_amount,
        "funded_by": ticket.funded_by,
        "real_balance": wallet.balance,
        "won_balance": wallet.won_balance,
        "bonus_balance": keno_wallet.bonus_balance,
    }


@app.get("/api/keno/history")
async def keno_history(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    """A player's own recent tickets - shown in the Keno Master "My Tickets" panel."""
    await _require_player_identity(player_id, x_telegram_init_data)
    tickets = await get_keno_service().list_player_history(player_id, limit=min(limit, 100))
    return {
        "tickets": [
            {
                "id": t.id,
                "round_id": t.round_id,
                "picks": t.picks,
                "bet_amount": t.bet_amount,
                "hits": t.hits,
                "payout_amount": t.payout_amount,
                "is_win": t.is_win,
                "funded_by": t.funded_by,
                "settled": t.settled,
                "created_at": t.created_at.isoformat(),
            }
            for t in tickets
        ]
    }


_KENO_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "bet_options", "default_bet",
    "bet_window_seconds", "draw_interval_seconds", "result_pause_seconds",
    "max_payout_per_ticket", "max_tickets_per_player",
    "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent", "payouts",
}


@app.get("/api/admin/keno/settings")
async def admin_get_keno_settings(admin_id: str = Depends(require_admin_dep)):
    """Keno Master's own settings - deliberately a separate response/form
    from both /api/admin/settings (Bingo) and /api/admin/slots/settings
    (Fruit Slots) so all three games are configured independently."""
    service = get_keno_service()
    s = await service.get_settings()
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp_table(s.payouts)
    data["max_picks"] = KENO_MAX_PICKS
    data["min_picks"] = KENO_MIN_PICKS
    data["total_numbers"] = KENO_TOTAL_NUMBERS
    return data


@app.post("/api/admin/keno/preset")
async def admin_apply_keno_preset(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    preset = payload.get("preset")
    if not preset:
        raise HTTPException(status_code=400, detail="Missing preset name in request body")
    service = get_keno_service()
    try:
        s = await service.apply_preset(preset)
        data = s.model_dump()
        data["updated_at"] = s.updated_at.isoformat()
        data["estimated_rtp"] = service.estimate_rtp_table(s.payouts)
        return data
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/keno/settings")
async def admin_update_keno_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    """Partial update - only send the fields you're changing. Validates
    timing and the paytable before saving, since a malformed payout table
    or a zero-length draw window would break every subsequent round, not
    just be cosmetically wrong."""
    fields = {k: v for k, v in payload.items() if k in _KENO_SETTINGS_FIELDS}
    if not fields:
        raise HTTPException(status_code=400, detail="No recognized settings fields in request body")

    if "daily_loss_limit" in fields and (not isinstance(fields["daily_loss_limit"], int) or fields["daily_loss_limit"] < 0):
        raise HTTPException(status_code=400, detail="daily_loss_limit must be an integer >= 0")

    if "max_payout_per_ticket" in fields and (not isinstance(fields["max_payout_per_ticket"], int) or fields["max_payout_per_ticket"] < 0):
        raise HTTPException(status_code=400, detail="max_payout_per_ticket must be an integer >= 0")
    if "max_tickets_per_player" in fields and (not isinstance(fields["max_tickets_per_player"], int) or fields["max_tickets_per_player"] < 1):
        raise HTTPException(status_code=400, detail="max_tickets_per_player must be an integer >= 1")
    if "deposit_bonus_percent" in fields:
        pct = fields["deposit_bonus_percent"]
        if not isinstance(pct, int) or not (0 <= pct <= 100):
            raise HTTPException(status_code=400, detail="deposit_bonus_percent must be an integer between 0 and 100")
    if "bet_options" in fields:
        options = fields["bet_options"]
        if not isinstance(options, list) or not options or any(
            (not isinstance(v, int)) or v <= 0 for v in options
        ):
            raise HTTPException(status_code=400, detail="bet_options must be a non-empty list of positive integers")
    if "default_bet" in fields and (not isinstance(fields["default_bet"], int) or fields["default_bet"] <= 0):
        raise HTTPException(status_code=400, detail="default_bet must be a positive integer")
    if "bet_window_seconds" in fields and (not isinstance(fields["bet_window_seconds"], int) or fields["bet_window_seconds"] < 10):
        raise HTTPException(status_code=400, detail="bet_window_seconds must be an integer >= 10")
    if "draw_interval_seconds" in fields and (not isinstance(fields["draw_interval_seconds"], int) or fields["draw_interval_seconds"] < 1):
        raise HTTPException(status_code=400, detail="draw_interval_seconds must be an integer >= 1")
    if "result_pause_seconds" in fields and (not isinstance(fields["result_pause_seconds"], int) or fields["result_pause_seconds"] < 2):
        raise HTTPException(status_code=400, detail="result_pause_seconds must be an integer >= 2")
    if "payouts" in fields:
        value = fields["payouts"]
        if not isinstance(value, dict) or set(value.keys()) != {str(n) for n in range(KENO_MIN_PICKS, KENO_MAX_PICKS + 1)}:
            raise HTTPException(
                status_code=400,
                detail=f"payouts must include exactly picks-counts 1 through {KENO_MAX_PICKS} as string keys",
            )
        for picks_key, counts in value.items():
            picks_n = int(picks_key)
            if not isinstance(counts, dict) or not counts:
                raise HTTPException(status_code=400, detail=f"payouts.{picks_key} must be a non-empty object")
            for hits_key, multiplier in counts.items():
                if not hits_key.isdigit() or not (0 <= int(hits_key) <= picks_n):
                    raise HTTPException(status_code=400, detail=f"payouts.{picks_key} keys must be hit-counts between 0 and {picks_n}")
                if not isinstance(multiplier, int) or multiplier < 0:
                    raise HTTPException(status_code=400, detail=f"payouts.{picks_key}.{hits_key} must be a non-negative integer")

    service = get_keno_service()
    s = await service.update_settings(fields)
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp_table(s.payouts)
    return data


@app.get("/api/admin/keno/tickets")
async def admin_list_keno_tickets(limit: int = 50, wins_only: bool = False, admin_id: str = Depends(require_admin_dep)):
    """Recent tickets across all players - the Keno Master equivalent of
    /api/admin/games and /api/admin/slots/spins, shown as its own
    filterable list in the admin panel's Games History tab."""
    tickets = await get_keno_service().list_recent_tickets(limit=min(limit, 200), wins_only=wins_only)
    player_ids = list({t.player_id for t in tickets})
    players_by_id = {p.id: p for p in await PlayerRepository().list_by_ids(player_ids)} if player_ids else {}
    return {
        "tickets": [
            {
                "id": t.id,
                "round_id": t.round_id,
                "player_id": t.player_id,
                "player_name": players_by_id.get(t.player_id).display_name if players_by_id.get(t.player_id) else t.player_id,
                "picks": t.picks,
                "bet_amount": t.bet_amount,
                "funded_by": t.funded_by,
                "hits": t.hits,
                "payout_amount": t.payout_amount,
                "is_win": t.is_win,
                "settled": t.settled,
                "real_balance_after": t.real_balance_after,
                "bonus_balance_after": t.bonus_balance_after,
                "created_at": t.created_at.isoformat(),
            }
            for t in tickets
        ],
        "total_shown": len(tickets),
    }


@app.get("/api/admin/keno/stats")
async def admin_keno_stats(admin_id: str = Depends(require_admin_dep)):
    """Keno Master's own dashboard/economy numbers - kept as a distinct
    response from /api/admin/economy and /api/admin/slots/stats so all
    three games' figures are never silently blended together in the UI."""
    service = get_keno_service()
    stats = await service.admin_stats()
    stats["total_bonus_liability"] = await service.keno_wallets.total_bonus_balance()
    return stats


_AVIATOR_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "min_bet", "max_bet",
    "house_edge_percent", "betting_window_seconds", "growth_rate",
    "max_multiplier_cap", "crashed_pause_seconds",
}


@app.get("/api/admin/aviator/bets")
async def admin_list_aviator_bets(
    limit: int = 50,
    wins_only: bool = False,
    admin_id: str = Depends(require_admin_dep),
):
    """Recent Aviator bets for the admin Game History tab."""
    service = get_aviator_service()
    bets = await service.list_recent_bets(limit=limit, wins_only=wins_only)
    return {
        "bets": [
            {
                "id": b.id,
                "round_id": b.round_id,
                "player_id": b.player_id,
                "stake": b.stake,
                "funded_by": b.funded_by,
                "auto_cashout_at": float(b.auto_cashout_at) if b.auto_cashout_at else None,
                "cashed_out_at": float(b.cashed_out_at) if b.cashed_out_at else None,
                "payout": b.payout,
                "status": b.status,
                "created_at": b.created_at.isoformat() if hasattr(b.created_at, "isoformat") else str(b.created_at),
            }
            for b in bets
        ],
        "total_shown": len(bets),
    }


@app.get("/api/admin/aviator/stats")
async def admin_aviator_stats(admin_id: str = Depends(require_admin_dep)):
    """Aviator's own dashboard/economy numbers."""
    service = get_aviator_service()
    return await service.admin_stats()


@app.get("/api/admin/aviator/settings")
async def admin_get_aviator_settings(admin_id: str = Depends(require_admin_dep)):
    """Aviator's settings for the admin Configuration tab."""
    service = get_aviator_service()
    s = await service.get_settings()
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat() if hasattr(s.updated_at, "isoformat") else str(s.updated_at)
    data["house_edge_percent"] = float(s.house_edge_percent)
    data["betting_window_seconds"] = float(s.betting_window_seconds)
    data["growth_rate"] = float(s.growth_rate)
    data["max_multiplier_cap"] = float(s.max_multiplier_cap)
    data["crashed_pause_seconds"] = float(s.crashed_pause_seconds)
    return data


@app.post("/api/admin/aviator/preset")
async def admin_apply_aviator_preset(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    preset = payload.get("preset")
    if not preset:
        raise HTTPException(status_code=400, detail="Missing preset name in request body")
    service = get_aviator_service()
    try:
        s = await service.apply_preset(preset)
        data = s.model_dump()
        data["updated_at"] = s.updated_at.isoformat() if hasattr(s.updated_at, "isoformat") else str(s.updated_at)
        return data
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/aviator/settings")
async def admin_update_aviator_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    """Update Aviator settings (including admin_only_mode and enabled toggles)."""
    fields = {k: v for k, v in payload.items() if k in _AVIATOR_SETTINGS_FIELDS}
    if not fields:
        raise HTTPException(status_code=400, detail="No recognized settings fields in request body")
    
    if "daily_loss_limit" in fields and (not isinstance(fields["daily_loss_limit"], int) or fields["daily_loss_limit"] < 0):
        raise HTTPException(status_code=400, detail="daily_loss_limit must be an integer >= 0")
    
    if "min_bet" in fields and (not isinstance(fields["min_bet"], int) or fields["min_bet"] <= 0):
        raise HTTPException(status_code=400, detail="min_bet must be a positive integer")
    if "max_bet" in fields and (not isinstance(fields["max_bet"], int) or fields["max_bet"] <= 0):
        raise HTTPException(status_code=400, detail="max_bet must be a positive integer")
    if "house_edge_percent" in fields and not (0 <= float(fields["house_edge_percent"]) <= 50):
        raise HTTPException(status_code=400, detail="house_edge_percent must be between 0 and 50")
    if "growth_rate" in fields and float(fields["growth_rate"]) <= 0:
        raise HTTPException(status_code=400, detail="growth_rate must be positive")

    service = get_aviator_service()
    s = await service.update_settings(fields)
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat() if hasattr(s.updated_at, "isoformat") else str(s.updated_at)
    data["house_edge_percent"] = float(s.house_edge_percent)
    data["betting_window_seconds"] = float(s.betting_window_seconds)
    data["growth_rate"] = float(s.growth_rate)
    data["max_multiplier_cap"] = float(s.max_multiplier_cap)
    data["crashed_pause_seconds"] = float(s.crashed_pause_seconds)
    return data



# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws/aviator")
async def aviator_websocket(websocket: WebSocket):
    """Live channel for Aviator multiplier ticks and phase changes.
    Allows connection for live multiplier ticks broadcasting.

    IMPORTANT: this route must stay registered BEFORE
    `/ws/{room_id}` - Starlette matches routes in registration order."""
    await manager.connect(websocket, "aviator")
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, "aviator")


@app.websocket("/ws/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
    """Real-time channel for session events (number drawn, claims, players joining)."""
    # A room stream reveals player activity and game state. Require a real,
    # fresh Telegram identity and reject arbitrary room IDs before accepting.
    protocol = websocket.headers.get("sec-websocket-protocol", "")
    encoded_init_data = next((item.strip()[3:] for item in protocol.split(",") if item.strip().startswith("tg.")), "")
    try:
        init_data = base64.urlsafe_b64decode(encoded_init_data + "=" * (-len(encoded_init_data) % 4)).decode()
    except (UnicodeDecodeError, ValueError):
        init_data = ""
    if not extract_telegram_id(init_data):
        await websocket.close(code=4003)
        return
    try:
        await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        await websocket.close(code=4004)
        return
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
    starts the round once the configured minimum of at least two players is met.

    `initial_wait` overrides the full countdown - used when resuming a
    countdown that was already partway through before a server restart."""
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

    # The countdown clock starts when the first reservation is persisted, not
    # when this background task happens to get CPU time. Using the persisted
    # deadline keeps the server and every reconnecting client in sync.
    if initial_wait is None and room.countdown_started_at:
        started_at = room.countdown_started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - started_at).total_seconds()
        wait_seconds = max(room.countdown_seconds - elapsed, 0)
    else:
        wait_seconds = max(initial_wait or 0, 0)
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
    """Background task that draws numbers on a timer until either someone
    wins or the room stops running (e.g. an admin cancels it).

    Base rule, no exceptions: a round only ever ends because a player won
    it - never on a timer, never because the pool ran out. If every
    number gets called with nobody having claimed yet, every single cell
    on every card has necessarily been called too (75-ball bingo draws
    from the same 1-75 range every card is built from), so any card is
    already a guaranteed full-house winner - the round simply keeps
    waiting, with nothing left to draw, for a claim to actually be made
    (manually or via auto-bingo).

    Server-side auto-claim: if a player has auto_bingo_enabled=True, the
    server evaluates their winning pattern immediately after each draw and
    claims on their behalf in the same server-side pass.  This removes the
    entire client round-trip (broadcast → client receives → client POSTs
    back → server verifies) and makes auto-bingo wins instantaneous.
    """
    from src.repositories.player_repository import PlayerRepository as _PR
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
                # Pool exhausted - nothing left to draw, but the round
                # stays "running" and open to claims (see docstring). Stop
                # this loop; there's simply nothing more for it to do.
                break

            # Broadcast the drawn number to all connected clients.
            await manager.broadcast(room_id, {"type": "number_drawn", "number": number, "sequence": sequence})

            # ── Server-side auto-claim ────────────────────────────────────
            # Immediately after drawing, check if any player with auto_bingo
            # enabled now has a complete winning pattern.  This happens before
            # the draw-interval sleep so there is zero extra delay.
            try:
                room_after = await get_room_service().get_room(room_id)
                if room_after.state == "running":
                    cards = await get_room_service().cards.list_by_room(room_id)
                    if cards:
                        owner_ids = list({c.owner_id for c in cards})
                        players = await _PR().list_by_ids(owner_ids)
                        # Real players with auto_bingo enabled, plus bot-owned
                        # cards (bots always auto-claim), get checked equally -
                        # no account type is singled out or excluded here.
                        auto_players = {p.id for p in players if p.auto_bingo_enabled} | {
                            c.owner_id for c in cards if c.owner_id.startswith("bot_player_")
                        }
                        if auto_players:
                            pattern_name = room_after.pattern.get("id", "any_line")
                            from src.services.game_service import PatternVerifier

                            # Collect every auto-eligible card that has ALREADY
                            # completed the pattern on this draw. 75-ball bingo
                            # regularly produces more than one simultaneous
                            # completion (especially with a room full of bots),
                            # and `cards` above comes back in whatever order
                            # the DB happens to return rows in - NOT a random
                            # order. Deciding the winner by "first in that
                            # list" would silently and permanently favor
                            # whoever's card row sorts first (e.g. whoever
                            # joined earliest), every single round, in every
                            # room. That is the actual cause of a single
                            # account appearing to "always win" - not the
                            # draw itself, which is genuinely random.
                            completed = [
                                card for card in cards
                                if card.owner_id in auto_players
                                and PatternVerifier.verify_pattern(
                                    PatternVerifier.compute_effective_grid(card.grid, room_after.called_numbers),
                                    pattern_name, room_after.variant,
                                )
                            ]

                            if completed:
                                # Tie-break fairness: among everyone who
                                # completed on this exact draw, prefer anyone
                                # who HASN'T won very recently over someone
                                # who just won. This never blocks a genuine
                                # win - if the only person who completed the
                                # pattern is a recent winner, they still win -
                                # it only reorders who gets tried first when
                                # there's a real tie to break.
                                recent_winner_ids = await get_room_service().claims.list_recent_winner_ids(
                                    within_seconds=RECENT_WINNER_DEPRIORITIZE_SECONDS
                                )
                                not_recent = [c for c in completed if c.owner_id not in recent_winner_ids]
                                recent = [c for c in completed if c.owner_id in recent_winner_ids]
                                # Use the same cryptographically secure RNG as
                                # the ball draw itself (secrets.SystemRandom),
                                # not the Mersenne-Twister-backed `random`
                                # module, so the tie-break shares the same
                                # randomness guarantees as the rest of the game.
                                _tie_rng = secrets.SystemRandom()
                                _tie_rng.shuffle(not_recent)
                                _tie_rng.shuffle(recent)
                                if len(completed) > 1:
                                    logger.info(
                                        "Auto-claim tie in room %s on draw %s: %d cards completed "
                                        "simultaneously (%d recent-winner deprioritized); "
                                        "resolved order: %s",
                                        room_id, room_after.called_numbers[-1] if room_after.called_numbers else None,
                                        len(completed), len(recent),
                                        [c.owner_id for c in (not_recent + recent)],
                                    )
                                completed = not_recent + recent

                            for card in completed:
                                # This player has bingo — claim the win server-side now.
                                owner = next((p for p in players if p.id == card.owner_id), None)
                                player_name = owner.display_name if owner else card.owner_id
                                outcome = await get_room_service().claim_win(
                                    room_id, card.owner_id, card.id, player_name=player_name
                                )
                                if outcome.won:
                                    # Broadcast the win and stop the draw loop.
                                    pattern_map = {
                                        "any_line": "a Line, Diagonal, or 4 Corners",
                                        "any_line_or_corners": "a Line, Diagonal, or 4 Corners",
                                        "horizontal_line": "a Horizontal Line",
                                        "vertical_line": "a Vertical Line",
                                        "diagonal": "a Diagonal Line",
                                        "four_corners": "4 Corners",
                                        "full_house": "a Full House",
                                    }
                                    nice_pattern = pattern_map.get(pattern_name, pattern_name.replace("_", " ").title())
                                    await manager.broadcast(room_id, {
                                        "type": "winner_announced",
                                        "player_id": card.owner_id,
                                        "player_name": player_name,
                                        "card": {"cartela_number": card.cartela_number, "grid": outcome.card.grid if outcome.card else card.grid},
                                        "pattern_name": nice_pattern,
                                        "payout": outcome.payout,
                                        "prize_pool": outcome.winner.get("prize_pool", 0) if outcome.winner else 0,
                                        "auto_claimed": True,
                                    })
                                    logger.info(
                                        "Auto-claim: server claimed win for player %s on card %s in room %s",
                                        card.owner_id, card.id, room_id
                                    )
                                    break  # first winner ends the round — stop checking cards
                                elif outcome.is_valid and not outcome.won:
                                    # Another claim beat us to it — round is over.
                                    break
            except Exception:
                # Auto-claim errors must never crash the draw loop.
                # The round continues; the player can still claim manually.
                logger.exception("Server-side auto-claim check failed for room %s", room_id)

            # Re-read the room state in case a win was just committed.
            try:
                post_room = await get_room_service().get_room(room_id)
            except RoomNotFoundError:
                break
            if post_room.state != "running":
                break

            await asyncio.sleep(room.draw_interval)
    finally:
        _active_draw_loops.discard(room_id)


# How often the round loop ticks while RUNNING - each tick broadcasts the
# live multiplier and checks for auto-cashouts / the crash condition.
# 100ms gives a visually smooth curve without hammering the DB (each
# tick does at most one settle-write per auto-cashout that actually
# fires, not one per tick).
_AVIATOR_TICK_SECONDS = 0.1


async def aviator_round_task():
    """Drives the single shared Aviator round loop forever:
    WAITING -> RUNNING -> CRASHED -> WAITING -> ...

    Mirrors auto_draw_task's shape above - fetch current state, act,
    broadcast, sleep, repeat - just for a game with a continuous
    multiplier instead of discrete number draws. Unlike Bingo's draw
    loop, this one is intentionally never resumed from a saved mid-round
    state after a restart (see the lifespan startup comment): a round
    lasts a few seconds, so simply starting fresh is both simpler and
    safer than trying to resume a provably-fair commitment across a
    process restart.
    """
    global _current_aviator_round
    svc = get_aviator_service()

    while True:
        try:
            settings_ = await svc.get_settings()
            if not settings_.enabled:
                await asyncio.sleep(5)
                continue

            # ---- WAITING: open betting, count down, then launch ----
            round_ = await svc.start_round(settings_)
            _current_aviator_round = round_
            await manager.broadcast(
                "aviator",
                {
                    "type": "round_waiting",
                    **svc.to_public_dict(round_),
                    "betting_window_seconds": settings_.betting_window_seconds,
                },
            )
            await asyncio.sleep(settings_.betting_window_seconds)

            # ---- RUNNING: climb until the pre-committed crash point ----
            round_ = await svc.begin_running(round_.id)
            _current_aviator_round = round_
            await manager.broadcast("aviator", {"type": "round_started"})

            while not svc.has_crashed(round_):
                await svc.process_auto_cashouts(round_)
                live = svc.live_multiplier(round_)
                await manager.broadcast(
                    "aviator",
                    {"type": "tick", "multiplier": live, "elapsed_seconds": svc.elapsed_seconds(round_)},
                )
                await asyncio.sleep(_AVIATOR_TICK_SECONDS)

            # ---- CRASHED: settle everyone left, reveal the seed, pause ----
            round_ = await svc.crash_round(round_.id)
            _current_aviator_round = round_
            await manager.broadcast("aviator", {"type": "crashed", **svc.to_public_dict(round_)})
            await asyncio.sleep(settings_.crashed_pause_seconds)

        except Exception:  # noqa: BLE001 - a bad tick must never kill the loop for everyone
            logger.exception("Aviator round loop error - recovering")
            await asyncio.sleep(2)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)
