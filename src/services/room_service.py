"""
Room service - the business logic for the live global Bingo session:
finding/creating the single active round, letting players pick a cartela
number (which both charges their stake and generates their card), drawing
numbers, and verifying claims. Kept separate from the FastAPI routes so it
can be unit-tested and reused (e.g. from the Telegram bot) without needing
an HTTP request.

Only ONE round is ever active at a time (state "waiting" or "running").
Anyone who wants to join while a round is running has to wait for it to
finish; `get_or_create_waiting_session` is how callers always find "the"
current global game.
"""
from datetime import datetime, timezone
from typing import Optional, Tuple

from src.core.config import settings
from src.models.schemas import Card, Claim, GameRoom
from src.repositories import CardRepository, ClaimRepository, DrawLogRepository, RoomRepository
from src.repositories.settings_repository import SettingsRepository
from src.services.game_service import CardGenerator, DrawEngine, PatternVerifier
from src.services.wallet_service import InsufficientBalanceError, WalletService

# Fraction of the collected stakes paid out to the winner; the remainder is
# the house cut the admins keep (this is a gamble product, not a pooled
# pot-only split). Easy to tune during testing.
PAYOUT_RATIO = 0.8


class RoomNotFoundError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class CartelaTakenError(Exception):
    pass


class TooManyCartelasError(Exception):
    pass


class RoomService:
    def __init__(
        self,
        room_repo: Optional[RoomRepository] = None,
        card_repo: Optional[CardRepository] = None,
        claim_repo: Optional[ClaimRepository] = None,
        draw_log_repo: Optional[DrawLogRepository] = None,
        wallet_service: Optional[WalletService] = None,
        settings_repo: Optional[SettingsRepository] = None,
    ):
        self.rooms = room_repo or RoomRepository()
        self.cards = card_repo or CardRepository()
        self.claims = claim_repo or ClaimRepository()
        self.draw_logs = draw_log_repo or DrawLogRepository()
        self.wallets = wallet_service or WalletService()
        self.settings_repo = settings_repo or SettingsRepository()

    async def _payout_ratio(self) -> float:
        try:
            s = await self.settings_repo.get_or_create()
            return s.payout_ratio
        except Exception:
            return PAYOUT_RATIO

    # ------------------------------------------------------------------
    # Global session lookup / creation
    # ------------------------------------------------------------------

    async def _new_waiting_room(self) -> GameRoom:
        draw_pool, seed = DrawEngine.initialize_draw_pool(1, 75)
        room = GameRoom(
            host_id=None,
            variant="75",
            number_range_min=1,
            number_range_max=75,
            cards_per_player=2,  # players may optionally play up to 2 cartelas each
            pattern={"id": "any_line", "variant": "75"},
            state="waiting",
            called_numbers=[],
            draw_pool=draw_pool,
            winners=[],
            draw_interval=settings.default_draw_interval,
            auto_draw=True,
            stake_amount=settings.game_stake_amount,
            prize_pool=0,
            taken_cartelas=[],
            min_players_to_start=settings.min_players_to_start,
            countdown_seconds=settings.lobby_countdown_seconds,
        )
        await self.rooms.create(room)
        await self.draw_logs.create_for_room(room.id, seed)
        return room

    async def get_or_create_waiting_session(self) -> GameRoom:
        """Return the current global session players should see: the
        active round if one is waiting/running, otherwise a brand new
        waiting round."""
        latest = await self.rooms.get_latest()
        if latest and latest.state in ("waiting", "running"):
            return latest
        return await self._new_waiting_room()

    async def get_room(self, room_id: str) -> GameRoom:
        room = await self.rooms.get(room_id)
        if not room:
            raise RoomNotFoundError(room_id)
        return room

    # ------------------------------------------------------------------
    # Joining - picking a cartela number just RESERVES it. No money moves
    # yet; everyone gets charged together the instant the lobby countdown
    # ends and the round actually starts (see `charge_and_start`). This is
    # what lets the live cartela board update in real time for free: a
    # player can look, pick, and even change their mind (by not being
    # charged) right up until the round locks in.
    # ------------------------------------------------------------------

    async def select_cartela(self, room_id: str, player_id: str, cartela_number: int) -> Tuple[GameRoom, Card]:
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Round is not accepting new players right now")
        if cartela_number in room.taken_cartelas:
            raise CartelaTakenError(f"Cartela #{cartela_number} is already taken this round")

        existing = await self.cards.list_by_room_and_owner(room_id, player_id)
        if len(existing) >= room.cards_per_player:
            raise TooManyCartelasError(
                f"You can play with at most {room.cards_per_player} cartela(s) per round"
            )

        # Soft balance check so players can't reserve a card they clearly
        # can't afford - the real charge still happens at round start.
        # Each extra cartela costs its own stake, so a player about to hold
        # N cartelas needs N stakes covered in total.
        wallet = await self.wallets.get_or_create_wallet(player_id)
        required = room.stake_amount * (len(existing) + 1)
        if wallet.balance + wallet.bonus_balance < required:
            raise InsufficientBalanceError(
                f"Player {player_id} has {wallet.balance + wallet.bonus_balance}, needs {required}"
            )

        grid = CardGenerator.generate_card(room.variant, cartela_number=cartela_number)
        card = Card(
            room_id=room_id,
            owner_id=player_id,
            variant=room.variant,
            cartela_number=cartela_number,
            grid=grid,
        )
        await self.cards.create(card)

        taken = room.taken_cartelas + [cartela_number]
        fields = {"taken_cartelas": taken}
        if not room.taken_cartelas:
            # First reservation of the round - the 30s clock starts now.
            room.countdown_started_at = datetime.now(timezone.utc)
            fields["countdown_started_at"] = room.countdown_started_at
        await self.rooms.update(room_id, fields)
        room.taken_cartelas = taken

        return room, card

    async def release_cartela(self, room_id: str, player_id: str, card_id: Optional[str] = None) -> GameRoom:
        """Lets a player change their mind before the round starts - drops
        their reservation(s) with no financial consequence since nothing
        was ever charged. If `card_id` is given, only that one cartela is
        released (useful when a player holds 2 and wants to swap just
        one); otherwise every cartela they hold this round is released."""
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Round already started")
        cards = await self.cards.list_by_room_and_owner(room_id, player_id)
        if card_id:
            cards = [c for c in cards if c.id == card_id]
        for card in cards:
            await self.cards.delete(card.id)
            if card.cartela_number in room.taken_cartelas:
                room.taken_cartelas.remove(card.cartela_number)
        fields = {"taken_cartelas": room.taken_cartelas}
        if not room.taken_cartelas:
            fields["countdown_started_at"] = None
        await self.rooms.update(room_id, fields)
        return room

    async def cancel_round(self, room_id: str) -> GameRoom:
        """Nobody could actually be charged at round start (e.g. everyone's
        balance changed) - reset back to `waiting` with an empty board. No
        refunds needed since nothing was ever charged during selection."""
        await self.rooms.update(
            room_id,
            {"taken_cartelas": [], "prize_pool": 0, "state": "waiting", "countdown_started_at": None},
        )
        room = await self.get_room(room_id)
        cards = await self.cards.list_by_room(room_id)
        for card in cards:
            await self.cards.delete(card.id)
        return room

    # ------------------------------------------------------------------
    # Running the round
    # ------------------------------------------------------------------

    async def charge_and_start(self, room_id: str) -> Tuple[Optional[GameRoom], list]:
        """Called once the lobby countdown ends. Charges every reserved
        cartela's stake in one pass; anyone who can no longer afford it
        (balance changed mid-countdown) is dropped from the round instead
        of blocking everyone else. Returns (room, dropped_player_ids) - room
        is None if literally nobody could be charged (round is cancelled).
        """
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Game already started")

        cards = await self.cards.list_by_room(room_id)
        charged_cartelas: list[int] = []
        dropped: list[str] = []
        for card in cards:
            try:
                _, funded_by = await self.wallets.debit_for_stake(card.owner_id, room.stake_amount, room_id)
                await self.cards.update(card.id, {"funded_by": funded_by})
                charged_cartelas.append(card.cartela_number)
            except InsufficientBalanceError:
                await self.cards.delete(card.id)
                dropped.append(card.owner_id)

        if not charged_cartelas:
            await self.cancel_round(room_id)
            return None, dropped

        prize_pool = room.stake_amount * len(charged_cartelas)
        await self.rooms.update(
            room_id,
            {"taken_cartelas": charged_cartelas, "prize_pool": prize_pool, "state": "running"},
        )
        room.taken_cartelas = charged_cartelas
        room.prize_pool = prize_pool
        room.state = "running"
        return room, dropped

    async def draw_number(self, room_id: str) -> Tuple[Optional[int], int]:
        """Draw the next number for a room. Returns (number, sequence)."""
        room = await self.get_room(room_id)
        if room.state != "running":
            raise InvalidStateError("Game not running")

        pool = room.draw_pool
        number = DrawEngine.draw_number(pool)
        if number is None:
            return None, len(room.called_numbers)

        called_numbers = room.called_numbers + [number]
        await self.rooms.update(room_id, {"called_numbers": called_numbers, "draw_pool": pool})

        draw_log = await self.draw_logs.get_by_room(room_id)
        if draw_log:
            await self.draw_logs.append_draw(draw_log.id, len(called_numbers), number)

        return number, len(called_numbers)

    async def claim_bingo(self, room_id: str, player_id: str, card_id: str) -> Tuple[bool, str, Claim, int]:
        """Returns (is_valid, message, claim, payout_amount)."""
        room = await self.get_room(room_id)
        card = await self.cards.get(card_id)
        if not card:
            raise RoomNotFoundError(f"Card {card_id} not found")

        pattern_name = room.pattern.get("id", "any_line")
        is_valid, message = PatternVerifier.verify_claim(
            card.grid, room.called_numbers, pattern_name, room.variant
        )

        claim = Claim(
            room_id=room_id,
            player_id=player_id,
            card_id=card_id,
            claimed_pattern=pattern_name,
            status="accepted" if is_valid else "rejected",
            verification_message=message,
            verified_at=datetime.now(timezone.utc) if is_valid else None,
        )
        await self.claims.create(claim)

        payout = 0
        if is_valid:
            ratio = await self._payout_ratio()
            payout = round(room.prize_pool * ratio)
            winners = room.winners + [
                {
                    "player_id": player_id,
                    "card_id": card_id,
                    "cartela_number": card.cartela_number,
                    "payout": payout,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
            ]
            await self.rooms.update(room_id, {"winners": winners, "state": "finished"})
            await self.wallets.credit_payout(player_id, payout, room_id, funded_by=getattr(card, "funded_by", "real"))

            draw_log = await self.draw_logs.get_by_room(room_id)
            if draw_log:
                await self.draw_logs.finalize(draw_log.id)

        return is_valid, message, claim, payout
