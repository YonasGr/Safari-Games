"""
Tests for RoomService.

These use simple in-memory fakes instead of real Firestore repositories,
so the full game flow (create -> join -> start -> draw -> claim) can be
tested offline without any cloud credentials. See README.md "Testing" for
how to run integration tests against the Firestore emulator instead.
"""
import pytest

from src.models.schemas import Card, DrawLog, GameRoom
from src.services.room_service import InvalidStateError, RoomNotFoundError, RoomService


class FakeRoomRepository:
    def __init__(self):
        self.rooms = {}

    async def get(self, room_id):
        return self.rooms.get(room_id)

    async def create(self, room: GameRoom):
        self.rooms[room.id] = room
        return room

    async def update(self, room_id, fields):
        room = self.rooms[room_id]
        for key, value in fields.items():
            setattr(room, key, value)


class FakeCardRepository:
    def __init__(self):
        self.cards = {}

    async def get(self, card_id):
        return self.cards.get(card_id)

    async def create(self, card: Card):
        self.cards[card.id] = card
        return card

    async def list_by_room(self, room_id):
        return [c for c in self.cards.values() if c.room_id == room_id]

    async def list_by_room_and_owner(self, room_id, owner_id):
        return [c for c in self.cards.values() if c.room_id == room_id and c.owner_id == owner_id]


class FakeClaimRepository:
    def __init__(self):
        self.claims = []

    async def create(self, claim):
        self.claims.append(claim)
        return claim


class FakeDrawLogRepository:
    def __init__(self):
        self.logs = {}

    async def create_for_room(self, room_id, seed):
        log = DrawLog(room_id=room_id, seed=seed)
        self.logs[log.id] = log
        return log

    async def get_by_room(self, room_id):
        for log in self.logs.values():
            if log.room_id == room_id:
                return log
        return None

    async def append_draw(self, log_id, draw_number, value):
        self.logs[log_id].sequence.append({"draw_number": draw_number, "value": value})

    async def finalize(self, log_id):
        self.logs[log_id].final_hash = "fake-hash"


@pytest.fixture
def service():
    return RoomService(
        room_repo=FakeRoomRepository(),
        card_repo=FakeCardRepository(),
        claim_repo=FakeClaimRepository(),
        draw_log_repo=FakeDrawLogRepository(),
    )


@pytest.mark.asyncio
async def test_create_room(service):
    room = await service.create_room(host_id="host-1", variant="75")
    assert room.state == "lobby"
    assert room.number_range_min == 1
    assert room.number_range_max == 75
    assert len(room.draw_pool) == 75


@pytest.mark.asyncio
async def test_join_room_generates_cards(service):
    room = await service.create_room(host_id="host-1", cards_per_player=2)
    _, cards = await service.join_room(room.id, "player-1")
    assert len(cards) == 2
    assert all(c.owner_id == "player-1" for c in cards)


@pytest.mark.asyncio
async def test_join_missing_room_raises(service):
    with pytest.raises(RoomNotFoundError):
        await service.join_room("does-not-exist", "player-1")


@pytest.mark.asyncio
async def test_cannot_draw_before_start(service):
    room = await service.create_room(host_id="host-1")
    with pytest.raises(InvalidStateError):
        await service.draw_number(room.id)


@pytest.mark.asyncio
async def test_full_game_flow_to_claim(service):
    room = await service.create_room(host_id="host-1", pattern="full_house")
    _, cards = await service.join_room(room.id, "player-1")
    card = cards[0]

    await service.start_game(room.id)

    # Draw every number so a full-house claim can succeed.
    while True:
        number, _ = await service.draw_number(room.id)
        if number is None:
            break

    # Mark every non-free cell as if the player tracked all draws.
    for row in card.grid:
        for cell in row:
            if not cell.get("free"):
                cell["marked"] = True

    is_valid, message, claim = await service.claim_bingo(room.id, "player-1", card.id)
    assert is_valid is True
    assert claim.status == "accepted"

    updated_room = await service.get_room(room.id)
    assert updated_room.state == "finished"
    assert len(updated_room.winners) == 1
