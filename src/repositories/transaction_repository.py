"""Postgres repository for wallet transactions (the audit ledger)."""
from typing import List, Optional

from src.models.schemas import Transaction
from src.repositories.base import BaseRepository

_COLUMNS = (
    "id", "player_id", "type", "amount", "balance_after", "status",
    "payment_method", "screenshot_file_id", "screenshot_url", "room_id",
    "admin_id", "note", "legal_name", "withdrawal_address",
    "notification_chat_id", "notification_message_id", "notification_is_photo",
    "created_at", "resolved_at",
)


class TransactionRepository(BaseRepository):
    table_name = "transactions"

    async def create(self, txn: Transaction) -> Transaction:
        data = txn.model_dump()
        placeholders = ", ".join(f"${i + 1}" for i in range(len(_COLUMNS)))
        columns = ", ".join(_COLUMNS)
        await self._execute(
            f"INSERT INTO transactions ({columns}) VALUES ({placeholders})",
            *(data[c] for c in _COLUMNS),
        )
        return txn

    async def get(self, transaction_id: str) -> Optional[Transaction]:
        row = await self._fetchrow("SELECT * FROM transactions WHERE id = $1", transaction_id)
        return Transaction(**row) if row else None

    async def update(self, transaction_id: str, fields: dict) -> None:
        await self._update_fields("transactions", "id", transaction_id, fields)

    async def set_notification_ref(
        self, transaction_id: str, chat_id: str, message_id: int, is_photo: bool
    ) -> None:
        await self.update(
            transaction_id,
            {
                "notification_chat_id": chat_id,
                "notification_message_id": message_id,
                "notification_is_photo": is_photo,
            },
        )

    async def list_pending_topups(self) -> List[Transaction]:
        rows = await self._fetch(
            "SELECT * FROM transactions WHERE type = 'top_up_pending' AND status = 'pending' "
            "ORDER BY created_at ASC"
        )
        return [Transaction(**r) for r in rows]

    async def list_pending_withdrawals(self) -> List[Transaction]:
        rows = await self._fetch(
            "SELECT * FROM transactions WHERE type = 'withdrawal_pending' AND status = 'pending' "
            "ORDER BY created_at ASC"
        )
        return [Transaction(**r) for r in rows]

    async def list_by_player(self, player_id: str, limit: int = 50) -> List[Transaction]:
        rows = await self._fetch(
            "SELECT * FROM transactions WHERE player_id = $1 ORDER BY created_at DESC LIMIT $2",
            player_id, limit,
        )
        return [Transaction(**r) for r in rows]
