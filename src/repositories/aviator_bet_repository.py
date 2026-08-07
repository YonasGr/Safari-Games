"""Postgres repository for aviator_bets - one row per bet, the audit
trail / game history equivalent of slot_spins / keno_tickets."""
from typing import List, Optional

from src.models.schemas import AviatorBet
from src.repositories.base import BaseRepository

_INSERT_COLUMNS = (
    "id", "round_id", "player_id", "stake", "bet_slot", "funded_by", "auto_cashout_at",
    "cashed_out_at", "payout", "status", "created_at", "settled_at",
)


class AviatorBetRepository(BaseRepository):
    table_name = "aviator_bets"

    async def create(self, bet: AviatorBet) -> AviatorBet:
        data = bet.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_INSERT_COLUMNS)))
        columns = ", ".join(_INSERT_COLUMNS)
        await self._execute(
            f"INSERT INTO aviator_bets ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _INSERT_COLUMNS),
        )
        return bet

    async def get(self, bet_id: str) -> Optional[AviatorBet]:
        row = await self._fetchrow("SELECT * FROM aviator_bets WHERE id = $1", bet_id)
        return AviatorBet(**row) if row else None

    async def get_pending_for_player(self, round_id: str, player_id: str, bet_slot: int = 1) -> Optional[AviatorBet]:
        """The unique-index-enforced pending bet for player and bet_slot."""
        row = await self._fetchrow(
            """
            SELECT * FROM aviator_bets
            WHERE round_id = $1 AND player_id = $2 AND bet_slot = $3 AND status = 'pending'
            """,
            round_id, player_id, bet_slot,
        )
        return AviatorBet(**row) if row else None

    async def list_pending_for_player(self, round_id: str, player_id: str) -> List[AviatorBet]:
        """All pending bets (up to 2) for a player in the current round."""
        rows = await self._fetch(
            """
            SELECT * FROM aviator_bets
            WHERE round_id = $1 AND player_id = $2 AND status = 'pending'
            ORDER BY bet_slot ASC
            """,
            round_id, player_id,
        )
        return [AviatorBet(**r) for r in rows]

    async def list_for_round(self, round_id: str) -> List[AviatorBet]:
        rows = await self._fetch(
            "SELECT * FROM aviator_bets WHERE round_id = $1 ORDER BY created_at", round_id,
        )
        return [AviatorBet(**r) for r in rows]

    async def list_pending_for_round(self, round_id: str) -> List[AviatorBet]:
        rows = await self._fetch(
            "SELECT * FROM aviator_bets WHERE round_id = $1 AND status = 'pending'", round_id,
        )
        return [AviatorBet(**r) for r in rows]

    async def update(self, bet_id: str, fields: dict) -> Optional[AviatorBet]:
        await self._update_fields("aviator_bets", "id", bet_id, fields)
        return await self.get(bet_id)

    async def list_recent_for_player(self, player_id: str, limit: int = 50) -> List[AviatorBet]:
        rows = await self._fetch(
            """
            SELECT * FROM aviator_bets WHERE player_id = $1
            ORDER BY created_at DESC LIMIT $2
            """,
            player_id, limit,
        )
        return [AviatorBet(**r) for r in rows]

    async def stats_summary(self) -> dict:
        """Lifetime totals for the admin Economy tab - same shape as
        SlotSpinRepository.stats_summary()."""
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS bet_count,
                COALESCE(SUM(stake), 0) AS total_wagered,
                COALESCE(SUM(payout), 0) AS total_paid_out,
                COUNT(*) FILTER (WHERE status = 'won') AS win_count,
                COUNT(DISTINCT player_id) AS unique_players
            FROM aviator_bets
            """
        )
        return dict(row) if row else {
            "bet_count": 0, "total_wagered": 0, "total_paid_out": 0,
            "win_count": 0, "unique_players": 0,
        }

    async def stats_today(self) -> dict:
        """Today's totals for the admin Economy tab."""
        row = await self._fetchrow(
            """
            SELECT
                COUNT(*) AS bet_count,
                COALESCE(SUM(stake), 0) AS total_wagered,
                COALESCE(SUM(payout), 0) AS total_paid_out,
                COUNT(*) FILTER (WHERE status = 'won') AS win_count,
                COUNT(DISTINCT player_id) AS unique_players
            FROM aviator_bets
            WHERE created_at >= CURRENT_DATE
            """
        )
        return dict(row) if row else {
            "bet_count": 0, "total_wagered": 0, "total_paid_out": 0,
            "win_count": 0, "unique_players": 0,
        }

    async def list_recent(self, limit: int = 50, wins_only: bool = False) -> List[AviatorBet]:
        """Recent bets for the admin Game History tab."""
        where = "WHERE status = 'won'" if wins_only else ""
        rows = await self._fetch(
            f"SELECT * FROM aviator_bets {where} ORDER BY created_at DESC LIMIT $1",
            limit,
        )
        return [AviatorBet(**r) for r in rows]

    async def list_top_wins(self, limit: int = 30) -> List[AviatorBet]:
        """Highest winning multipliers/payouts for the Top Wins leaderboard tab."""
        rows = await self._fetch(
            """
            SELECT * FROM aviator_bets
            WHERE status = 'won' AND cashed_out_at IS NOT NULL
            ORDER BY cashed_out_at DESC, payout DESC
            LIMIT $1
            """,
            limit,
        )
        return [AviatorBet(**r) for r in rows]

