"""Firestore repository for bingo cards."""
from typing import Any, List, Optional

from src.models.schemas import Card
from src.repositories.base import BaseRepository


class CardRepository(BaseRepository):
    collection_name = "cards"

    @staticmethod
    def _encode_grid(grid: list) -> list[dict[str, Any]]:
        """Firestore doesn't allow arrays that directly contain arrays."""
        return [{"cells": row} for row in grid]

    @staticmethod
    def _decode_grid(grid: list) -> list:
        # Backward-compatible: accept both legacy 2D list and encoded shape.
        if not grid:
            return grid
        if all(isinstance(row, dict) and "cells" in row for row in grid):
            return [row.get("cells", []) for row in grid]
        return grid

    async def get(self, card_id: str) -> Optional[Card]:
        doc = await self.collection.document(card_id).get()
        if not doc.exists:
            return None
        data = doc.to_dict()
        data["grid"] = self._decode_grid(data.get("grid", []))
        return Card(**data)

    async def create(self, card: Card) -> Card:
        payload = card.model_dump()
        payload["grid"] = self._encode_grid(payload["grid"])
        await self.collection.document(card.id).set(payload)
        return card

    async def list_by_room(self, room_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id)
        cards: list[Card] = []
        async for d in query.stream():
            data = d.to_dict()
            data["grid"] = self._decode_grid(data.get("grid", []))
            cards.append(Card(**data))
        return cards

    async def list_by_room_and_owner(self, room_id: str, owner_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id).where("owner_id", "==", owner_id)
        cards: list[Card] = []
        async for d in query.stream():
            data = d.to_dict()
            data["grid"] = self._decode_grid(data.get("grid", []))
            cards.append(Card(**data))
        return cards

    async def update_grid(self, card_id: str, grid: list) -> None:
        await self.collection.document(card_id).update({"grid": self._encode_grid(grid)})
