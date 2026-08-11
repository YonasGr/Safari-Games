"""
Bingo session API endpoints and WebSocket connection.
"""
import asyncio
import base64
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Header, HTTPException, WebSocket, WebSocketDisconnect

from src.core.telegram_auth import extract_telegram_id
from src.repositories import PlayerRepository
from src.services import (
    CartelaTakenError,
    InsufficientBalanceError,
    InvalidStateError,
    RoomNotFoundError,
    RoomService,
    TooManyCartelasError,
)
from src.api.dependencies import (
    _active_bot_fills,
    _active_lobby_timers,
    _reject_if_banned,
    _require_player_identity,
    _reshape_winners,
    get_bot_service,
    get_room_service,
    manager,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["bingo"])


async def _room_summary(room, player_count: int = 0) -> dict:
    payout_ratio = await get_room_service().get_payout_ratio()
    real_prize = round(room.prize_pool * payout_ratio)
    winners = _reshape_winners(room.winners)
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
        "players": [],
        "player_count": player_count,
    }


async def _player_count_in_room(room_id: str) -> int:
    return await get_room_service().cards.count_players_by_room(room_id)


@router.get("/api/session")
async def get_session(track: str = "real_10"):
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


@router.get("/api/lobby")
async def get_lobby():
    room_service = get_room_service()

    async def _track_summary(track: str):
        room = await room_service.get_or_create_waiting_session(track)
        player_count = await _player_count_in_room(room.id)
        return await _room_summary(room, player_count)

    summaries = await asyncio.gather(*(_track_summary(t) for t in RoomService.TRACKS))
    return {track: summary for track, summary in zip(RoomService.TRACKS, summaries)}


@router.get("/api/session/{room_id}")
async def get_session_by_id(room_id: str):
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Session not found")
    player_count = await _player_count_in_room(room_id)
    return await _room_summary(room, player_count)


@router.get("/api/session/{room_id}/my-card")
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


@router.get("/api/session/{room_id}/my-cards")
async def get_my_cards(
    room_id: str,
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    cards = await get_room_service().cards.list_by_room_and_owner(room_id, player_id)
    return {
        "cards": [
            {"id": c.id, "grid": c.grid, "variant": c.variant, "cartela_number": c.cartela_number}
            for c in cards
        ]
    }


@router.get("/api/session/{room_id}/card/{card_id}")
async def get_room_card(room_id: str, card_id: str):
    card = await get_room_service().cards.get(card_id)
    if not card or card.room_id != room_id:
        raise HTTPException(status_code=404, detail="Card not found")
    return {
        "id": card.id,
        "grid": card.grid,
        "variant": card.variant,
        "cartela_number": card.cartela_number,
    }


@router.get("/api/session/recent")
async def recent_games(limit: int = 10):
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


@router.post("/api/session/{room_id}/select-cartela")
async def select_cartela(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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

    asyncio.create_task(_broadcast_cartela_picked(room_id, player_id, cartela_number, room.taken_cartelas))

    if room_id not in _active_lobby_timers:
        _active_lobby_timers.add(room_id)
        from src.api.main import lobby_countdown_task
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


@router.post("/api/session/{room_id}/release-cartela")
async def release_cartela(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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


@router.post("/api/session/{room_id}/claim")
async def claim_bingo(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    player_id = payload.get("player_id")
    card_id = payload.get("card_id")
    if not player_id or not card_id:
        raise HTTPException(status_code=400, detail="player_id and card_id are required")
    await _require_player_identity(player_id, x_telegram_init_data)
    await _reject_if_banned(player_id)

    player = await PlayerRepository().get_by_id(player_id)
    player_name = player.display_name if player else player_id

    try:
        outcome = await get_room_service().claim_win(room_id, player_id, card_id, player_name=player_name)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    if not outcome.is_valid or not outcome.won:
        return {"valid": False, "message": outcome.message, "payout": 0}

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


@router.post("/api/session/{room_id}/advance")
async def advance_round(
    room_id: str,
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    player_id = payload.get("player_id")
    if not player_id:
        raise HTTPException(status_code=400, detail="player_id is required")
    await _require_player_identity(player_id, x_telegram_init_data)
    try:
        await get_room_service().get_room(room_id)
    except RoomNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    next_room = await get_room_service().advance_round(room_id)
    return {"room": await _room_summary(next_room)}


@router.websocket("/ws/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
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
