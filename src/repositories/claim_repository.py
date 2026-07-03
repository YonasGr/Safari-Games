"""Firestore repository for bingo claims (win verification records)."""
from src.models.schemas import Claim
from src.repositories.base import BaseRepository


class ClaimRepository(BaseRepository):
    collection_name = "claims"

    async def create(self, claim: Claim) -> Claim:
        await self.collection.document(claim.id).set(claim.model_dump())
        return claim
