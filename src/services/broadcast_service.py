"""Safe, rate-limited Telegram broadcasts for platform announcements."""
import asyncio
import logging
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import urlparse

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.error import TelegramError

from src.core.config import settings
from src.repositories.player_repository import PlayerRepository

logger = logging.getLogger(__name__)
MAX_BUTTONS = 3
RECIPIENT_BATCH_SIZE = 25


class BroadcastValidationError(ValueError):
    pass


@dataclass(frozen=True)
class BroadcastResult:
    attempted: int
    delivered: int
    failed: int


@dataclass(frozen=True)
class BroadcastPhoto:
    """A validated local image supplied by an authenticated administrator."""

    content: bytes
    filename: str


def validate_buttons(buttons: Optional[Iterable[dict]]) -> list[dict]:
    cleaned: list[dict] = []
    for item in buttons or []:
        text = str(item.get("text") or "").strip()
        url = str(item.get("url") or "").strip()
        if not text and not url:
            continue
        if not text or not url:
            raise BroadcastValidationError("Each button needs both a label and a URL")
        if len(text) > 64:
            raise BroadcastValidationError("Button labels must be 64 characters or fewer")
        parsed = urlparse(url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise BroadcastValidationError("Button URLs must start with http:// or https://")
        cleaned.append({"text": text, "url": url})
    if len(cleaned) > MAX_BUTTONS:
        raise BroadcastValidationError(f"A broadcast can have at most {MAX_BUTTONS} buttons")
    return cleaned


class BroadcastService:
    def __init__(self, player_repo: Optional[PlayerRepository] = None):
        self.players = player_repo or PlayerRepository()

    async def send(self, text: str, *, photo: Optional[BroadcastPhoto] = None, buttons: Optional[Iterable[dict]] = None, bot: Optional[Bot] = None) -> BroadcastResult:
        text = (text or "").strip()
        if not text and not photo:
            raise BroadcastValidationError("Write a message or attach an image")
        if len(text) > (1024 if photo else 4096):
            raise BroadcastValidationError("Message is too long for this broadcast format")
        clean_buttons = validate_buttons(buttons)
        markup = InlineKeyboardMarkup([[InlineKeyboardButton(b["text"], url=b["url"])] for b in clean_buttons]) if clean_buttons else None
        sender = bot or Bot(token=settings.telegram_bot_token)
        attempted = delivered = failed = offset = 0
        while True:
            recipients = await self.players.list_telegram_ids(limit=RECIPIENT_BATCH_SIZE, offset=offset)
            if not recipients:
                break
            offset += len(recipients)
            attempted += len(recipients)

            async def deliver(chat_id: str) -> bool:
                try:
                    if photo:
                        await sender.send_photo(
                            chat_id=chat_id,
                            photo=InputFile(photo.content, filename=photo.filename),
                            caption=text or None,
                            reply_markup=markup,
                        )
                    else:
                        await sender.send_message(chat_id=chat_id, text=text, reply_markup=markup)
                    return True
                except TelegramError:
                    logger.info("Broadcast could not reach Telegram user %s", chat_id)
                    return False
                except Exception:
                    logger.exception("Broadcast failed for Telegram user %s", chat_id)
                    return False

            results = await asyncio.gather(*(deliver(recipient) for recipient in recipients))
            delivered += sum(results)
            failed += len(results) - sum(results)
            if len(recipients) == RECIPIENT_BATCH_SIZE:
                await asyncio.sleep(1)
        return BroadcastResult(attempted=attempted, delivered=delivered, failed=failed)
