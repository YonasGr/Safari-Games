"""Firestore repository for player wallets."""
from typing import Optional

from src.models.schemas import Wallet, utcnow
from src.repositories.base import BaseRepository


class WalletRepository(BaseRepository):
    collection_name = "wallets"

    async def get_by_player(self, player_id: str) -> Optional[Wallet]:
        doc = await self.collection.document(player_id).get()
        if not doc.exists:
            return None
        return Wallet(**doc.to_dict())

    async def create(self, wallet: Wallet) -> Wallet:
        # Keyed by player_id directly (1:1), so lookups don't need a query.
        await self.collection.document(wallet.player_id).set(wallet.model_dump())
        return wallet

    async def update(self, player_id: str, fields: dict) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self.collection.document(player_id).update(fields)
