"""Firestore repository for admin-managed payment methods."""
from typing import List, Optional

from src.models.schemas import PaymentMethod, utcnow
from src.repositories.base import BaseRepository


class PaymentMethodRepository(BaseRepository):
    collection_name = "payment_methods"

    async def get(self, method_id: str) -> Optional[PaymentMethod]:
        doc = await self.collection.document(method_id).get()
        if not doc.exists:
            return None
        return PaymentMethod(**doc.to_dict())

    async def get_by_key(self, key: str) -> Optional[PaymentMethod]:
        query = self.collection.where("key", "==", key).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return PaymentMethod(**docs[0].to_dict())

    async def create(self, method: PaymentMethod) -> PaymentMethod:
        await self.collection.document(method.id).set(method.model_dump())
        return method

    async def update(self, method_id: str, fields: dict) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self.collection.document(method_id).update(fields)

    async def delete(self, method_id: str) -> None:
        await self.collection.document(method_id).delete()

    async def list_all(self) -> List[PaymentMethod]:
        methods = [PaymentMethod(**d.to_dict()) async for d in self.collection.stream()]
        methods.sort(key=lambda m: m.display_order)
        return methods

    async def list_active(self) -> List[PaymentMethod]:
        return [m for m in await self.list_all() if m.active]
