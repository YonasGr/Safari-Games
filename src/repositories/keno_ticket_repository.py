"""Postgres repository for keno_tickets - Keno Master's game history /
audit trail, and the aggregate stats the admin dashboard and Economy tab
show. Mirrors SlotSpinRepository's shape."""
from typing import List, Optional

from src.models.schemas import KenoTicket
from src.repositories.base import BaseRepository

_COLUMNS = (
    "id", "round_id", "player_id", "picks", "bet_amount", "funded_by",
    "hits", "payout_amount", "is_win", "settled",
    "real_balance_after", "bonus_balance_after", "created_at",
)


class KenoTicketRepository(BaseRepository):
    table_name = "keno_tickets"

    async def create(self, ticket: KenoTicket) -> KenoTicket:
        data = ticket.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"INSERT INTO keno_tickets ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _COLUMNS),
        )
        return ticket

    async def list_unsettled_for_round(self, round_id: int) -> List[KenoTicket]:
        rows = await self._fetch(
            "SELECT * FROM keno_tickets WHERE round_id = $1 AND NOT settled",
            round_id,
        )
        return [KenoTicket(**r) for r in rows]

    async def mark_settled(
        self, ticket_id: str, hits: int, payout_amount: int, is_win: bool,
        real_balance_after: int, bonus_balance_after: int,
    ) -> None:
        await self._update_fields(
            "keno_tickets", "id", ticket_id,
            {
                "hits": hits, "payout_amount": payout_amount, "is_win": is_win,
                "settled": True, "real_balance_after": real_balance_after,
                "bonus_balance_after": bonus_balance_after,
            },
        )

    async def list_recent(self, limit: int = 50, player_id: Optional[str] = None,
                           wins_only: bool = False) -> List[KenoTicket]:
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
            f"SELECT * FROM keno_tickets {where} ORDER BY created_at DESC LIMIT ${len(args)}",
            *args,
        )
        return [KenoTicket(**r) for r in rows]

    async def list_for_round(self, round_id: int) -> List[KenoTicket]:
        rows = await self._fetch(
            "SELECT * FROM keno_tickets WHERE round_id = $1 ORDER BY created_at ASC",
            round_id,
        )
        return [KenoTicket(**r) for r in rows]

    async def list_for_round_and_player(self, round_id: int, player_id: str) -> List[KenoTicket]:
        rows = await self._fetch(
            "SELECT * FROM keno_tickets WHERE round_id = $1 AND player_id = $2 ORDER BY created_at ASC",
            round_id, player_id,
        )
        return [KenoTicket(**r) for r in rows]

    async def stats_summary(self) -> dict:
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS ticket_count,
                COALESCE(SUM(bet_amount), 0) AS total_wagered,
                COALESCE(SUM(payout_amount), 0) AS total_paid_out,
                COUNT(*) FILTER (WHERE is_win) AS win_count,
                COUNT(DISTINCT player_id) AS unique_players
            FROM keno_tickets
            """
        )
        return dict(row) if row else {
            "ticket_count": 0, "total_wagered": 0, "total_paid_out": 0,
            "win_count": 0, "unique_players": 0,
        }

    async def stats_today(self) -> dict:
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS ticket_count,
                COALESCE(SUM(bet_amount), 0) AS total_wagered,
                COALESCE(SUM(payout_amount), 0) AS total_paid_out
            FROM keno_tickets
            WHERE created_at >= date_trunc('day', now())
            """
        )
        return dict(row) if row else {"ticket_count": 0, "total_wagered": 0, "total_paid_out": 0}
