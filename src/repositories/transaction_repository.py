"""Firestore repository for wallet transactions (the audit ledger)."""
from typing import List, Optional

from src.models.schemas import Transaction, utcnow
from src.repositories.base import BaseRepository


class TransactionRepository(BaseRepository):
    collection_name = "transactions"

    async def get(self, transaction_id: str) -> Optional[Transaction]:
        doc = await self.collection.document(transaction_id).get()
        if not doc.exists:
            return None
        return Transaction(**doc.to_dict())

    async def create(self, transaction: Transaction) -> Transaction:
        await self.collection.document(transaction.id).set(transaction.model_dump())
        return transaction

    async def update(self, transaction_id: str, fields: dict) -> None:
        fields = {**fields, "resolved_at": fields.get("resolved_at", utcnow())}
        await self.collection.document(transaction_id).update(fields)

    async def list_pending_topups(self) -> List[Transaction]:
        query = self.collection.where("type", "==", "top_up_pending").where("status", "==", "pending")
        return [Transaction(**d.to_dict()) async for d in query.stream()]

    async def list_pending_withdrawals(self) -> List[Transaction]:
        query = self.collection.where("type", "==", "withdrawal_pending").where("status", "==", "pending")
        return [Transaction(**d.to_dict()) async for d in query.stream()]

    async def list_by_player(self, player_id: str, limit: int = 20) -> List[Transaction]:
        query = self.collection.where("player_id", "==", player_id).limit(limit)
        txns = [Transaction(**d.to_dict()) async for d in query.stream()]
        txns.sort(key=lambda t: t.created_at, reverse=True)
        return txns
