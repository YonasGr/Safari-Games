"""Firestore repository for admin users."""
from typing import List, Optional

from src.models.schemas import AdminUser
from src.repositories.base import BaseRepository


class AdminRepository(BaseRepository):
    collection_name = "admins"

    async def get_by_telegram_id(self, telegram_id: str) -> Optional[AdminUser]:
        doc = await self.collection.document(str(telegram_id)).get()
        if not doc.exists:
            return None
        return AdminUser(**doc.to_dict())

    async def create(self, admin: AdminUser) -> AdminUser:
        # Keyed by telegram_id directly so add/remove/lookup are O(1) and
        # a telegram_id can never accidentally be added twice.
        await self.collection.document(admin.telegram_id).set(admin.model_dump())
        return admin

    async def delete(self, telegram_id: str) -> None:
        await self.collection.document(str(telegram_id)).delete()

    async def list_all(self) -> List[AdminUser]:
        return [AdminUser(**d.to_dict()) async for d in self.collection.stream()]
