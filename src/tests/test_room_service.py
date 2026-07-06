"""
Tests for RoomService (the live global session).
Updated for Safari Bingo logic.
"""
import pytest

from src.models.schemas import Card, DrawLog, GameRoom, Wallet
from src.services.room_service import (
    CartelaTakenError,
    InvalidStateError,
    RoomNotFoundError,
    RoomService,
)
from src.services.wallet_service import InsufficientBalanceError, WalletService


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

    async def get_latest(self):
        if not self.rooms:
            return None
        return sorted(self.rooms.values(), key=lambda r: r.created_at)[-1]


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

    async def delete(self, card_id):
        if card_id in self.cards:
            del self.cards[card_id]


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


class FakeWalletRepository:
    def __init__(self, starting_balance: int = 1000):
        self.wallets = {}
        self.starting_balance = starting_balance

    async def get_by_player(self, player_id):
        return self.wallets.get(player_id)

    async def create(self, wallet: Wallet):
        wallet.balance = self.starting_balance
        self.wallets[wallet.player_id] = wallet
        return wallet

    async def update(self, player_id, fields):
        wallet = self.wallets[player_id]
        for key, value in fields.items():
            setattr(wallet, key, value)


class FakeTransactionRepository:
    def __init__(self):
        self.transactions = []

    async def create(self, transaction):
        self.transactions.append(transaction)
        return transaction

    async def update(self, transaction_id, fields):
        for t in self.transactions:
            if t.id == transaction_id:
                for k, v in fields.items():
                    setattr(t, k, v)

    async def list_pending_topups(self):
        return [t for t in self.transactions if t.type == "top_up_pending" and t.status == "pending"]


@pytest.fixture
def wallet_service():
    return WalletService(wallet_repo=FakeWalletRepository(), transaction_repo=FakeTransactionRepository())


@pytest.fixture
def service(wallet_service):
    return RoomService(
        room_repo=FakeRoomRepository(),
        card_repo=FakeCardRepository(),
        claim_repo=FakeClaimRepository(),
        draw_log_repo=FakeDrawLogRepository(),
        wallet_service=wallet_service,
    )


@pytest.mark.asyncio
async def test_get_or_create_waiting_session(service):
    room = await service.get_or_create_waiting_session()
    assert room.state == "waiting"
    assert room.variant == "75"
    assert len(room.draw_pool) == 75

    # Calling again while still waiting returns the SAME room - only one
    # global session may exist at a time.
    room2 = await service.get_or_create_waiting_session()
    assert room2.id == room.id


@pytest.mark.asyncio
async def test_select_cartela_generates_card_but_no_charge_yet(service, wallet_service):
    room = await service.get_or_create_waiting_session()
    room, card = await service.select_cartela(room.id, "player-1", 42)

    assert card.cartela_number == 42
    assert card.grid[2][2]["value"] == 42
    assert room.taken_cartelas == [42]
    # No charge yet in new Safari Bingo logic
    assert room.prize_pool == 0

    wallet = await wallet_service.get_or_create_wallet("player-1")
    assert wallet.balance == 1000


@pytest.mark.asyncio
async def test_cannot_pick_same_cartela_twice(service):
    room = await service.get_or_create_waiting_session()
    await service.select_cartela(room.id, "player-1", 5)
    with pytest.raises(CartelaTakenError):
        await service.select_cartela(room.id, "player-2", 5)


@pytest.mark.asyncio
async def test_insufficient_balance_blocks_join():
    poor_wallets = WalletService(wallet_repo=FakeWalletRepository(starting_balance=5), transaction_repo=FakeTransactionRepository())
    service = RoomService(
        room_repo=FakeRoomRepository(),
        card_repo=FakeCardRepository(),
        claim_repo=FakeClaimRepository(),
        draw_log_repo=FakeDrawLogRepository(),
        wallet_service=poor_wallets,
    )
    room = await service.get_or_create_waiting_session()
    with pytest.raises(InsufficientBalanceError):
        await service.select_cartela(room.id, "player-1", 1)


@pytest.mark.asyncio
async def test_cannot_draw_before_start(service):
    room = await service.get_or_create_waiting_session()
    with pytest.raises(InvalidStateError):
        await service.draw_number(room.id)


@pytest.mark.asyncio
async def test_cancel_round_resets_room(service, wallet_service):
    room = await service.get_or_create_waiting_session()
    await service.select_cartela(room.id, "player-1", 1)
    await service.cancel_round(room.id)

    wallet = await wallet_service.get_or_create_wallet("player-1")
    assert wallet.balance == 1000 # No deduction occurred, so no refund needed, balance remains same

    room = await service.get_room(room.id)
    assert room.state == "waiting"
    assert room.taken_cartelas == []
    assert room.prize_pool == 0


@pytest.mark.asyncio
async def test_full_round_to_claim_pays_out_winner_with_tiered_commission(service, wallet_service):
    room = await service.get_or_create_waiting_session()
    room, card = await service.select_cartela(room.id, "player-1", 1)
    room, _ = await service.select_cartela(room.id, "player-2", 2)

    await service.start_game(room.id)
    assert room.prize_pool == 20

    # Draw every number so any pattern is guaranteed complete.
    while True:
        number, _ = await service.draw_number(room.id)
        if number is None:
            break

    # Mark every non-free cell on player-1's card as if they tracked all draws.
    for row in card.grid:
        for cell in row:
            if not cell.get("free"):
                cell["marked"] = True

    is_valid, message, claim, payout = await service.claim_bingo(room.id, "player-1", card.id)
    assert is_valid is True
    assert claim.status == "accepted"
    # 2 players <= 20, so 20% commission -> 80% payout
    expected_payout = round(20 * 0.8)
    assert payout == expected_payout

    updated_room = await service.get_room(room.id)
    assert updated_room.state == "finished"
    assert len(updated_room.winners) == 1

    wallet = await wallet_service.get_or_create_wallet("player-1")
    # Started with 1000, paid a 10 stake at start, then received the payout.
    assert wallet.balance == 1000 - 10 + payout


@pytest.mark.asyncio
async def test_claim_missing_card_raises(service):
    room = await service.get_or_create_waiting_session()
    await service.select_cartela(room.id, "player-1", 1)
    await service.start_game(room.id)
    with pytest.raises(RoomNotFoundError):
        await service.claim_bingo(room.id, "player-1", "does-not-exist")
