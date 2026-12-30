"""Winner announcement queue and deposit bonus behaviour."""
import asyncio
import logging
from typing import Optional

from src.core.db import advisory_task_lock
from src.repositories.player_repository import PlayerRepository
from src.repositories.promo_repository import PromoRepository
from src.services import promo_rules as rules
from src.services.broadcast_service import BroadcastService

logger = logging.getLogger(__name__)
_POLL_SECONDS = 5


class PromoError(ValueError):
    pass


class BroadcastBusyError(PromoError):
    pass


async def _bot():
    from src.services.notifications import _get_bot

    return await _get_bot()


class PromoService:
    def __init__(self, repo: Optional[PromoRepository] = None):
        self.repo = repo or PromoRepository()

    # -- configuration ------------------------------------------------
    async def update_settings(self, fields: dict) -> dict:
        clean = {k: v for k, v in fields.items() if v is not None}
        ints = {
            "winner_interval_minutes": (1, 1440),
            "bonus_min_deposit": (1, 1_000_000),
            "bonus_value": (0, 1_000_000),
            "bonus_cap": (0, 1_000_000),
        }
        for key, (low, high) in ints.items():
            if key in clean:
                try:
                    clean[key] = int(clean[key])
                except (TypeError, ValueError):
                    raise PromoError(f"{key.replace('_', ' ')} must be a whole number")
                if not low <= clean[key] <= high:
                    raise PromoError(f"{key.replace('_', ' ')} must be between {low} and {high}")
        for key in ("winner_paused", "bonus_enabled", "bonus_once_per_player"):
            if key in clean and not isinstance(clean[key], bool):
                raise PromoError(f"{key} must be true or false")
        if clean.get("bonus_type", "fixed") not in ("fixed", "percent"):
            raise PromoError("Bonus type must be fixed or percent")
        if clean.get("bonus_wallet", "bonus") not in ("bonus", "main"):
            raise PromoError("Bonus wallet must be bonus or main")
        current = await self.repo.get_settings()
        merged = {**current, **clean}
        if merged["bonus_type"] == "percent" and merged["bonus_value"] > 100:
            raise PromoError("A percentage bonus cannot be more than 100")
        if "winner_template" in clean:
            clean["winner_template"] = rules.validate_template(
                clean["winner_template"], rules.WINNER_FIELDS, ("name", "amount"))
        if "bonus_template" in clean:
            clean["bonus_template"] = rules.validate_template(
                clean["bonus_template"], rules.BONUS_FIELDS, ("min_deposit", "bonus"))
        if len(str(clean.get("bonus_custom_message", ""))) > 500:
            raise PromoError("Your own message must be 500 characters or fewer")
        return await self.repo.update_settings(clean)

    # -- winners ------------------------------------------------------
    async def add_winner_list(self, text: str, admin_id: str) -> dict:
        winners, errors = rules.parse_winner_list(text)
        if errors:
            return {"added": 0, "skipped": 0, "errors": errors}
        added, skipped = await self.repo.enqueue(winners, admin_id)
        return {"added": added, "skipped": skipped, "errors": []}

    async def post_next_winner(self, bot=None) -> bool:
        winner = await self.repo.next_due_winner()
        if not winner:
            return False
        bot = bot or await _bot()
        if not bot or not await self.repo.claim_broadcast_slot():
            return False  # stays queued; retried on the next tick
        seq = winner["seq"]
        try:
            if not await self.repo.mark_sending(seq):
                await self.repo.release_broadcast_slot("completed")
                return False
            s = await self.repo.get_settings()
            text = rules.render(s["winner_template"], {
                "name": winner["winner_name"],
                "amount": f"{winner['amount']:,}",
                "phone": winner["phone_masked"],
            })
            result = await BroadcastService().send(text, bot=bot)
            stopped = result.attempted and await self._was_cancelled()
            await self.repo.finish_winner(
                seq, "cancelled" if stopped else "posted", result.delivered, result.failed)
        except asyncio.CancelledError:
            await self.repo.release_broadcast_slot()
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Winner post %s failed", seq)
            await self.repo.finish_winner(seq, "failed", error=str(exc)[:300])
            await self.repo.release_broadcast_slot()
        return True

    async def _was_cancelled(self) -> bool:
        return await self.repo._fetchval(
            "SELECT status FROM broadcast_progress WHERE id = 'active'") == "cancelled"

    # -- deposit bonus ------------------------------------------------
    def announcement(self, s: dict) -> str:
        return rules.render(s["bonus_template"], {
            "min_deposit": f"{s['bonus_min_deposit']:,}",
            "bonus": rules.bonus_label(s["bonus_type"], s["bonus_value"], s["bonus_cap"]),
            "custom_message": s["bonus_custom_message"],
            "terms": rules.bonus_terms(s["bonus_wallet"]),
        })

    async def prepare_offer_post(self) -> str:
        """Makes the saved offer live and reserves the broadcast slot.
        The caller then runs `send_announcement` in the background."""
        s = await self.repo.get_settings()
        if not s["bonus_enabled"]:
            raise PromoError("Turn the deposit bonus on first")
        if s["bonus_value"] <= 0:
            raise PromoError("Set a bonus amount first")
        if not await self.repo.claim_broadcast_slot():
            raise BroadcastBusyError("Another broadcast is sending. Try again when it finishes.")
        try:
            await self.repo.activate_offer()
        except Exception:
            await self.repo.release_broadcast_slot()
            raise
        return self.announcement(s)

    async def send_announcement(self, text: str) -> None:
        try:
            await BroadcastService().send(text, bot=await _bot())
        except Exception:  # noqa: BLE001
            logger.exception("Bonus announcement failed")
            await self.repo.release_broadcast_slot()

    async def grant_deposit_bonus(self, deposit_id: str, player_id: str, amount: int) -> Optional[dict]:
        return await self.repo.grant_bonus(deposit_id, player_id, amount)

    async def notify_bonus(self, grant: Optional[dict]) -> None:
        """Best effort: the money is already credited if this message fails."""
        if not grant:
            return
        try:
            player = await PlayerRepository().get_by_id(grant["player_id"])
            bot = await _bot()
            if not player or not bot:
                return
            label = "የቦነስ ሂሳብዎ" if grant["wallet"] == "bonus" else "ሂሳብዎ"
            await bot.send_message(
                chat_id=int(player.telegram_id),
                text=(
                    f"🎁 እንኳን ደስ አለዎት! {grant['deposit']:,} ብር ስላስገቡ "
                    f"{grant['amount']:,} ብር ቦነስ አግኝተዋል።\n"
                    f"💳 {label}፦ {grant['new_balance']:,} ብር"
                ),
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to send bonus message to %s", grant["player_id"])


async def winner_posting_task() -> None:
    """Runs in the API process. The advisory lock keeps a single poster
    across workers; the others keep retrying in case the owner dies."""
    service = PromoService()
    while True:
        try:
            async with advisory_task_lock("promo:winner-poster") as owns_task:
                if owns_task:
                    await service.repo.fail_interrupted()
                    while True:
                        try:
                            await service.post_next_winner()
                        except Exception:  # noqa: BLE001
                            logger.exception("Winner poster tick failed")
                        await asyncio.sleep(_POLL_SECONDS)
        except Exception:  # noqa: BLE001
            logger.exception("Winner poster could not start")
        await asyncio.sleep(30)
