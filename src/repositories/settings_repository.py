"""Firestore repository for the singleton runtime SystemSettings document."""
from typing import Optional

from src.core.config import settings as env_settings
from src.models.schemas import SystemSettings, utcnow
from src.repositories.base import BaseRepository

_DOC_ID = "global"


class SettingsRepository(BaseRepository):
    collection_name = "system_settings"

    async def get(self) -> Optional[SystemSettings]:
        doc = await self.collection.document(_DOC_ID).get()
        if not doc.exists:
            return None
        return SystemSettings(**doc.to_dict())

    async def get_or_create(self) -> SystemSettings:
        existing = await self.get()
        if existing:
            if existing.cards_per_player < 4:
                existing.cards_per_player = 4
                await self.update({"cards_per_player": 4})
            return existing
        # First boot: seed from the .env defaults so existing deployments
        # keep behaving the same way until an admin changes something.
        defaults = SystemSettings(
            stake_amount=env_settings.game_stake_amount,
            free_credit_amount=env_settings.free_credit_amount,
            lobby_countdown_seconds=env_settings.lobby_countdown_seconds,
            draw_interval=env_settings.default_draw_interval,
            referral_bonus=env_settings.referral_bonus_amount,
            max_referrals_per_user=env_settings.max_referrals_per_user,
            cards_per_player=4,
            min_players_to_start=env_settings.min_players_to_start,
            cartela_min=1,
            cartela_max=250,
            game_inactivity_timeout_minutes=0,
        )
        await self.collection.document(_DOC_ID).set(defaults.model_dump())
        return defaults

    async def update(self, fields: dict) -> SystemSettings:
        fields = {**fields, "updated_at": utcnow()}
        await self.collection.document(_DOC_ID).set(fields, merge=True)
        return await self.get_or_create()
