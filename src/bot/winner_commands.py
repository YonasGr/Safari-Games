"""Admin bot commands for the winner announcement queue."""
from src.services.promo_service import PromoService

_AWAITING = "awaiting_winner_list"
_HELP = (
    "Send the winners now, one per line:\n\n"
    "Yonas Girma 5000 ETB +2519******89\n"
    "Sara Bekele 1200 ETB 0912345678\n\n"
    "Full phone numbers are masked automatically. Send /cancel to stop."
)


class WinnerCommands:
    def __init__(self, is_admin):
        self._is_admin = is_admin
        self.service = PromoService()

    async def _allowed(self, update) -> bool:
        if update.effective_user and await self._is_admin(update.effective_user.id):
            return True
        await update.effective_message.reply_text("⛔ This command is only available to admins.")
        return False

    async def add_list(self, update, context):
        if not await self._allowed(update):
            return
        parts = (update.effective_message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            context.user_data[_AWAITING] = True
            await update.effective_message.reply_text(_HELP)
            return
        await self._queue(update, context, parts[1])

    async def take_pending_text(self, update, context) -> bool:
        """True if this message was the list we were waiting for."""
        if not context.user_data.get(_AWAITING):
            return False
        if await self._allowed(update):
            await self._queue(update, context, update.effective_message.text or "")
        return True

    async def _queue(self, update, context, text):
        result = await self.service.add_winner_list(text, str(update.effective_user.id))
        message = update.effective_message
        if result["errors"]:
            context.user_data[_AWAITING] = True
            await message.reply_text(
                "⚠️ Nothing was queued. Fix these lines and send the whole list again:\n\n"
                + "\n".join(result["errors"][:10])
                + "\n\nOr send /cancel."
            )
            return
        context.user_data.pop(_AWAITING, None)
        s = await self.service.repo.get_settings()
        waiting = await self.service.repo.queued_count()
        reply = (f"✅ {result['added']} winner(s) queued. {waiting} waiting, "
                 f"one every {s['winner_interval_minutes']} minute(s).")
        if result["skipped"]:
            reply += f"\n{result['skipped']} already in the queue, skipped."
        if s["winner_paused"]:
            reply += "\n⏸️ Posting is paused. Send /resumewinners to start."
        await message.reply_text(reply)

    async def cancel(self, update, context):
        if context.user_data.pop(_AWAITING, None):
            await update.effective_message.reply_text("Cancelled.")

    async def queue(self, update, context):
        if not await self._allowed(update):
            return
        s = await self.service.repo.get_settings()
        waiting = [r for r in await self.service.repo.list_queue() if r["status"] in ("queued", "sending")]
        state = "paused" if s["winner_paused"] else f"every {s['winner_interval_minutes']} min"
        lines = [f"{i}. {r['winner_name']} - {r['amount']:,} ETB" for i, r in enumerate(waiting[:15], 1)]
        await update.effective_message.reply_text(
            f"📋 Winner queue: {len(waiting)} waiting ({state})\n" + "\n".join(lines))

    async def pause(self, update, context):
        await self._set_paused(update, True)

    async def resume(self, update, context):
        await self._set_paused(update, False)

    async def _set_paused(self, update, paused: bool):
        if not await self._allowed(update):
            return
        await self.service.repo.update_settings({"winner_paused": paused})
        await update.effective_message.reply_text(
            "⏸️ Winner posting paused." if paused else "▶️ Winner posting resumed.")

    async def clear(self, update, context):
        if not await self._allowed(update):
            return
        count = await self.service.repo.cancel_queued()
        await update.effective_message.reply_text(f"🗑️ Removed {count} waiting winner(s).")
