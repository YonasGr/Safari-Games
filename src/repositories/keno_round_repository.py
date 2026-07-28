"""Postgres repository for keno_rounds.

The important method here is `claim_draw`: it's what makes "generate this
round's 20 numbers exactly once, no matter how many clients are polling
/api/keno/state at the exact same moment" race-safe WITHOUT any explicit
locking - a single `UPDATE ... WHERE drawn_numbers IS NULL` either affects
one row (this caller won the race and must now run settlement) or zero
rows (someone else already won it), and Postgres guarantees that only one
concurrent UPDATE with that WHERE clause can ever succeed.
"""
from typing import List, Optional

from src.models.schemas import KenoRound, utcnow
from src.repositories.base import BaseRepository


class KenoRoundRepository(BaseRepository):
    table_name = "keno_rounds"

    async def get(self, round_id: int) -> Optional[KenoRound]:
        row = await self._fetchrow("SELECT * FROM keno_rounds WHERE id = $1", round_id)
        return KenoRound(**row) if row else None

    async def get_or_create(self, round_id: int) -> KenoRound:
        existing = await self.get(round_id)
        if existing:
            return existing
        await self._execute(
            "INSERT INTO keno_rounds (id, created_at) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING",
            round_id, utcnow(),
        )
        return await self.get(round_id)

    async def claim_draw(self, round_id: int, drawn_numbers: List[int]) -> bool:
        """Attempts to be the one caller that sets this round's drawn
        numbers. Returns True if THIS call won the race (and must now run
        settlement for the round), False if another request already set
        it first."""
        result = await self._execute(
            """
            UPDATE keno_rounds SET drawn_numbers = $2, settled_at = $3
            WHERE id = $1 AND drawn_numbers IS NULL
            """,
            round_id, drawn_numbers, utcnow(),
        )
        # asyncpg's execute() returns a string like "UPDATE 1" or "UPDATE 0".
        return result.endswith(" 1")

    async def list_recent(self, limit: int = 20) -> List[KenoRound]:
        rows = await self._fetch(
            "SELECT * FROM keno_rounds WHERE drawn_numbers IS NOT NULL ORDER BY id DESC LIMIT $1",
            limit,
        )
        return [KenoRound(**r) for r in rows]
