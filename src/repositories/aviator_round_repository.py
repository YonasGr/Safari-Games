"""Postgres repository for aviator_rounds - the provably-fair round audit
trail (commit hash before the round runs, seed revealed after it
crashes) plus the multiplier-history strip the UI shows."""
from typing import List, Optional

from src.models.schemas import AviatorRound
from src.repositories.base import BaseRepository

_INSERT_COLUMNS = (
    "id", "server_seed_hash", "server_seed", "house_edge_percent",
    "growth_rate", "crash_point", "status", "started_at", "crashed_at",
    "created_at",
)


class AviatorRoundRepository(BaseRepository):
    table_name = "aviator_rounds"

    async def create(self, round_: AviatorRound) -> AviatorRound:
        data = round_.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_INSERT_COLUMNS)))
        columns = ", ".join(_INSERT_COLUMNS)
        await self._execute(
            f"INSERT INTO aviator_rounds ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _INSERT_COLUMNS),
        )
        return await self.get(round_.id)

    async def get(self, round_id: str) -> Optional[AviatorRound]:
        row = await self._fetchrow("SELECT * FROM aviator_rounds WHERE id = $1", round_id)
        return AviatorRound(**row) if row else None

    async def update(self, round_id: str, fields: dict) -> Optional[AviatorRound]:
        await self._update_fields("aviator_rounds", "id", round_id, fields)
        return await self.get(round_id)

    async def list_recent(self, limit: int = 20) -> List[AviatorRound]:
        """Most recent crashed rounds, newest first - powers the
        multiplier-history strip in the client UI."""
        rows = await self._fetch(
            """
            SELECT * FROM aviator_rounds
            WHERE status = 'crashed'
            ORDER BY created_at DESC
            LIMIT $1
            """,
            limit,
        )
        return [AviatorRound(**r) for r in rows]
