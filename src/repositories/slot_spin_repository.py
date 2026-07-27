"""Postgres repository for slot_spins - Fruit Slots' game history / audit
trail, and the aggregate stats the admin dashboard and Economy tab show."""
from typing import List, Optional

from src.models.schemas import SlotSpin
from src.repositories.base import BaseRepository

_COLUMNS = (
    "id", "player_id", "coin_bet", "active_lines", "bet_amount", "funded_by",
    "grid", "win_lines", "payout_amount", "is_win", "real_balance_after",
    "bonus_balance_after", "created_at",
)


class SlotSpinRepository(BaseRepository):
    table_name = "slot_spins"

    async def create(self, spin: SlotSpin) -> SlotSpin:
        data = spin.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"INSERT INTO slot_spins ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _COLUMNS),
        )
        return spin

    async def list_recent(self, limit: int = 50, player_id: Optional[str] = None,
                           wins_only: bool = False) -> List[SlotSpin]:
        conditions = []
        args: list = []
        if player_id:
            args.append(player_id)
            conditions.append(f"player_id = ${len(args)}")
        if wins_only:
            conditions.append("is_win = TRUE")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        args.append(limit)
        rows = await self._fetch(
            f"SELECT * FROM slot_spins {where} ORDER BY created_at DESC LIMIT ${len(args)}",
            *args,
        )
        return [SlotSpin(**r) for r in rows]

    async def stats_summary(self) -> dict:
        """Lifetime totals for the admin Economy tab - same shape/spirit
        as TransactionRepository's economy_summary()."""
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS spin_count,
                COALESCE(SUM(bet_amount), 0) AS total_wagered,
                COALESCE(SUM(payout_amount), 0) AS total_paid_out,
                COUNT(*) FILTER (WHERE is_win) AS win_count,
                COUNT(DISTINCT player_id) AS unique_players
            FROM slot_spins
            """
        )
        return dict(row) if row else {
            "spin_count": 0, "total_wagered": 0, "total_paid_out": 0,
            "win_count": 0, "unique_players": 0,
        }

    async def stats_today(self) -> dict:
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS spin_count,
                COALESCE(SUM(bet_amount), 0) AS total_wagered,
                COALESCE(SUM(payout_amount), 0) AS total_paid_out
            FROM slot_spins
            WHERE created_at >= date_trunc('day', now())
            """
        )
        return dict(row) if row else {"spin_count": 0, "total_wagered": 0, "total_paid_out": 0}
