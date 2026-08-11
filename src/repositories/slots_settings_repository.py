"""Postgres repository for the singleton slots_settings row.

Kept completely separate from SettingsRepository (Bingo's system_settings)
so the two games' runtime configuration can never collide or leak into
each other, and so the admin panel can show/save them as two clearly
separate groups.
"""
import time
from typing import Optional

from src.models.schemas import SlotsSettings, utcnow
from src.repositories.base import BaseRepository

_DOC_ID = "global"

_COLUMNS = (
    "id", "enabled", "admin_only_mode", "coin_bet_options", "default_coin_bet",
    "default_active_lines", "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent",
    "symbol_weights", "payouts", "updated_at",
)

# Same rationale as SettingsRepository's cache: this is read on every
# /api/slots/state poll and before every spin, but only ever written by an
# admin from the settings form - a short TTL cache avoids a DB round trip
# on every single spin without meaningfully delaying an admin's changes.
_CACHE_TTL_SECONDS = 5.0
_cached: Optional[SlotsSettings] = None
_cached_at: float = 0.0


class SlotsSettingsRepository(BaseRepository):
    table_name = "slots_settings"

    async def get(self) -> Optional[SlotsSettings]:
        row = await self._fetchrow("SELECT * FROM slots_settings WHERE id = $1", _DOC_ID)
        return SlotsSettings(**row) if row else None

    async def get_or_create(self) -> SlotsSettings:
        global _cached, _cached_at
        now = time.monotonic()
        if _cached is not None and (now - _cached_at) < _CACHE_TTL_SECONDS:
            return _cached

        existing = await self.get()
        if existing:
            _cached, _cached_at = existing, now
            return existing

        defaults = SlotsSettings(id=_DOC_ID)
        data = defaults.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"""
            INSERT INTO slots_settings ({columns}) VALUES ({placeholders})
            ON CONFLICT (id) DO NOTHING
            """,
            *(data[c] for c in _COLUMNS),
        )
        result = await self.get()
        _cached, _cached_at = result, now
        return result

    async def update(self, fields: dict) -> SlotsSettings:
        global _cached, _cached_at
        await self.get_or_create()  # ensure the row exists first
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("slots_settings", "id", _DOC_ID, fields)
        result = await self.get()
        _cached, _cached_at = result, time.monotonic()
        return result
