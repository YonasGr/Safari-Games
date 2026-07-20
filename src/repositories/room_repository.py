"""Postgres repository for game rooms."""
from typing import Any, Dict, List, Optional

from src.models.schemas import GameRoom, utcnow
from src.repositories.base import BaseRepository

_COLUMNS = (
    "id", "host_id", "variant", "number_range_min", "number_range_max",
    "cards_per_player", "pattern", "state", "called_numbers", "draw_pool",
    "winners", "end_reason", "pending_winner", "advanced", "draw_interval",
    "auto_draw", "stake_amount", "prize_pool", "taken_cartelas",
    "min_players_to_start", "countdown_seconds", "cartela_min", "cartela_max",
    "countdown_started_at", "created_at", "updated_at",
)


class RoomRepository(BaseRepository):
    table_name = "game_rooms"

    async def get(self, room_id: str) -> Optional[GameRoom]:
        row = await self._fetchrow("SELECT * FROM game_rooms WHERE id = $1", room_id)
        return GameRoom(**row) if row else None

    async def create(self, room: GameRoom) -> GameRoom:
        data = room.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"INSERT INTO game_rooms ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _COLUMNS),
        )
        return room

    async def update(self, room_id: str, fields: Dict[str, Any]) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("game_rooms", "id", room_id, fields)

    async def get_latest(self) -> Optional[GameRoom]:
        """The most recently created global session, if any. Used to check
        whether a live round is already in progress before starting a new
        one - only one may be active (state waiting/running) at a time."""
        row = await self._fetchrow(
            "SELECT * FROM game_rooms ORDER BY created_at DESC LIMIT 1"
        )
        return GameRoom(**row) if row else None

    async def list_recent(self, limit: int = 50) -> List[GameRoom]:
        """Most recent rounds (any state) - powers the admin panel's Games
        tab (who won, which cartela, how much)."""
        rows = await self._fetch(
            "SELECT * FROM game_rooms ORDER BY created_at DESC LIMIT $1", limit
        )
        return [GameRoom(**r) for r in rows]
