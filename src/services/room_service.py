"""
Room service - the business logic for creating rooms, joining, drawing
numbers, and verifying claims. Kept separate from the FastAPI routes so it
can be unit-tested and reused (e.g. from the Telegram bot) without needing
an HTTP request.
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from src.models.schemas import Card, Claim, GameRoom
from src.repositories import CardRepository, ClaimRepository, DrawLogRepository, RoomRepository
from src.services.game_service import CardGenerator, DrawEngine, PatternVerifier


class RoomNotFoundError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class RoomService:
    def __init__(
        self,
        room_repo: Optional[RoomRepository] = None,
        card_repo: Optional[CardRepository] = None,
        claim_repo: Optional[ClaimRepository] = None,
        draw_log_repo: Optional[DrawLogRepository] = None,
    ):
        self.rooms = room_repo or RoomRepository()
        self.cards = card_repo or CardRepository()
        self.claims = claim_repo or ClaimRepository()
        self.draw_logs = draw_log_repo or DrawLogRepository()

    async def create_room(
        self,
        host_id: str,
        variant: str = "75",
        cards_per_player: int = 1,
        pattern: str = "horizontal_line",
        auto_draw: bool = True,
        draw_interval: int = 5,
    ) -> GameRoom:
        min_num, max_num = (1, 90) if variant == "90" else (1, 75)
        draw_pool, seed = DrawEngine.initialize_draw_pool(min_num, max_num)

        room = GameRoom(
            host_id=host_id,
            variant=variant,
            number_range_min=min_num,
            number_range_max=max_num,
            cards_per_player=cards_per_player,
            pattern={"id": pattern, "variant": variant},
            state="lobby",
            called_numbers=[],
            draw_pool=draw_pool,
            winners=[],
            draw_interval=draw_interval,
            auto_draw=auto_draw,
        )
        await self.rooms.create(room)
        await self.draw_logs.create_for_room(room.id, seed)
        return room

    async def get_room(self, room_id: str) -> GameRoom:
        room = await self.rooms.get(room_id)
        if not room:
            raise RoomNotFoundError(room_id)
        return room

    async def join_room(self, room_id: str, player_id: str) -> Tuple[GameRoom, List[Card]]:
        room = await self.get_room(room_id)
        if room.state != "lobby":
            raise InvalidStateError("Room is not in lobby state")

        cards: List[Card] = []
        for _ in range(room.cards_per_player):
            grid = CardGenerator.generate_card(room.variant)
            card = Card(room_id=room_id, owner_id=player_id, variant=room.variant, grid=grid)
            await self.cards.create(card)
            cards.append(card)

        return room, cards

    async def start_game(self, room_id: str) -> GameRoom:
        room = await self.get_room(room_id)
        if room.state != "lobby":
            raise InvalidStateError("Game already started")
        await self.rooms.update(room_id, {"state": "running"})
        room.state = "running"
        return room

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

    async def claim_bingo(self, room_id: str, player_id: str, card_id: str) -> Tuple[bool, str, Claim]:
        room = await self.get_room(room_id)
        card = await self.cards.get(card_id)
        if not card:
            raise RoomNotFoundError(f"Card {card_id} not found")

        pattern_name = room.pattern.get("id", "horizontal_line")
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

        if is_valid:
            winners = room.winners + [
                {"player_id": player_id, "card_id": card_id, "timestamp": datetime.now(timezone.utc).isoformat()}
            ]
            await self.rooms.update(room_id, {"winners": winners, "state": "finished"})

            draw_log = await self.draw_logs.get_by_room(room_id)
            if draw_log:
                await self.draw_logs.finalize(draw_log.id)

        return is_valid, message, claim
