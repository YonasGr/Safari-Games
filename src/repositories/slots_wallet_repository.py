"""Postgres repository for the Fruit Slots-only bonus balance
(slots_wallets). Deliberately a separate table/repository from
WalletRepository - see the migration's header comment for why this bonus
ledger must never merge with or read from Bingo's wallets.bonus_balance."""
from typing import Optional

from src.models.schemas import SlotsWallet, utcnow
from src.repositories.base import BaseRepository


class SlotsWalletRepository(BaseRepository):
    table_name = "slots_wallets"

    async def get_by_player(self, player_id: str) -> Optional[SlotsWallet]:
        row = await self._fetchrow("SELECT * FROM slots_wallets WHERE player_id = $1", player_id)
        return SlotsWallet(**row) if row else None

    async def create(self, wallet: SlotsWallet) -> SlotsWallet:
        data = wallet.model_dump()
        await self._execute(
            """
            INSERT INTO slots_wallets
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
        await self._update_fields("slots_wallets", "player_id", player_id, fields)

    async def total_bonus_balance(self) -> int:
        """Sum of every player's Fruit Slots bonus balance - the
        "outstanding bonus liability" figure for the admin Economy tab,
        kept separate from Bingo's own bonus-balance total."""
        row = await self._fetchrow("SELECT COALESCE(SUM(bonus_balance), 0) AS total FROM slots_wallets")
        return int(row["total"]) if row else 0
