"""
FastAPI application for Safric Bingo.

Serves the REST API, WebSocket real-time updates, and the Telegram Mini
App frontend. Routes are modularized under `src/api/routers/`.
"""
import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.core.config import settings
from src.core.db import advisory_task_lock, close_db, init_db
from src.services import InvalidStateError, RoomNotFoundError, RoomService
from src.api.dependencies import (
    RECENT_WINNER_DEPRIORITIZE_SECONDS,
    _active_draw_loops,
    _active_lobby_timers,
    _require_player_identity,
    _reshape_winners,
    _resolve_telegram_id,
    get_admin_service,
    get_aviator_service,
    get_room_service,
    manager,
    set_current_aviator_round,
)
from src.api.routers import admin, auth, aviator, bingo, keno, promotions, slots, wallet
from src.repositories.promo_repository import PromoRepository
from src.services.promo_service import winner_posting_task

logger = logging.getLogger(__name__)

_BACKGROUND_TASKS: set[asyncio.Task] = set()


def track_background_task(coro):
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


# Re-exports for test backward-compatibility
__all__ = [
    "_require_player_identity",
    "_resolve_telegram_id",
    "_reshape_winners",
    "app",
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("MOCK_DB") != "1":
        await init_db()
        await PromoRepository().ensure_schema()
        await manager.start()
        try:
            await get_admin_service().ensure_super_admin_bootstrapped()
        except Exception:  # noqa: BLE001
            logger.exception("Startup admin bootstrap failed (database not reachable yet?)")
        try:
            await resume_active_room_if_needed()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to resume the active room after restart")
        track_background_task(aviator_round_task())
        track_background_task(winner_posting_task())
    logger.info("Safric Bingo API starting up")
    yield
    for task in list(_BACKGROUND_TASKS):
        task.cancel()
    if _BACKGROUND_TASKS:
        await asyncio.gather(*_BACKGROUND_TASKS, return_exceptions=True)
    if os.environ.get("MOCK_DB") != "1":
        await manager.stop()
        await close_db()
    logger.info("Safric Bingo API shutting down")


async def resume_active_room_if_needed():
    room_service = get_room_service()
    for track in RoomService.TRACKS:
        room = await room_service.rooms.get_latest(track)
        if not room:
            continue

        if room.state == "running":
            logger.info("Resuming auto-draw loop for room %s (%s) after restart", room.id, track)
            if room.id not in _active_draw_loops:
                _active_draw_loops.add(room.id)
                track_background_task(auto_draw_task(room.id))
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
                track_background_task(lobby_countdown_task(room.id, initial_wait=remaining))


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
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    from fastapi.responses import JSONResponse

    detail = str(exc) if settings.debug else "Internal server error - please try again."
    return JSONResponse(status_code=500, content={"detail": detail})


APP_VERSION = "15"


class CacheStaticFiles(StaticFiles):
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


# ---------------------------------------------------------------------------
# HTML Frontend Routes
# ---------------------------------------------------------------------------

@app.get("/")
async def root():
    return {"message": "Safric Bingo API", "version": "4.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/app", response_class=HTMLResponse)
async def mini_app(request: Request):
    return templates.TemplateResponse("index.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/bingo", response_class=HTMLResponse)
async def bingo_app(request: Request):
    return templates.TemplateResponse("bingo.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/slots", response_class=HTMLResponse)
async def fruit_slots_app(request: Request):
    return templates.TemplateResponse("fruitslots.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/admin", response_class=HTMLResponse)
async def admin_app(request: Request):
    return templates.TemplateResponse("admin.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/keno", response_class=HTMLResponse)
async def keno_app(request: Request):
    return templates.TemplateResponse("keno.html", {"request": request, "APP_VERSION": APP_VERSION})


@app.get("/aviator", response_class=HTMLResponse)
async def aviator_app(request: Request):
    return templates.TemplateResponse("aviator.html", {"request": request, "APP_VERSION": APP_VERSION})


# ---------------------------------------------------------------------------
# Include Modular APIRouters
# Note: aviator router includes /ws/aviator, which MUST be registered before
# bingo router's /ws/{room_id} parameter route.
# ---------------------------------------------------------------------------

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(promotions.router)
app.include_router(wallet.router)
app.include_router(aviator.router)
app.include_router(bingo.router)
app.include_router(keno.router)
app.include_router(slots.router)


# ---------------------------------------------------------------------------
# Background tasks
# ---------------------------------------------------------------------------

async def lobby_countdown_task(room_id: str, initial_wait: float | None = None):
    async with advisory_task_lock(f"bingo:lobby:{room_id}") as owns_task:
        if not owns_task:
            _active_lobby_timers.discard(room_id)
            return
        await _run_lobby_countdown_task(room_id, initial_wait)


async def _run_lobby_countdown_task(room_id: str, initial_wait: float | None = None):
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        _active_lobby_timers.discard(room_id)
        return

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
        return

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
        track_background_task(auto_draw_task(room_id))


async def auto_draw_task(room_id: str):
    async with advisory_task_lock(f"bingo:draw:{room_id}") as owns_task:
        if not owns_task:
            _active_draw_loops.discard(room_id)
            return
        await _run_auto_draw_task(room_id)


async def _run_auto_draw_task(room_id: str):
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
                break

            await manager.broadcast(room_id, {"type": "number_drawn", "number": number, "sequence": sequence})

            try:
                room_after = await get_room_service().get_room(room_id)
                if room_after.state == "running":
                    cards = await get_room_service().cards.list_by_room(room_id)
                    if cards:
                        owner_ids = list({c.owner_id for c in cards})
                        players = await _PR().list_by_ids(owner_ids)
                        auto_players = {p.id for p in players if p.auto_bingo_enabled} | {
                            c.owner_id for c in cards if c.owner_id.startswith("bot_player_")
                        }
                        if auto_players:
                            pattern_name = room_after.pattern.get("id", "any_line")
                            from src.services.game_service import PatternVerifier

                            completed = [
                                card for card in cards
                                if card.owner_id in auto_players
                                and PatternVerifier.verify_pattern(
                                    PatternVerifier.compute_effective_grid(card.grid, room_after.called_numbers),
                                    pattern_name, room_after.variant,
                                )
                            ]

                            if completed:
                                recent_winner_ids = await get_room_service().claims.list_recent_winner_ids(
                                    within_seconds=RECENT_WINNER_DEPRIORITIZE_SECONDS
                                )
                                not_recent = [c for c in completed if c.owner_id not in recent_winner_ids]
                                recent = [c for c in completed if c.owner_id in recent_winner_ids]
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
                                owner = next((p for p in players if p.id == card.owner_id), None)
                                player_name = owner.display_name if owner else card.owner_id
                                outcome = await get_room_service().claim_win(
                                    room_id, card.owner_id, card.id, player_name=player_name
                                )
                                if outcome.won:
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
                                    break
                                elif outcome.is_valid and not outcome.won:
                                    break
            except Exception:
                logger.exception("Server-side auto-claim check failed for room %s", room_id)

            try:
                post_room = await get_room_service().get_room(room_id)
            except RoomNotFoundError:
                break
            if post_room.state != "running":
                break

            await asyncio.sleep(room.draw_interval)
    finally:
        _active_draw_loops.discard(room_id)


_AVIATOR_TICK_SECONDS = 0.1


async def aviator_round_task():
    async with advisory_task_lock("aviator:round-loop") as owns_task:
        if not owns_task:
            logger.info("Aviator round loop is owned by another API worker")
            return
        await _run_aviator_round_task()


async def _run_aviator_round_task():
    svc = get_aviator_service()

    while True:
        try:
            settings_ = await svc.get_settings()
            if not settings_.enabled:
                await asyncio.sleep(5)
                continue

            round_ = await svc.start_round(settings_)
            set_current_aviator_round(round_)
            await manager.broadcast(
                "aviator",
                {
                    "type": "round_waiting",
                    **svc.to_public_dict(round_),
                    "betting_window_seconds": settings_.betting_window_seconds,
                },
            )
            await asyncio.sleep(settings_.betting_window_seconds)

            round_ = await svc.begin_running(round_.id)
            set_current_aviator_round(round_)
            await manager.broadcast("aviator", {"type": "round_started"})

            while not svc.has_crashed(round_):
                await svc.process_auto_cashouts(round_)
                live = svc.live_multiplier(round_)
                await manager.broadcast(
                    "aviator",
                    {"type": "tick", "multiplier": live, "elapsed_seconds": svc.elapsed_seconds(round_)},
                )
                await asyncio.sleep(_AVIATOR_TICK_SECONDS)

            round_ = await svc.crash_round(round_.id)
            set_current_aviator_round(round_)
            await manager.broadcast("aviator", {"type": "crashed", **svc.to_public_dict(round_)})
            await asyncio.sleep(settings_.crashed_pause_seconds)

        except Exception:  # noqa: BLE001
            logger.exception("Aviator round loop error - recovering")
            await asyncio.sleep(2)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port)
