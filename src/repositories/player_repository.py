"""Firestore repository for players."""
from typing import List, Optional

from google.cloud.firestore import Query

from src.models.schemas import Player, utcnow
from src.repositories.base import BaseRepository


class PlayerRepository(BaseRepository):
    collection_name = "players"

    async def get_by_id(self, player_id: str) -> Optional[Player]:
        doc = await self.collection.document(player_id).get()
        if not doc.exists:
            return None
        return Player(**doc.to_dict())

    async def get_by_telegram_id(self, telegram_id: str) -> Optional[Player]:
        query = self.collection.where("telegram_id", "==", telegram_id).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return Player(**docs[0].to_dict())

    async def list_all(self, limit: int = 100) -> List[Player]:
        """Most-recently-registered players first - powers the admin
        panel's Users tab."""
        query = self.collection.order_by("created_at", direction=Query.DESCENDING).limit(limit)
        return [Player(**d.to_dict()) async for d in query.stream()]

    async def count(self) -> int:
        try:
            agg = await self.collection.count().get()
            # google-cloud-firestore's aggregation query returns a nested
            # list of AggregationResult objects.
            return int(agg[0][0].value)
        except Exception:  # noqa: BLE001
            # Older firestore client versions (or any other hiccup) - fall
            # back to a plain count. Fine for admin-dashboard purposes.
            return len(await self.list_all(limit=10_000))

    async def create(self, telegram_id: str, display_name: str, avatar_url: Optional[str] = None, referred_by: Optional[str] = None) -> Player:
        # IMPORTANT: id is deterministic (`tg_<telegram_id>`), NOT a random
        # uuid. The Mini App computes this exact same id client-side
        # (`tg_${user.id}`) from Telegram's WebApp initData, so the bot's
        # registration/top-up flow and the Mini App's wallet/game calls
        # always resolve to the same player + wallet document.
        player = Player(
            id=f"tg_{telegram_id}",
            telegram_id=telegram_id,
            display_name=display_name,
            avatar_url=avatar_url,
            referred_by=referred_by,
        )
        await self.collection.document(player.id).set(player.model_dump())
        return player

    async def get_or_create(self, telegram_id: str, display_name: str, avatar_url: Optional[str] = None, referred_by: Optional[str] = None) -> Player:
        existing = await self.get_by_telegram_id(telegram_id)
        if existing:
            return existing
        return await self.create(telegram_id, display_name, avatar_url, referred_by)

    async def list_referrals(self) -> List[Player]:
        """Fetch all players who were referred by someone."""
        query = self.collection.where("referred_by", ">=", "0")
        return [Player(**d.to_dict()) async for d in query.stream() if d.to_dict().get("referred_by")]

    async def touch(self, player_id: str) -> None:
        await self.collection.document(player_id).update({"updated_at": utcnow()})

    async def update(self, player_id: str, fields: dict) -> None:
        fields = {**fields, "updated_at": utcnow()}
        await self.collection.document(player_id).update(fields)

    async def set_contact(self, player_id: str, phone_number: str) -> None:
        await self.update(
            player_id, {"phone_number": phone_number, "registration_state": "pending_name"}
        )

    async def set_payment_name(self, player_id: str, payment_name: str) -> None:
        await self.update(
            player_id, {"payment_name": payment_name, "registration_state": "complete"}
        )

    async def set_withdrawal_account(self, player_id: str, method_key: str, address: str) -> None:
        player = await self.get_by_id(player_id)
        accounts = dict(player.withdrawal_accounts) if player else {}
        accounts[method_key] = address
        await self.update(player_id, {"withdrawal_accounts": accounts})

    async def set_auto_bingo(self, player_id: str, enabled: bool) -> None:
        await self.update(player_id, {"auto_bingo_enabled": enabled})
