"""Postgres repository for bot_players table."""
from typing import List, Optional
from src.models.schemas import BotPlayer, Player, Wallet, new_id
from src.repositories.base import BaseRepository
from src.repositories.player_repository import PlayerRepository
from src.repositories.wallet_repository import WalletRepository

ETHIOPIAN_NAMES = [
    "Abebe Bikila", "Almaz Ayana", "Dawit Tsige", "Tigist Assefa", "Bekele Tessema",
    "Haile Gebrselassie", "Derartu Tulu", "Kenenisa Bekele", "Birtukan Mideksa", "Solomon Lemma",
    "Mulugeta Tesfaye", "Yonas Girma", "Meron Berhane", "Meseret Defar", "Fikru Teferra",
    "Genzebe Dibaba", "Getachew Reda", "Selamawit Gebru", "Eden Worku", "Lomi Tadese",
    "Aster Aweke", "Tewodros Kassahun", "Tilahun Gessesse", "Mahmoud Ahmed", "Alemayehu Eshete",
    "Bizunesh Bekele", "Neway Debebe", "Ephrem Tamiru", "Hirut Bekele", "Gosaye Tesfaye",
    "Kuku Sebsebe", "Hamelmal Abate", "Kiros Alemayehu", "Mulatu Astatke", "Gigi Shibabaw",
    "Zeritu Kebede", "Betty G", "Rophnan Nuri", "Yohannes Tikabo", "Henok Mehari",
    "Hanan Tarik", "Fryat Yemane", "Amleset Muchie", "Rutha Mengisteab", "Helen Bedelu",
    "Martha Goitom", "Netsanet Workneh", "Feven Kahsay", "Tsion Tsegaye", "Rahel Getu",
]


class BotRepository(BaseRepository):
    table_name = "bot_players"

    async def list_bots(self, active_only: bool = True) -> List[BotPlayer]:
        query = "SELECT * FROM bot_players"
        if active_only:
            query += " WHERE is_active = TRUE"
        query += " ORDER BY created_at ASC"
        rows = await self._fetch(query)
        return [BotPlayer(**r) for r in rows]

    async def get_by_player_id(self, player_id: str) -> Optional[BotPlayer]:
        row = await self._fetchrow("SELECT * FROM bot_players WHERE player_id = $1", player_id)
        return BotPlayer(**row) if row else None

    async def ensure_bots_seeded(self, count: int = 50) -> List[BotPlayer]:
        """Ensure `count` bot players are registered in bot_players, players, and pre-funded in wallets."""
        existing = await self.list_bots(active_only=False)
        if len(existing) >= count:
            return existing[:count]

        player_repo = PlayerRepository()
        wallet_repo = WalletRepository()

        bots: List[BotPlayer] = list(existing)
        needed = count - len(existing)

        for i in range(needed):
            idx = len(bots) + 1
            player_id = f"bot_player_{idx}"
            display_name = ETHIOPIAN_NAMES[(idx - 1) % len(ETHIOPIAN_NAMES)]

            # 1. Ensure Player record
            existing_p = await player_repo.get_by_id(player_id)
            if not existing_p:
                p = Player(
                    id=player_id,
                    telegram_id=f"bot_tg_{idx}",
                    display_name=display_name,
                    registration_state="complete",
                    is_bot=True,
                )
                await player_repo.create(p)

            # 2. Ensure Wallet record with 50,000 ETB
            w = await wallet_repo.get_by_player(player_id)
            if not w:
                w = Wallet(
                    player_id=player_id,
                    balance=50000,
                    won_balance=50000,
                    bonus_balance=0,
                )
                await wallet_repo.create(w)
            elif w.balance < 1000:
                await wallet_repo.update(player_id, {"balance": 50000, "won_balance": 50000})

            # 3. Ensure bot_players record
            b_row = await self._fetchrow("SELECT * FROM bot_players WHERE player_id = $1", player_id)
            if not b_row:
                bot_rec = BotPlayer(
                    player_id=player_id,
                    display_name=display_name,
                    is_active=True,
                )
                await self._execute(
                    "INSERT INTO bot_players (id, player_id, display_name, is_active) VALUES ($1, $2, $3, $4)",
                    bot_rec.id, bot_rec.player_id, bot_rec.display_name, bot_rec.is_active
                )
                bots.append(bot_rec)
            else:
                bots.append(BotPlayer(**b_row))

        return bots
