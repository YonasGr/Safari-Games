"""Firestore repository for game rooms."""
from typing import Any, Dict, List, Optional

from google.cloud.firestore import Query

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

    async def get_latest(self) -> Optional[GameRoom]:
        """The most recently created global session, if any. Used to check
        whether a live round is already in progress before starting a new
        one - only one may be active (state waiting/running) at a time."""
        query = self.collection.order_by("created_at", direction=Query.DESCENDING).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return GameRoom(**docs[0].to_dict())

    async def list_recent(self, limit: int = 50) -> List[GameRoom]:
        """Most recent rounds (any state) - powers the admin panel's Games
        tab (who won, which cartela, how much)."""
        query = self.collection.order_by("created_at", direction=Query.DESCENDING).limit(limit)
        return [GameRoom(**d.to_dict()) async for d in query.stream()]
