"""
Aviator player game endpoints and WebSocket.
"""
from fastapi import APIRouter, Body, Header, HTTPException, WebSocket, WebSocketDisconnect

from src.repositories import PlayerRepository
from src.services import InsufficientBalanceError
from src.services.aviator_service import (
    AlreadyBetError,
    AviatorUnavailableError,
    InvalidRoundStateError,
    NoActiveBetError,
)
from src.services.wallet_service import InvalidAmountError
from src.api.dependencies import (
    _reject_if_banned,
    _require_player_identity,
    get_aviator_service,
    get_current_aviator_round,
    get_wallet_service,
    manager,
)

router = APIRouter(tags=["aviator"])


@router.get("/api/aviator/state")
async def aviator_state(
    player_id: str | None = None,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    svc = get_aviator_service()
    current_round = get_current_aviator_round()
    if current_round is None:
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

    data = svc.to_public_dict(current_round)
    data["live_multiplier"] = svc.live_multiplier(current_round)
    data["elapsed_seconds"] = svc.elapsed_seconds(current_round)
    data["history"] = await svc.recent_history(limit=20)
    data["allowed"] = allowed
    data["banned"] = banned
    data["reason"] = reason
    data["enabled"] = settings_.enabled
    data["admin_only_mode"] = settings_.admin_only_mode
    data["min_bet"] = settings_.min_bet
    data["max_bet"] = settings_.max_bet
    data["user_balance"] = user_balance

    round_bets = await svc.bets.list_for_round(current_round.id)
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


@router.get("/api/aviator/my-bets")
async def aviator_my_bets(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    await _require_player_identity(player_id, x_telegram_init_data)
    svc = get_aviator_service()
    bets = await svc.bets.list_recent_for_player(player_id, limit=limit)
    return {"bets": [b.model_dump(mode="json") for b in bets]}


@router.get("/api/aviator/top-wins")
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


@router.get("/api/aviator/round/{round_id}/verify")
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


@router.get("/api/aviator/history")
async def aviator_history(limit: int = 30):
    svc = get_aviator_service()
    return {"history": await svc.recent_history(limit=limit)}


@router.post("/api/aviator/bet")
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
    current_round = get_current_aviator_round()
    if current_round is None:
        raise HTTPException(status_code=503, detail="Aviator is starting up, try again in a moment.")

    try:
        bet = await svc.place_bet(player_id, current_round, stake, auto_cashout_at=auto_cashout_at, bet_slot=bet_slot)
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


@router.post("/api/aviator/cashout")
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
    current_round = get_current_aviator_round()
    if current_round is None:
        raise HTTPException(status_code=503, detail="Aviator is starting up, try again in a moment.")

    try:
        bet = await svc.cashout(player_id, current_round, bet_slot=bet_slot, bet_id=bet_id)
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


@router.websocket("/ws/aviator")
async def aviator_websocket(websocket: WebSocket):
    await manager.connect(websocket, "aviator")
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, "aviator")
