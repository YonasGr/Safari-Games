"""Postgres repository for the Keno-only bonus balance (keno_wallets).
Deliberately a separate table/repository from WalletRepository (real
balance) AND SlotsWalletRepository (Fruit Slots' own bonus) - see the
migration's header comment for why this bonus ledger must never merge
with either."""
from typing import Optional

from src.models.schemas import KenoWallet, utcnow
from src.repositories.base import BaseRepository


class KenoWalletRepository(BaseRepository):
    table_name = "keno_wallets"

    async def get_by_player(self, player_id: str) -> Optional[KenoWallet]:
        row = await self._fetchrow("SELECT * FROM keno_wallets WHERE player_id = $1", player_id)
        return KenoWallet(**row) if row else None

    async def create(self, wallet: KenoWallet) -> KenoWallet:
        data = wallet.model_dump()
        await self._execute(
            """
            INSERT INTO keno_wallets
                (id, player_id, bonus_balance, lifetime_bonus_granted, created_at, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (player_id) DO NOTHING
            """,
            data["id"], data["player_id"], data["bonus_balance"],
            data["lifetime_bonus_granted"], data["created_at"], data["updated_at"],
        )
        return wallet

    async def update(self, player_id: str, fields: dict) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self._update_fields("keno_wallets", "player_id", player_id, fields)

    async def total_bonus_balance(self) -> int:
        """Sum of every player's Keno bonus balance - the "outstanding
        bonus liability" figure for the admin Economy tab."""
        row = await self._fetchrow("SELECT COALESCE(SUM(bonus_balance), 0) AS total FROM keno_wallets")
        return int(row["total"]) if row else 0
