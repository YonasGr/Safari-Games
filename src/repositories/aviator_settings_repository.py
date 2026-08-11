"""Postgres repository for the singleton aviator_settings row.

Kept completely separate from Bingo/Slots/Keno settings so this game's
runtime configuration (house edge, growth rate, bet limits) can never
collide with theirs, and so the admin panel can show/save it as its own
group - same shape as SlotsSettingsRepository.
"""
import time
from typing import Optional

from src.models.schemas import AviatorSettings, utcnow
from src.repositories.base import BaseRepository

_DOC_ID = "global"

_COLUMNS = (
    "id", "enabled", "admin_only_mode", "min_bet", "max_bet",
    "house_edge_percent", "betting_window_seconds", "growth_rate",
    "max_multiplier_cap", "crashed_pause_seconds",
    "stop_loss_enabled", "daily_loss_limit", "updated_at",
)

# Read on every /api/aviator/state poll and before every bet - a short
# TTL cache avoids a DB round trip per request without meaningfully
# delaying an admin's changes. Same rationale as SlotsSettingsRepository.
_CACHE_TTL_SECONDS = 5.0
_cached: Optional[AviatorSettings] = None
_cached_at: float = 0.0


class AviatorSettingsRepository(BaseRepository):
    table_name = "aviator_settings"

    async def get(self) -> Optional[AviatorSettings]:
        row = await self._fetchrow("SELECT * FROM aviator_settings WHERE id = $1", _DOC_ID)
        return AviatorSettings(**row) if row else None

    async def get_or_create(self) -> AviatorSettings:
        global _cached, _cached_at
        now = time.monotonic()
        if _cached is not None and (now - _cached_at) < _CACHE_TTL_SECONDS:
            return _cached

        existing = await self.get()
        if existing:
            _cached, _cached_at = existing, now
            return existing

        defaults = AviatorSettings(id=_DOC_ID)
        data = defaults.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"""
            INSERT INTO aviator_settings ({columns}) VALUES ({placeholders})
            ON CONFLICT (id) DO NOTHING
            """,
            *(data[c] for c in _COLUMNS),
        )
        result = await self.get()
        _cached, _cached_at = result, now
        return result

    async def update(self, fields: dict) -> AviatorSettings:
        global _cached, _cached_at
        await self.get_or_create()  # ensure the row exists first
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("aviator_settings", "id", _DOC_ID, fields)
        result = await self.get()
        _cached, _cached_at = result, time.monotonic()
        return result
