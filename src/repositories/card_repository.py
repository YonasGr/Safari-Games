"""Firestore repository for bingo cards."""
import logging
from typing import Any, List, Optional

from pydantic import ValidationError

from src.models.schemas import Card
from src.repositories.base import BaseRepository

logger = logging.getLogger(__name__)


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

    @classmethod
    def _parse(cls, doc_id: str, data: dict) -> Optional[Card]:
        """Builds a Card from a Firestore document, tolerating legacy/
        malformed records (e.g. missing a field added by a later schema
        change) by skipping and logging instead of raising. One bad
        leftover document must never be able to take down the whole live
        session for every player - it just gets treated as if it doesn't
        exist."""
        try:
            data = dict(data)
            data["grid"] = cls._decode_grid(data.get("grid", []))
            return Card(**data)
        except ValidationError:
            logger.warning("Skipping malformed card document %s", doc_id, exc_info=True)
            return None

    async def get(self, card_id: str) -> Optional[Card]:
        doc = await self.collection.document(card_id).get()
        if not doc.exists:
            return None
        return self._parse(doc.id, doc.to_dict())

    async def create(self, card: Card) -> Card:
        payload = card.model_dump()
        payload["grid"] = self._encode_grid(payload["grid"])
        await self.collection.document(card.id).set(payload)
        return card

    async def list_by_room(self, room_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id)
        cards: list[Card] = []
        async for d in query.stream():
            card = self._parse(d.id, d.to_dict())
            if card:
                cards.append(card)
        return cards

    async def list_by_room_and_owner(self, room_id: str, owner_id: str) -> List[Card]:
        query = self.collection.where("room_id", "==", room_id).where("owner_id", "==", owner_id)
        cards: list[Card] = []
        async for d in query.stream():
            card = self._parse(d.id, d.to_dict())
            if card:
                cards.append(card)
        return cards

    async def update_grid(self, card_id: str, grid: list) -> None:
        await self.collection.document(card_id).update({"grid": self._encode_grid(grid)})

    async def update(self, card_id: str, fields: dict) -> None:
        await self.collection.document(card_id).update(fields)

    async def delete(self, card_id: str) -> None:
        """Used when a reserved cartela can't be charged at round start
        (e.g. the player's balance changed in the meantime) - the card and
        its cartela reservation are dropped so the round can proceed with
        whoever else joined."""
        await self.collection.document(card_id).delete()
