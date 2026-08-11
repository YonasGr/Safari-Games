"""
Fruit Slots player game endpoints.
"""
from fastapi import APIRouter, Body, Header, HTTPException

from src.models.schemas import (
    MAX_ACTIVE_LINES,
    PARTIAL_MATCH_SYMBOLS,
    SLOT_SYMBOLS,
    WILD_SYMBOL,
)
from src.repositories import PlayerRepository
from src.services import InsufficientBalanceError, SlotsUnavailableError
from src.services.wallet_service import InvalidAmountError
from src.api.dependencies import (
    _reject_if_banned,
    _require_player_identity,
    get_slots_service,
)

router = APIRouter(prefix="/api/slots", tags=["slots"])


@router.get("/state")
async def slots_state(
    player_id: str,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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


@router.post("/spin")
async def slots_spin(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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


@router.get("/history")
async def slots_history(
    player_id: str,
    limit: int = 30,
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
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
