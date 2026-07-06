"""
Room service - the business logic for the live global Safari Bingo session.
"""
from datetime import datetime, timezone
from typing import Optional, Tuple, List

from src.core.config import settings
from src.models.schemas import Card, Claim, GameRoom
from src.repositories import CardRepository, ClaimRepository, DrawLogRepository, RoomRepository
from src.services.game_service import CardGenerator, DrawEngine, PatternVerifier
from src.services.wallet_service import InsufficientBalanceError, WalletService


class RoomNotFoundError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class CartelaTakenError(Exception):
    pass


class RoomService:
    def __init__(
        self,
        room_repo: Optional[RoomRepository] = None,
        card_repo: Optional[CardRepository] = None,
        claim_repo: Optional[ClaimRepository] = None,
        draw_log_repo: Optional[DrawLogRepository] = None,
        wallet_service: Optional[WalletService] = None,
    ):
        self.rooms = room_repo or RoomRepository()
        self.cards = card_repo or CardRepository()
        self.claims = claim_repo or ClaimRepository()
        self.draw_logs = draw_log_repo or DrawLogRepository()
        self.wallets = wallet_service or WalletService()

    def get_payout_ratio(self, player_count: int) -> float:
        """
        <= 20 players: 20% commission (80% payout)
        21-40 players: 25% commission (75% payout)
        > 40 players: 30% commission (70% payout)
        """
        if player_count <= 20:
            return 0.80
        elif player_count <= 40:
            return 0.75
        else:
            return 0.70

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
            cards_per_player=1,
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
    # Joining - picking a cartela number
    # ------------------------------------------------------------------

    async def select_cartela(self, room_id: str, player_id: str, cartela_number: int) -> Tuple[GameRoom, Card]:
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Round is not accepting new players right now")
        if cartela_number in room.taken_cartelas:
            raise CartelaTakenError(f"Cartela #{cartela_number} is already taken this round")

        # In Safari Bingo, we check balance but don't deduct until game starts
        wallet = await self.wallets.get_or_create_wallet(player_id)
        if (wallet.balance + wallet.bonus_balance) < room.stake_amount:
            raise InsufficientBalanceError("Insufficient funds to join")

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
        # Prize pool remains 0 until start_game
        await self.rooms.update(room_id, {"taken_cartelas": taken})
        room.taken_cartelas = taken

        return room, card

    async def cancel_round(self, room_id: str) -> GameRoom:
        """Resets the room. Since stakes weren't deducted, no refunds needed."""
        await self.rooms.update(
            room_id,
            {"taken_cartelas": [], "prize_pool": 0, "state": "waiting"},
        )
        room = await self.get_room(room_id)
        return room

    # ------------------------------------------------------------------
    # Running the round
    # ------------------------------------------------------------------

    async def start_game(self, room_id: str) -> GameRoom:
        room = await self.get_room(room_id)
        if room.state != "waiting":
            raise InvalidStateError("Game already started")

        cards = await self.cards.list_by_room(room_id)
        prize_pool = 0
        valid_taken = []

        for card in cards:
            try:
                await self.wallets.debit_for_stake(card.owner_id, room.stake_amount, room_id)
                prize_pool += room.stake_amount
                valid_taken.append(card.cartela_number)
            except InsufficientBalanceError:
                # Remove card if they can no longer afford it at start time
                await self.cards.delete(card.id)

        if not valid_taken:
            # Revert to waiting if no one could pay
            await self.rooms.update(room_id, {"state": "waiting", "taken_cartelas": [], "prize_pool": 0})
            room.state = "waiting"
            room.taken_cartelas = []
            room.prize_pool = 0
            return room

        await self.rooms.update(room_id, {
            "state": "running",
            "prize_pool": prize_pool,
            "taken_cartelas": valid_taken
        })
        room.state = "running"
        room.prize_pool = prize_pool
        room.taken_cartelas = valid_taken
        return room

    async def draw_number(self, room_id: str) -> Tuple[Optional[int], int]:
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
            # Use Tiered Commission for Payout
            ratio = self.get_payout_ratio(len(room.taken_cartelas))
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
            await self.wallets.credit_payout(player_id, payout, room_id)

            draw_log = await self.draw_logs.get_by_room(room_id)
            if draw_log:
                await self.draw_logs.finalize(draw_log.id)

        return is_valid, message, claim, payout
