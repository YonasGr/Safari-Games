"""Firestore repository for LinkCode documents - the short-lived codes
that link a web-only session to a real, verified Telegram account."""
from typing import Optional

from src.models.schemas import LinkCode
from src.repositories.base import BaseRepository


class LinkCodeRepository(BaseRepository):
    collection_name = "link_codes"

    async def create(self, link_code: LinkCode) -> LinkCode:
        await self.collection.document(link_code.id).set(link_code.model_dump())
        return link_code

    async def get(self, link_code_id: str) -> Optional[LinkCode]:
        doc = await self.collection.document(link_code_id).get()
        if not doc.exists:
            return None
        return LinkCode(**doc.to_dict())

    async def get_by_code(self, code: str) -> Optional[LinkCode]:
        query = self.collection.where("code", "==", code).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return LinkCode(**docs[0].to_dict())

    async def update(self, link_code_id: str, fields: dict) -> None:
        await self.collection.document(link_code_id).update(fields)
