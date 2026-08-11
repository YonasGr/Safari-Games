"""Postgres repository for the singleton keno_settings row.

Kept completely separate from SettingsRepository (Bingo) and
SlotsSettingsRepository (Fruit Slots) so all three games' runtime
configuration can never collide, exactly mirroring
SlotsSettingsRepository's own rationale.
"""
import time
from typing import Optional

from src.models.schemas import KenoSettings, utcnow
from src.repositories.base import BaseRepository

_DOC_ID = "global"

_COLUMNS = (
    "id", "enabled", "admin_only_mode", "bet_options", "default_bet",
    "bet_window_seconds", "draw_interval_seconds", "result_pause_seconds",
    "max_payout_per_ticket", "max_tickets_per_player",
    "stop_loss_enabled", "daily_loss_limit",
    "deposit_bonus_enabled", "deposit_bonus_percent", "payouts", "updated_at",
)

# Same rationale as SlotsSettingsRepository's cache: read on every
# /api/keno/state poll (every player's client polls ~1x/sec) and before
# every ticket purchase, but only ever written by an admin - a short TTL
# cache avoids a DB round trip on every single poll.
_CACHE_TTL_SECONDS = 5.0
_cached: Optional[KenoSettings] = None
_cached_at: float = 0.0


class KenoSettingsRepository(BaseRepository):
    table_name = "keno_settings"

    async def get(self) -> Optional[KenoSettings]:
        row = await self._fetchrow("SELECT * FROM keno_settings WHERE id = $1", _DOC_ID)
        return KenoSettings(**row) if row else None

    async def get_or_create(self) -> KenoSettings:
        global _cached, _cached_at
        now = time.monotonic()
        if _cached is not None and (now - _cached_at) < _CACHE_TTL_SECONDS:
            return _cached

        existing = await self.get()
        if existing:
            _cached, _cached_at = existing, now
            return existing

        defaults = KenoSettings(id=_DOC_ID)
        data = defaults.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"""
            INSERT INTO keno_settings ({columns}) VALUES ({placeholders})
            ON CONFLICT (id) DO NOTHING
            """,
            *(data[c] for c in _COLUMNS),
        )
        result = await self.get()
        _cached, _cached_at = result, now
        return result

    async def update(self, fields: dict) -> KenoSettings:
        global _cached, _cached_at
        await self.get_or_create()  # ensure the row exists first
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("keno_settings", "id", _DOC_ID, fields)
        result = await self.get()
        _cached, _cached_at = result, time.monotonic()
        return result
