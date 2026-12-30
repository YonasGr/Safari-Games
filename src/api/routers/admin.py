"""
Admin Panel endpoints (Auth, Broadcasts, Settings, User & Game management, Economy, and Game Admin controls).
"""
import asyncio
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Response
from fastapi.responses import JSONResponse

from src.core.admin_auth import ADMIN_SESSION_TTL_SECONDS, create_admin_session, verify_totp
from src.models.schemas import (
    KENO_MAX_PICKS,
    KENO_MIN_PICKS,
    KENO_TOTAL_NUMBERS,
    MAX_ACTIVE_LINES,
    PARTIAL_MATCH_SYMBOLS,
    SLOT_SYMBOLS,
    WILD_SYMBOL,
)
from src.repositories import PlayerRepository
from src.services import RoomService
from src.services.admin_service import NotSuperAdminError
from src.services.wallet_service import TransactionNotFoundError
from src.services.broadcast_service import BroadcastPhoto, BroadcastService, BroadcastValidationError, validate_buttons
from src.api.dependencies import (
    _decode_image_data_url,
    _resolve_telegram_id,
    get_admin_service,
    get_aviator_service,
    get_bot_service,
    get_keno_service,
    get_room_service,
    get_slots_service,
    get_wallet_service,
    manager,
    require_admin_dep,
    require_super_admin_dep,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])

_SLOTS_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "coin_bet_options", "default_coin_bet", "default_active_lines",
    "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent", "symbol_weights", "payouts",
}

_KENO_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "bet_options", "default_bet",
    "bet_window_seconds", "draw_interval_seconds", "result_pause_seconds",
    "max_payout_per_ticket", "max_tickets_per_player",
    "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent", "payouts",
}

_AVIATOR_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "min_bet", "max_bet",
    "house_edge_percent", "betting_window_seconds", "growth_rate",
    "max_multiplier_cap", "crashed_pause_seconds",
}


@router.post("/login")
async def admin_login(
    payload: dict = Body(...),
    x_telegram_init_data: str | None = Header(default=None, alias="X-Telegram-Init-Data"),
):
    telegram_id = await _resolve_telegram_id(x_telegram_init_data)
    admin_service = get_admin_service()
    if not telegram_id or not await admin_service.is_admin(telegram_id) or not verify_totp(telegram_id, str(payload.get("totp_code", ""))):
        raise HTTPException(status_code=403, detail="Telegram verification and a valid authenticator code are required")
    response = JSONResponse({"is_admin": True, "is_super_admin": await admin_service.is_super_admin(telegram_id)})
    response.set_cookie(
        "admin_session", create_admin_session(telegram_id), max_age=ADMIN_SESSION_TTL_SECONDS,
        httponly=True, secure=True, samesite="strict", path="/api/admin",
    )
    return response


@router.post("/logout")
async def admin_logout():
    response = JSONResponse({"message": "Logged out"})
    response.delete_cookie("admin_session", path="/api/admin")
    return response


@router.get("/me")
async def admin_me(admin_id: str = Depends(require_admin_dep)):
    admin_service = get_admin_service()
    return {"is_admin": True, "is_super_admin": await admin_service.is_super_admin(admin_id)}


@router.get("/uploads/{filename}")
async def admin_deposit_screenshot(filename: str, admin_id: str = Depends(require_admin_dep)):
    if Path(filename).name != filename or not filename.endswith((".jpg", ".png", ".webp")):
        raise HTTPException(status_code=404, detail="Screenshot not found")
    from src.services.screenshot_storage import get_screenshot
    content, mime = get_screenshot(filename)
    if content is None:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return Response(content=content, media_type=mime)


@router.post("/broadcasts")
async def admin_broadcast(background_tasks: BackgroundTasks, payload: dict = Body(...), admin_id: str = Depends(require_admin_dep)):
    from src.repositories.base import BaseRepository
    row = await BaseRepository()._fetchrow("SELECT status FROM broadcast_progress WHERE id = 'active'")
    if row and row["status"] in ("running", "cancelling"):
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


@router.post("/broadcasts/cancel")
async def admin_cancel_broadcast(admin_id: str = Depends(require_admin_dep)):
    from src.repositories.base import BaseRepository
    repo = BaseRepository()
    row = await repo._fetchrow("SELECT status FROM broadcast_progress WHERE id = 'active'")
    if not row:
        raise HTTPException(status_code=400, detail="No broadcast has been started.")

    await repo._execute("""
        UPDATE broadcast_progress
        SET status = 'cancelled', updated_at = now()
        WHERE id = 'active'
    """)
    await BroadcastService().cancel()
    return {"status": "cancelled", "message": "Broadcast cancelled and state reset."}


@router.get("/broadcasts/status")
async def admin_broadcast_status(admin_id: str = Depends(require_admin_dep)):
    from datetime import datetime, timezone, timedelta
    from src.repositories.base import BaseRepository
    repo = BaseRepository()
    row = await repo._fetchrow("SELECT * FROM broadcast_progress WHERE id = 'active'")
    if not row:
        return {"status": "idle", "total_users": 0, "sent_users": 0, "delivered_users": 0, "failed_users": 0}

    # Automatic recovery of stuck/orphaned states
    if row["status"] in ("cancelling", "running"):
        updated_at = row["updated_at"]
        stale = False
        if row["status"] == "cancelling":
            stale = True
        elif updated_at:
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if (now - updated_at) > timedelta(seconds=45):
                stale = True

        if stale:
            await repo._execute("""
                UPDATE broadcast_progress
                SET status = 'cancelled', updated_at = now()
                WHERE id = 'active'
            """)
            row = await repo._fetchrow("SELECT * FROM broadcast_progress WHERE id = 'active'")

    return {
        "status": row["status"],
        "total_users": row["total_users"],
        "sent_users": row["sent_users"],
        "delivered_users": row["delivered_users"],
        "failed_users": row["failed_users"],
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None
    }


@router.get("/admins")
async def admin_list_admins(admin_id: str = Depends(require_admin_dep)):
    admins = await get_admin_service().list_admins()
    return {"admins": [{"telegram_id": a.telegram_id, "is_super_admin": a.is_super_admin, "added_by": a.added_by} for a in admins]}


@router.post("/admins")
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


@router.delete("/admins/{telegram_id}")
async def admin_remove_admin(telegram_id: str, requester: str = Depends(require_super_admin_dep)):
    try:
        await get_admin_service().remove_admin(requester, telegram_id)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"message": "Admin removed"}


@router.post("/admins/promote")
async def admin_promote_admin(payload: dict = Body(...), requester: str = Depends(require_super_admin_dep)):
    try:
        admin = await get_admin_service().promote_to_super_admin(requester, payload["telegram_id"])
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return {"id": admin.id, "telegram_id": admin.telegram_id, "is_super_admin": admin.is_super_admin}


@router.get("/payment-methods")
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


@router.post("/payment-methods")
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


@router.delete("/payment-methods/{method_id}")
async def admin_delete_payment_method(method_id: str, admin_id: str = Depends(require_admin_dep)):
    await get_admin_service().delete_payment_method(method_id)
    return {"message": "Payment method deleted"}


@router.get("/settings")
async def admin_get_settings(admin_id: str = Depends(require_admin_dep)):
    s = await get_admin_service().get_settings()
    return s.model_dump()


@router.put("/settings")
async def admin_update_settings(payload: dict = Body(...), requester: str = Depends(require_admin_dep)):
    try:
        s = await get_admin_service().update_settings(requester, payload)
    except NotSuperAdminError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return s.model_dump()


@router.get("/bot-system/status")
async def admin_get_bot_status(admin_id: str = Depends(require_admin_dep)):
    s = await get_admin_service().get_settings()
    bots = await get_bot_service().ensure_bots_initialized()
    return {
        "tracks": {
            "real_10": {"enabled": s.bot_enabled_real_10, "max_bots": s.max_bots_real_10, "stake_amount": s.stake_amount_real_10},
            "real_50": {"enabled": s.bot_enabled_real_50, "max_bots": s.max_bots_real_50, "stake_amount": s.stake_amount_real_50},
            "bonus": {"enabled": s.bot_enabled_bonus, "max_bots": s.max_bots_bonus, "stake_amount": s.stake_amount_bonus},
        },
        "bot_system_enabled": s.bot_enabled_real_10,
        "deposits_enabled": s.deposits_enabled,
        "bot_count": len(bots),
        "bots": [b.model_dump() for b in bots],
    }


@router.post("/bot-system/toggle")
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


@router.post("/deposits/toggle")
async def admin_toggle_deposits(payload: dict = Body(...), requester: str = Depends(require_admin_dep)):
    enabled = bool(payload.get("enabled", True))
    s = await get_admin_service().toggle_deposits(requester, enabled)
    return {"deposits_enabled": s.deposits_enabled}


@router.get("/deposits/pending")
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


@router.get("/deposits/history")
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


@router.post("/deposits/{transaction_id}/approve")
async def admin_approve_deposit(transaction_id: str, admin_id: str = Depends(require_admin_dep)):
    try:
        wallets = get_wallet_service()
        txn = await wallets.approve_topup(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.bonus_grant:
        await wallets.promo_service.notify_bonus(txn.bonus_grant)
    return {"status": txn.status}


@router.post("/deposits/{transaction_id}/reject")
async def admin_reject_deposit(transaction_id: str, payload: dict = Body(default={}), admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().reject_topup(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@router.get("/withdrawals/pending")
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


@router.get("/withdrawals/history")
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


@router.post("/withdrawals/{transaction_id}/approve")
async def admin_approve_withdrawal(transaction_id: str, admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().approve_withdrawal(transaction_id, admin_id)
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@router.post("/withdrawals/{transaction_id}/reject")
async def admin_reject_withdrawal(transaction_id: str, payload: dict = Body(default={}), admin_id: str = Depends(require_admin_dep)):
    try:
        txn = await get_wallet_service().reject_withdrawal(transaction_id, admin_id, payload.get("note", ""))
    except TransactionNotFoundError:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"status": txn.status}


@router.get("/users")
async def admin_list_users(limit: int = 200, search: str = "", admin_id: str = Depends(require_admin_dep)):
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


@router.post("/users/{player_id}/ban")
async def admin_ban_user(
    player_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
    reason = (payload or {}).get("reason") or "Suspended by admin"
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    await player_repo.set_banned(player_id, True, reason)
    logger.warning("Admin %s banned player %s: %s", requester, player_id, reason)
    return {"success": True, "player_id": player_id, "is_banned": True, "ban_reason": reason}


@router.post("/users/{player_id}/unban")
async def admin_unban_user(
    player_id: str,
    requester: str = Depends(require_super_admin_dep),
):
    player_repo = PlayerRepository()
    player = await player_repo.get_by_id(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    await player_repo.set_banned(player_id, False)
    logger.warning("Admin %s unbanned player %s", requester, player_id)
    return {"success": True, "player_id": player_id, "is_banned": False}


@router.post("/users/{player_id}/reset-balance")
async def admin_reset_user_balance(
    player_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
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


@router.get("/referrals")
async def admin_list_referrals(admin_id: str = Depends(require_admin_dep)):
    from src.services.referral_service import ReferralService

    return await ReferralService().list_all_for_admin()


@router.get("/games")
async def admin_list_games(limit: int = 50, state: Optional[str] = None, admin_id: str = Depends(require_admin_dep)):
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


@router.post("/games/{room_id}/terminate")
async def admin_terminate_game(
    room_id: str,
    payload: dict = Body(default={}),
    requester: str = Depends(require_super_admin_dep),
):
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


@router.delete("/games/{room_id}")
async def admin_delete_game(
    room_id: str,
    requester: str = Depends(require_super_admin_dep),
):
    try:
        room = await get_room_service().get_room(room_id)
    except RoomNotFoundError:
        raise HTTPException(status_code=404, detail="Game not found")

    if room.state != "waiting":
        raise HTTPException(
            status_code=400,
            detail=f"Only a waiting game room can be deleted (current state: {room.state})",
        )

    await get_room_service().rooms._execute("DELETE FROM cards WHERE room_id = $1", room_id)
    await get_room_service().rooms._execute("DELETE FROM game_rooms WHERE id = $1", room_id)

    logger.warning("Admin %s deleted waiting room %s", requester, room_id)
    return {"success": True, "message": "Waiting room deleted successfully."}


@router.get("/report")
async def admin_report(admin_id: str = Depends(require_admin_dep)):
    from src.repositories.transaction_repository import TransactionRepository as TR
    from src.repositories.player_repository import PlayerRepository as PR
    room_service = get_room_service()
    txn_repo = TR()
    pr_repo = PR()

    tracks = {}
    total_active_players = 0
    for t in RoomService.TRACKS:
        r = await room_service.get_or_create_waiting_session(t)
        p_count = len(r.taken_cartelas)
        total_active_players += p_count
        tracks[t] = {
            "room_id": r.id,
            "room_state": r.state,
            "players_in_round": p_count,
            "prize_pool": r.prize_pool,
            "called_numbers": len(r.called_numbers),
        }
    room = await room_service.get_or_create_waiting_session("real_10")
    pending_deposits = await get_wallet_service().list_pending_topups()
    pending_withdrawals = await get_wallet_service().list_pending_withdrawals()
    recent_games = await get_room_service().rooms.list_recent(limit=200)
    finished_games = [r for r in recent_games if r.state == "ended"]
    total_paid_out = sum(w.get("payout", 0) for r in finished_games for w in r.winners)
    
    dashboard_metrics, user_growth, registered_users_count = await asyncio.gather(
        txn_repo.get_dashboard_metrics(),
        pr_repo.get_user_growth_stats(days=7),
        pr_repo.count(),
    )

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
        "room_id": room.id,
        "room_state": room.state,
        "players_in_round": len(room.taken_cartelas),
        "prize_pool": room.prize_pool,
        "called_numbers": len(room.called_numbers),
        "pending_deposits": len(pending_deposits),
        "pending_withdrawals": len(pending_withdrawals),
        "registered_users": registered_users_count,
        "games_played_recent": len(finished_games),
        "total_paid_out_recent": total_paid_out,
        "recent_games_list": recent_list,
        "active_players_count": total_active_players,
        "dashboard_metrics": dashboard_metrics,
        "user_growth": user_growth,
    }


@router.get("/economy")
async def admin_economy_summary(admin_id: str = Depends(require_admin_dep)):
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
            "total_real_balance": int(wallet_totals.get("total_real_balance", 0)),
            "total_bonus_balance": int(wallet_totals.get("total_bonus_balance", 0)),
            "total_won_balance": int(wallet_totals.get("total_won_balance", 0)),
        },
        "time_series": time_series_out,
        "top_depositors": depositors_out,
        "top_winners": winners_out,
    }


@router.get("/economy/user/{player_id}")
async def admin_economy_user(player_id: str, admin_id: str = Depends(require_admin_dep)):
    from src.repositories.transaction_repository import TransactionRepository as TR
    txn_repo = TR()
    player = await PlayerRepository().get_by_id(player_id)
    if not player:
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
# Slots Admin
# ---------------------------------------------------------------------------

@router.get("/slots/settings")
async def admin_get_slots_settings(admin_id: str = Depends(require_admin_dep)):
    service = get_slots_service()
    s = await service.get_settings()
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp(s.symbol_weights, s.payouts)
    data["max_active_lines"] = MAX_ACTIVE_LINES
    data["wild_symbol"] = WILD_SYMBOL
    data["partial_match_symbols"] = PARTIAL_MATCH_SYMBOLS
    return data


@router.post("/slots/preset")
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


@router.put("/slots/settings")
async def admin_update_slots_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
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


@router.get("/slots/spins")
async def admin_list_slot_spins(limit: int = 50, wins_only: bool = False, admin_id: str = Depends(require_admin_dep)):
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


@router.get("/slots/stats")
async def admin_slots_stats(admin_id: str = Depends(require_admin_dep)):
    service = get_slots_service()
    stats = await service.admin_stats()
    stats["total_bonus_liability"] = await service.slots_wallets.total_bonus_balance()
    return stats


# ---------------------------------------------------------------------------
# Keno Admin
# ---------------------------------------------------------------------------

@router.get("/keno/settings")
async def admin_get_keno_settings(admin_id: str = Depends(require_admin_dep)):
    service = get_keno_service()
    s = await service.get_settings()
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat()
    data["estimated_rtp"] = service.estimate_rtp_table(s.payouts)
    data["max_picks"] = KENO_MAX_PICKS
    data["min_picks"] = KENO_MIN_PICKS
    data["total_numbers"] = KENO_TOTAL_NUMBERS
    return data


@router.post("/keno/preset")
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


@router.put("/keno/settings")
async def admin_update_keno_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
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


@router.get("/keno/tickets")
async def admin_list_keno_tickets(limit: int = 50, wins_only: bool = False, admin_id: str = Depends(require_admin_dep)):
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


@router.get("/keno/stats")
async def admin_keno_stats(admin_id: str = Depends(require_admin_dep)):
    service = get_keno_service()
    stats = await service.admin_stats()
    stats["total_bonus_liability"] = await service.keno_wallets.total_bonus_balance()
    return stats


# ---------------------------------------------------------------------------
# Aviator Admin
# ---------------------------------------------------------------------------

@router.get("/aviator/bets")
async def admin_list_aviator_bets(
    limit: int = 50,
    wins_only: bool = False,
    admin_id: str = Depends(require_admin_dep),
):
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


_AVIATOR_SETTINGS_FIELDS = {
    "enabled", "admin_only_mode", "min_bet", "max_bet",
    "house_edge_percent", "betting_window_seconds", "growth_rate",
    "max_multiplier_cap", "crashed_pause_seconds",
    "stop_loss_enabled", "daily_loss_limit",
}


@router.get("/aviator/stats")
async def admin_aviator_stats(admin_id: str = Depends(require_admin_dep)):
    service = get_aviator_service()
    return await service.admin_stats()


@router.get("/aviator/settings")
async def admin_get_aviator_settings(admin_id: str = Depends(require_admin_dep)):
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


@router.post("/aviator/preset")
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


@router.put("/aviator/settings")
async def admin_update_aviator_settings(
    payload: dict = Body(...),
    requester: str = Depends(require_admin_dep),
):
    fields = {k: v for k, v in payload.items() if k in _AVIATOR_SETTINGS_FIELDS}
    if not fields:
        raise HTTPException(status_code=400, detail="No recognized settings fields in request body")

    if "daily_loss_limit" in fields and (not isinstance(fields["daily_loss_limit"], int) or fields["daily_loss_limit"] < 0):
        raise HTTPException(status_code=400, detail="daily_loss_limit must be an integer >= 0")

    if "min_bet" in fields and (not isinstance(fields["min_bet"], int) or fields["min_bet"] <= 0):
        raise HTTPException(status_code=400, detail="min_bet must be a positive integer")
    if "max_bet" in fields and (not isinstance(fields["max_bet"], int) or fields["max_bet"] <= 0):
        raise HTTPException(status_code=400, detail="max_bet must be a positive integer")

    service = get_aviator_service()
    curr_s = await service.get_settings()
    eff_min = fields["min_bet"] if "min_bet" in fields else curr_s.min_bet
    eff_max = fields["max_bet"] if "max_bet" in fields else curr_s.max_bet
    if eff_min > eff_max:
        raise HTTPException(status_code=400, detail=f"Min bet ({eff_min} ETB) cannot be greater than Max bet ({eff_max} ETB)")

    if "house_edge_percent" in fields and not (0 <= float(fields["house_edge_percent"]) <= 50):
        raise HTTPException(status_code=400, detail="house_edge_percent must be between 0 and 50")
    if "growth_rate" in fields and float(fields["growth_rate"]) <= 0:
        raise HTTPException(status_code=400, detail="growth_rate must be positive")

    s = await service.update_settings(fields)
    data = s.model_dump()
    data["updated_at"] = s.updated_at.isoformat() if hasattr(s.updated_at, "isoformat") else str(s.updated_at)
    data["house_edge_percent"] = float(s.house_edge_percent)
    data["betting_window_seconds"] = float(s.betting_window_seconds)
    data["growth_rate"] = float(s.growth_rate)
    data["max_multiplier_cap"] = float(s.max_multiplier_cap)
    data["crashed_pause_seconds"] = float(s.crashed_pause_seconds)
    return data
