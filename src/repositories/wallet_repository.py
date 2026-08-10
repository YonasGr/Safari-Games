"""Postgres repository for player wallets."""
from typing import Optional

from src.models.schemas import Wallet, utcnow
from src.repositories.base import BaseRepository


class WalletRepository(BaseRepository):
    table_name = "wallets"

    async def get_by_player(self, player_id: str) -> Optional[Wallet]:
        row = await self._fetchrow("SELECT * FROM wallets WHERE player_id = $1", player_id)
        return Wallet(**row) if row else None

    async def create(self, wallet: Wallet) -> Wallet:
        data = wallet.model_dump()
        await self._execute(
            """
            INSERT INTO wallets
                (id, player_id, balance, won_balance, bonus_balance,
                 lifetime_deposited, free_credit_granted, created_at, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (player_id) DO NOTHING
            """,
            data["id"], data["player_id"], data["balance"], data["won_balance"],
            data["bonus_balance"], data["lifetime_deposited"], data["free_credit_granted"],
            data["created_at"], data["updated_at"],
        )
        return wallet

    async def update(self, player_id: str, fields: dict) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("wallets", "player_id", player_id, fields)

    async def atomic_debit_real(self, player_id: str, amount: int) -> Optional[Wallet]:
        """Atomically debits `amount` from `balance` and preserves `won_balance`.
        Returns the updated Wallet, or None if `balance < amount` (insufficient funds).
        PostgreSQL's single-statement row lock guarantees atomic execution even under high concurrency."""
        query = """
            UPDATE wallets
            SET balance = balance - $2,
                won_balance = LEAST(won_balance, balance - $2),
                updated_at = $3
            WHERE player_id = $1 AND balance >= $2
            RETURNING *;
        """
        row = await self._fetchrow(query, player_id, amount, utcnow())
        return Wallet(**row) if row else None
