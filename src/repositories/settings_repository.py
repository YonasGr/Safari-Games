"""Postgres repository for the singleton system_settings row."""
from typing import Optional

from src.models.schemas import SystemSettings, utcnow
from src.repositories.base import BaseRepository

_DOC_ID = "global"

_COLUMNS = (
    "id", "stake_amount", "free_credit_amount", "lobby_countdown_seconds",
    "draw_interval", "min_deposit", "max_deposit", "min_withdrawal",
    "max_withdrawal", "payout_ratio", "referral_bonus", "max_referrals_per_user",
    "cards_per_player", "min_players_to_start", "cartela_min", "cartela_max",
    "game_inactivity_timeout_minutes", "support_contact", "updated_at",
)


class SettingsRepository(BaseRepository):
    table_name = "system_settings"

    async def get(self) -> Optional[SystemSettings]:
        row = await self._fetchrow("SELECT * FROM system_settings WHERE id = $1", _DOC_ID)
        return SystemSettings(**row) if row else None

    async def get_or_create(self) -> SystemSettings:
        existing = await self.get()
        if existing:
            return existing
        defaults = SystemSettings(id=_DOC_ID)
        data = defaults.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"""
            INSERT INTO system_settings ({columns}) VALUES ({placeholders})
            ON CONFLICT (id) DO NOTHING
            """,
            *(data[c] for c in _COLUMNS),
        )
        # Someone else may have created it in a race between the check
        # above and this insert - fetch back the authoritative row either
        # way, exactly like Firestore's set(merge=True) round trip did.
        return await self.get()

    async def update(self, fields: dict) -> SystemSettings:
        await self.get_or_create()  # ensure the row exists first
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("system_settings", "id", _DOC_ID, fields)
        return await self.get()
