"""Firestore repository for bingo cards."""
from typing import List, Optional

from src.models.schemas import Card
from src.repositories.base import BaseRepository


class CardRepository(BaseRepository):
    collection_name = "cards"

    async def get(self, card_id: str) -> Optional[Card]:
        doc = await self.collection.document(card_id).get()
        if not doc.exists:
            return None
        return Card(**doc.to_dict())

    async def create(self, card: Card) -> Card:
        await self.collection.document(card.id).set(card.model_dump())
        return card

    async def list_by_room(self, room_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id)
        return [Card(**d.to_dict()) async for d in query.stream()]

    async def list_by_room_and_owner(self, room_id: str, owner_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id).where("owner_id", "==", owner_id)
        return [Card(**d.to_dict()) async for d in query.stream()]

    async def update_grid(self, card_id: str, grid: list) -> None:
        await self.collection.document(card_id).update({"grid": grid})
