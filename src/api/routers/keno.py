"""
Keno player game endpoints.
"""
from fastapi import APIRouter, Body, Header, HTTPException

from src.models.schemas import (
    KENO_DRAW_COUNT,
    KENO_MAX_PICKS,
    KENO_MIN_PICKS,
    KENO_TOTAL_NUMBERS,
)
from src.repositories import PlayerRepository
from src.services import InsufficientBalanceError, KenoUnavailableError
from src.services.wallet_service import InvalidAmountError
from src.api.dependencies import (
    _reject_if_banned,
    _require_player_identity,
    get_keno_service,
)

router = APIRouter(prefix="/api/keno", tags=["keno"])


@router.get("/state")
async def keno_state(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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
        "other_players_picks": [
            {
                "pid": t.player_id[-6:],
                "picks": t.picks,
            }
            for t in all_round_tickets
            if t.player_id != player_id
        ],
    }


@router.post("/ticket")
async def keno_place_ticket(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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


@router.get("/history")
async def keno_history(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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
