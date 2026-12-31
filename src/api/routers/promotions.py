"""Admin endpoints for winner announcements and the deposit bonus."""
import base64
import binascii

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Response

from src.api.dependencies import require_admin_dep, require_super_admin_dep
from src.services.promo_service import BroadcastBusyError, PromoService

router = APIRouter(prefix="/api/admin/promotions", tags=["promotions"])
_WINNER_FIELDS = {"winner_interval_minutes", "winner_paused", "winner_template"}


def get_promo_service() -> PromoService:
    return PromoService()


async def _save(service: PromoService, fields: dict) -> dict:
    try:
        return await service.update_settings(fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("")
async def overview(admin_id: str = Depends(require_admin_dep), service: PromoService = Depends(get_promo_service)):
    s = await service.repo.get_settings()
    return {
        "settings": s,
        "queue": await service.repo.list_queue(),
        "queued_count": await service.repo.queued_count(),
        "bonus_totals": await service.repo.bonus_totals(),
        "bonus_preview": service.announcement(s),
        "referral_totals": await service.repo.referral_totals(),
        "referral_preview": service.referral_announcement(s),
        "referral_custom_image": bool(await service.repo.get_image()),
    }


@router.put("/winners/settings")
async def save_winner_settings(payload: dict = Body(...), admin_id: str = Depends(require_admin_dep),
                               service: PromoService = Depends(get_promo_service)):
    return await _save(service, {k: v for k, v in payload.items() if k in _WINNER_FIELDS})


@router.post("/winners")
async def add_winners(payload: dict = Body(...), admin_id: str = Depends(require_admin_dep),
                      service: PromoService = Depends(get_promo_service)):
    result = await service.add_winner_list(str(payload.get("text", "")), admin_id)
    if result["errors"]:
        raise HTTPException(status_code=400, detail="\n".join(result["errors"][:10]))
    return result


@router.delete("/winners")
async def clear_queue(admin_id: str = Depends(require_admin_dep), service: PromoService = Depends(get_promo_service)):
    return {"cancelled": await service.repo.cancel_queued()}


@router.delete("/winners/{seq}")
async def remove_winner(seq: int, admin_id: str = Depends(require_admin_dep),
                        service: PromoService = Depends(get_promo_service)):
    if not await service.repo.cancel_queued(seq):
        raise HTTPException(status_code=404, detail="That winner is no longer waiting in the queue")
    return {"cancelled": 1}


# The bonus gives away money, so only the super admin can change or post it.
@router.put("/bonus")
async def save_bonus(payload: dict = Body(...), admin_id: str = Depends(require_super_admin_dep),
                     service: PromoService = Depends(get_promo_service)):
    return await _save(service, {k: v for k, v in payload.items() if k.startswith("bonus_")})


@router.post("/bonus/post")
async def post_bonus(background_tasks: BackgroundTasks, admin_id: str = Depends(require_super_admin_dep),
                     service: PromoService = Depends(get_promo_service)):
    try:
        text = await service.prepare_offer_post()
    except BroadcastBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    background_tasks.add_task(service.send_announcement, text)
    return {"status": "started"}


@router.put("/referral")
async def save_referral(payload: dict = Body(...), admin_id: str = Depends(require_super_admin_dep),
                        service: PromoService = Depends(get_promo_service)):
    return await _save(service, {k: v for k, v in payload.items() if k.startswith("ref_")})


@router.post("/referral/post")
async def post_referral(background_tasks: BackgroundTasks, admin_id: str = Depends(require_super_admin_dep),
                        service: PromoService = Depends(get_promo_service)):
    try:
        text, photo = await service.prepare_referral_post()
    except BroadcastBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    background_tasks.add_task(service.send_announcement, text, photo)
    return {"status": "started"}


@router.get("/referral/image")
async def referral_image(admin_id: str = Depends(require_admin_dep),
                         service: PromoService = Depends(get_promo_service)):
    photo = await service.referral_photo()
    kind = "image/jpeg" if photo.filename.endswith(".jpg") else "image/png"
    return Response(photo.content, media_type=kind, headers={"Cache-Control": "no-store"})


@router.post("/referral/image")
async def upload_referral_image(payload: dict = Body(...), admin_id: str = Depends(require_super_admin_dep),
                                service: PromoService = Depends(get_promo_service)):
    try:
        data = str(payload.get("data", ""))
        await service.set_referral_image(base64.b64decode(data.split(",", 1)[-1], validate=True))
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True}


@router.delete("/referral/image")
async def default_referral_image(admin_id: str = Depends(require_super_admin_dep),
                                 service: PromoService = Depends(get_promo_service)):
    await service.repo.reset_image()
    return {"success": True}
