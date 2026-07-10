"""
Shared admin-notification pipeline.

The bot process and the API process run as separate containers (see
docker-compose), so they can't share in-memory state - but they share the
same Telegram bot token and the same Firestore-backed services. This
module is the SINGLE place that knows how to alert admins about a pending
deposit or withdrawal, using a lightweight `telegram.Bot` client (not the
polling `Application`) that either process can call directly.

This is what makes Mini-App-submitted deposits/withdrawals reach admins
exactly the same way bot-submitted ones do: both `WalletService.request_deposit`
and `WalletService.request_withdrawal` call straight into this module, so
there is only ever ONE notification code path, regardless of where the
request came from.

Admins tapping Approve/Reject on the resulting message hit the same
callback_data format (`topup_approve_<id>` / `withdrawal_approve_<id>`,
etc) that the bot's polling Application already handles - so the button
works no matter which process sent the message.
"""
import logging
from typing import Iterable, Optional

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup

from src.core.config import settings
from src.models.schemas import Transaction
from src.repositories import AdminRepository, PlayerRepository

logger = logging.getLogger(__name__)

_bot: Optional[Bot] = None


def _get_bot() -> Optional[Bot]:
    global _bot
    if not settings.telegram_bot_token:
        return None
    if _bot is None:
        _bot = Bot(token=settings.telegram_bot_token)
    return _bot


async def _admin_chat_targets() -> Iterable[str]:
    """Every chat a notification should go to: the shared admin group if
    configured, otherwise every admin's DM - env-configured ones AND
    anyone the super admin has added dynamically via the admin panel."""
    if settings.admin_chat_id:
        return [settings.admin_chat_id]
    ids = {str(a) for a in settings.admin_ids}
    try:
        admins = await AdminRepository().list_all()
        ids.update(a.telegram_id for a in admins)
    except Exception:  # noqa: BLE001
        logger.exception("Failed to load dynamic admin list for notification")
    return [i for i in ids if i]


async def _send(caption: str, keyboard: InlineKeyboardMarkup, photo_file_id: Optional[str] = None) -> None:
    bot = _get_bot()
    if not bot:
        logger.warning("TELEGRAM_BOT_TOKEN not configured - skipping admin notification")
        return
    targets = await _admin_chat_targets()
    if not targets:
        logger.warning("No admin chat/ids configured - deposit/withdrawal request has no one to notify")
        return
    for chat_id in targets:
        try:
            if photo_file_id:
                await bot.send_photo(chat_id=chat_id, photo=photo_file_id, caption=caption, parse_mode="Markdown", reply_markup=keyboard)
            else:
                await bot.send_message(chat_id=chat_id, text=caption, parse_mode="Markdown", reply_markup=keyboard)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to notify admin chat %s", chat_id)


async def notify_admins_of_deposit(txn: Transaction) -> None:
    player = await PlayerRepository().get_by_id(txn.player_id)
    player_label = (player.payment_name or player.display_name) if player else txn.player_id
    phone = (player.phone_number if player else None) or "N/A"
    caption = (
        f"💳 *New deposit request*\n\n"
        f"Player: {player_label}"
        + (f" (`{player.telegram_id}`)" if player else "")
        + f"\nPhone: {phone}\n"
        f"Amount: {txn.amount} ETB\n"
        f"Method: {txn.payment_method}\n"
        f"Transaction: `{txn.id}`"
    )
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"topup_approve_{txn.id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"topup_reject_{txn.id}"),
    ]])
    # A screenshot uploaded from either the bot (Telegram file_id) or the
    # Mini App (served URL, mentioned in the caption since a raw HTTP URL
    # can't be sent as a Telegram photo without re-uploading it) works the
    # same way here.
    if txn.screenshot_url and not txn.screenshot_file_id:
        base = settings.public_base_url or ""
        caption += f"\nScreenshot: {base}{txn.screenshot_url}"
    await _send(caption, keyboard, photo_file_id=txn.screenshot_file_id)


async def notify_admins_of_withdrawal(txn: Transaction) -> None:
    player = await PlayerRepository().get_by_id(txn.player_id)
    player_label = (player.payment_name or player.display_name) if player else txn.player_id
    caption = (
        f"🏧 *New withdrawal request*\n\n"
        f"Player: {player_label}"
        + (f" (`{player.telegram_id}`)" if player else "")
        + f"\nLegal name: {txn.legal_name}\n"
        f"Amount: {abs(txn.amount)} ETB\n"
        f"Method: {txn.payment_method}\n"
        f"Send to: {txn.withdrawal_address}\n"
        f"Transaction: `{txn.id}`"
    )
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Mark Paid", callback_data=f"withdrawal_approve_{txn.id}"),
        InlineKeyboardButton("❌ Reject & Refund", callback_data=f"withdrawal_reject_{txn.id}"),
    ]])
    await _send(caption, keyboard)


_bot_username: Optional[str] = None

async def get_bot_username() -> str:
    global _bot_username
    if _bot_username is None:
        try:
            bot = _get_bot()
            if bot:
                me = await bot.get_me()
                _bot_username = me.username
        except Exception:
            logger.exception("Failed to fetch bot username dynamically")
    return _bot_username or "SafricBingoBot"
