"""Postgres repository for bingo claims (win verification records)."""
from src.models.schemas import Claim
from src.repositories.base import BaseRepository


class ClaimRepository(BaseRepository):
    table_name = "claims"

    async def create(self, claim: Claim) -> Claim:
        data = claim.model_dump()
        await self._execute(
            """
            INSERT INTO claims
                (id, room_id, player_id, card_id, claimed_pattern, status,
                 verification_message, created_at, verified_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            data["id"], data["room_id"], data["player_id"], data["card_id"],
            data["claimed_pattern"], data["status"], data["verification_message"],
            data["created_at"], data["verified_at"],
        )
        return claim
