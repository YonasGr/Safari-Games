"""Firestore repository for game rooms."""
from typing import Any, Dict, Optional

from src.models.schemas import GameRoom, utcnow
from src.repositories.base import BaseRepository


class RoomRepository(BaseRepository):
    collection_name = "game_rooms"

    async def get(self, room_id: str) -> Optional[GameRoom]:
        doc = await self.collection.document(room_id).get()
        if not doc.exists:
            return None
        return GameRoom(**doc.to_dict())

    async def create(self, room: GameRoom) -> GameRoom:
        await self.collection.document(room.id).set(room.model_dump())
        return room

    async def update(self, room_id: str, fields: Dict[str, Any]) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self.collection.document(room_id).update(fields)
