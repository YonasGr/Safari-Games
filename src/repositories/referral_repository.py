"""Firestore repository for referral records (the "who invited who" audit trail)."""
from typing import List, Optional

from google.cloud.firestore import Query

from src.models.schemas import Referral, utcnow
from src.repositories.base import BaseRepository


class ReferralRepository(BaseRepository):
    collection_name = "referrals"

    async def create(self, referral: Referral) -> Referral:
        await self.collection.document(referral.id).set(referral.model_dump())
        return referral

    async def update(self, referral_id: str, fields: dict) -> None:
        await self.collection.document(referral_id).update(fields)

    async def get_by_referred_id(self, referred_id: str) -> Optional[Referral]:
        """A player can only ever be referred once - this is how we check
        "has this player already triggered a referral relationship?"."""
        query = self.collection.where("referred_id", "==", referred_id).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return Referral(**docs[0].to_dict())

    async def list_by_referrer(self, referrer_id: str) -> List[Referral]:
        query = self.collection.where("referrer_id", "==", referrer_id)
        return [Referral(**d.to_dict()) async for d in query.stream()]

    async def list_all(self, limit: int = 500) -> List[Referral]:
        """Most recent referrals first - powers the admin panel's
        "who invited who" view."""
        query = self.collection.order_by("created_at", direction=Query.DESCENDING).limit(limit)
        return [Referral(**d.to_dict()) async for d in query.stream()]
