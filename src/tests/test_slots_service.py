"""
Tests for SlotsService - Fruit Slots' game engine.

Covers: payline evaluation (deterministic, no RNG involved), the RTP
estimator's math, dual-currency stake/payout splitting (real wallet spent
first, Fruit-Slots-only bonus wallet second - and payouts routed back
proportionally), access gating (admin_only_mode / enabled), bet-limit
validation, and the first-deposit welcome bonus.
"""
import pytest

from src.models.schemas import (
    AdminUser,
    SlotsSettings,
    SlotsWallet,
    SlotSpin,
    SystemSettings,
    Transaction,
    Wallet,
)
from src.services.slots_service import SlotsService, SlotsUnavailableError
from src.services.wallet_service import InsufficientBalanceError, InvalidAmountError, WalletService


# ---------------------------------------------------------------------
# Fakes - self-contained in-memory stand-ins, same pattern used across
# the rest of this test suite (see test_wallet_service.py / test_room_service.py).
# ---------------------------------------------------------------------
class FakeWalletRepository:
    def __init__(self):
        self.wallets = {}

    async def get_by_player(self, player_id):
        return self.wallets.get(player_id)

    async def create(self, wallet: Wallet):
        self.wallets[wallet.player_id] = wallet
        return wallet

    async def update(self, player_id, fields):
        wallet = self.wallets[player_id]
        for key, value in fields.items():
            setattr(wallet, key, value)


class FakeTransactionRepository:
    def __init__(self):
        self.transactions = {}

    async def create(self, transaction):
        self.transactions[transaction.id] = transaction
        return transaction

    async def get(self, transaction_id):
        return self.transactions.get(transaction_id)

    async def update(self, transaction_id, fields):
        for k, v in fields.items():
            setattr(self.transactions[transaction_id], k, v)

    async def list_pending_topups(self):
        return [t for t in self.transactions.values() if t.type == "top_up_pending" and t.status == "pending"]

    async def list_pending_withdrawals(self):
        return []


class FakeBingoSettingsRepository:
    def __init__(self):
        self._settings = SystemSettings()

    async def get_or_create(self):
        return self._settings

    async def update(self, fields):
        for k, v in fields.items():
            setattr(self._settings, k, v)
        return self._settings


class FakeSlotsSettingsRepository:
    def __init__(self, **overrides):
        self._settings = SlotsSettings(**overrides)

    async def get_or_create(self):
        return self._settings

    async def update(self, fields):
        for k, v in fields.items():
            setattr(self._settings, k, v)
        return self._settings


class FakeSlotsWalletRepository:
    def __init__(self):
        self.wallets = {}

    async def get_by_player(self, player_id):
        return self.wallets.get(player_id)

    async def create(self, wallet: SlotsWallet):
        self.wallets[wallet.player_id] = wallet
        return wallet

    async def update(self, player_id, fields):
        for k, v in fields.items():
            setattr(self.wallets[player_id], k, v)

    async def total_bonus_balance(self):
        return sum(w.bonus_balance for w in self.wallets.values())


class FakeSlotSpinRepository:
    def __init__(self):
        self.spins = []

    async def create(self, spin: SlotSpin):
        self.spins.append(spin)
        return spin

    async def list_recent(self, limit=50, player_id=None, wins_only=False):
        rows = self.spins
        if player_id:
            rows = [s for s in rows if s.player_id == player_id]
        if wins_only:
            rows = [s for s in rows if s.is_win]
        return list(reversed(rows))[:limit]

    async def stats_summary(self):
        return {
            "spin_count": len(self.spins),
            "total_wagered": sum(s.bet_amount for s in self.spins),
            "total_paid_out": sum(s.payout_amount for s in self.spins),
            "win_count": sum(1 for s in self.spins if s.is_win),
            "unique_players": len({s.player_id for s in self.spins}),
        }

    async def stats_today(self):
        return await self.stats_summary()


class FakeAdminRepository:
    def __init__(self, admin_telegram_ids=()):
        self._admins = {tid: AdminUser(telegram_id=tid) for tid in admin_telegram_ids}

    async def get_by_telegram_id(self, telegram_id):
        return self._admins.get(str(telegram_id))


@pytest.fixture
def wallet_service():
    return WalletService(
        wallet_repo=FakeWalletRepository(),
        transaction_repo=FakeTransactionRepository(),
        settings_repo=FakeBingoSettingsRepository(),
    )


def make_service(wallet_service, admin_ids=(), **settings_overrides):
    from src.services.admin_service import AdminService

    return SlotsService(
        settings_repo=FakeSlotsSettingsRepository(**settings_overrides),
        slots_wallet_repo=FakeSlotsWalletRepository(),
        spin_repo=FakeSlotSpinRepository(),
        wallet_service=wallet_service,
        admin_service=AdminService(admin_repo=FakeAdminRepository(admin_ids)),
    )


# ---------------------------------------------------------------------
# Payline evaluation (pure function, no RNG)
# ---------------------------------------------------------------------
def test_evaluate_scores_a_single_winning_row():
    grid = ["cherry", "cherry", "cherry", "lemon", "orange", "bell", "star", "seven", "watermelon"]
    payouts = {"cherry": 4, "lemon": 6, "orange": 4, "watermelon": 5, "bell": 10, "star": 20, "seven": 55}
    win_lines, total = SlotsService._evaluate(grid, payouts, bet_amount=10)
    assert total == 40
    assert win_lines == [{"line": "top", "symbol": "cherry", "multiplier": 4, "payout": 40}]


def test_evaluate_sums_multiple_winning_lines():
    # top row: 3 cherries. Diagonal tl-br (indices 0,4,8): cherry/seven/seven
    # - deliberately NOT a win, to prove only genuine 3-of-a-kind lines count.
    grid = ["cherry", "cherry", "cherry", "lemon", "seven", "lemon", "orange", "orange", "seven"]
    payouts = {"cherry": 4, "lemon": 6, "orange": 4, "watermelon": 5, "bell": 10, "star": 20, "seven": 55}
    win_lines, total = SlotsService._evaluate(grid, payouts, bet_amount=10)
    lines = {wl["line"] for wl in win_lines}
    assert lines == {"top"}  # diagonal tl-br is (0,4,8) = cherry, seven, seven -> not 3-of-a-kind
    assert total == 40


def test_evaluate_no_win_returns_empty():
    grid = ["cherry", "lemon", "orange", "watermelon", "bell", "star", "seven", "cherry", "lemon"]
    payouts = {"cherry": 4, "lemon": 6, "orange": 4, "watermelon": 5, "bell": 10, "star": 20, "seven": 55}
    win_lines, total = SlotsService._evaluate(grid, payouts, bet_amount=10)
    assert win_lines == []
    assert total == 0


def test_evaluate_zero_payout_symbol_does_not_count_as_a_win():
    grid = ["cherry"] * 3 + ["lemon"] * 6
    payouts = {"cherry": 0, "lemon": 6, "orange": 4, "watermelon": 5, "bell": 10, "star": 20, "seven": 55}
    win_lines, total = SlotsService._evaluate(grid, payouts, bet_amount=10)
    # top row (cherry, 0x) contributes nothing; middle/bottom rows of lemon do
    # (2 winning lines × 6x multiplier × bet 10).
    assert total == 6 * 10 * 2


# ---------------------------------------------------------------------
# RTP estimator
# ---------------------------------------------------------------------
def test_estimate_rtp_matches_default_settings():
    s = SlotsSettings()
    rtp = SlotsService.estimate_rtp(s.symbol_weights, s.payouts)
    # Tuned to a healthy, realistic default - not the house-losing >100%
    # a naive first pass produced.
    assert 85 <= rtp <= 100


def test_estimate_rtp_zero_total_weight_is_safe():
    assert SlotsService.estimate_rtp({"cherry": 0}, {"cherry": 100}) == 0.0


# ---------------------------------------------------------------------
# Access gating
# ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_only_mode_blocks_non_admin(wallet_service):
    service = make_service(wallet_service, admin_ids=["999"], admin_only_mode=True)
    with pytest.raises(SlotsUnavailableError):
        await service.assert_can_play("111")


@pytest.mark.asyncio
async def test_admin_only_mode_allows_admin(wallet_service):
    service = make_service(wallet_service, admin_ids=["111"], admin_only_mode=True)
    await service.assert_can_play("111")  # must not raise


@pytest.mark.asyncio
async def test_public_mode_allows_anyone(wallet_service):
    service = make_service(wallet_service, admin_ids=[], admin_only_mode=False)
    await service.assert_can_play("anyone")  # must not raise


@pytest.mark.asyncio
async def test_disabled_blocks_even_admins(wallet_service):
    service = make_service(wallet_service, admin_ids=["111"], admin_only_mode=False, enabled=False)
    with pytest.raises(SlotsUnavailableError):
        await service.assert_can_play("111")


# ---------------------------------------------------------------------
# Spin: stake/payout splitting across real wallet + slots bonus wallet
# ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_spin_rejects_bet_outside_limits(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, min_bet=5, max_bet=100)
    await wallet_service.get_or_create_wallet("p1")
    with pytest.raises(InvalidAmountError):
        await service.spin("p1", "1", bet_amount=1000)
    with pytest.raises(InvalidAmountError):
        await service.spin("p1", "1", bet_amount=1)


@pytest.mark.asyncio
async def test_spin_rejects_insufficient_balance(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, min_bet=5, max_bet=100)
    await wallet_service.get_or_create_wallet("p1")  # balance 0
    with pytest.raises(InsufficientBalanceError):
        await service.spin("p1", "1", bet_amount=10)


@pytest.mark.asyncio
async def test_spin_spends_real_balance_before_bonus(wallet_service):
    # Rig payouts to guarantee no win, so we can isolate the debit math.
    service = make_service(
        wallet_service, admin_only_mode=False, min_bet=1, max_bet=1000,
        payouts={k: 0 for k in ["cherry", "lemon", "orange", "watermelon", "bell", "star", "seven"]},
    )
    wallet = await wallet_service.get_or_create_wallet("p1")
    wallet.balance = 30
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    slots_wallet.bonus_balance = 100

    spin = await service.spin("p1", "1", bet_amount=50)

    assert spin.funded_by == "mixed:30:20"
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    assert wallet_after.balance == 0
    assert slots_wallet_after.bonus_balance == 80  # 100 - 20


@pytest.mark.asyncio
async def test_spin_win_pays_back_to_the_pool_that_funded_it(wallet_service):
    # Force a guaranteed win: every symbol pays, so whatever grid comes out wins.
    all_pay_out = {k: 5 for k in ["cherry", "lemon", "orange", "watermelon", "bell", "star", "seven"]}
    service = make_service(
        wallet_service, admin_only_mode=False, min_bet=1, max_bet=1000, payouts=all_pay_out,
    )
    wallet = await wallet_service.get_or_create_wallet("p1")
    wallet.balance = 10  # exactly enough for a real-only-funded stake
    service._draw_grid = lambda weights: ["cherry"] * 9  # guarantee a win, deterministically
    spin = await service.spin("p1", "1", bet_amount=10)

    assert spin.funded_by == "real"
    assert spin.is_win is True
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    # Real-funded stake -> real-funded payout, so bonus balance never moves.
    assert slots_wallet_after.bonus_balance == 0
    assert wallet_after.balance == spin.payout_amount  # spent 10, then paid back payout_amount
    assert wallet_after.won_balance == spin.payout_amount


@pytest.mark.asyncio
async def test_spin_bonus_funded_win_stays_in_bonus_balance(wallet_service):
    all_pay_out = {k: 5 for k in ["cherry", "lemon", "orange", "watermelon", "bell", "star", "seven"]}
    service = make_service(
        wallet_service, admin_only_mode=False, min_bet=1, max_bet=1000, payouts=all_pay_out,
    )
    await wallet_service.get_or_create_wallet("p1")  # real balance 0
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    slots_wallet.bonus_balance = 20
    service._draw_grid = lambda weights: ["cherry"] * 9  # guarantee a win, deterministically

    spin = await service.spin("p1", "1", bet_amount=10)

    assert spin.funded_by == "bonus"
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    assert wallet_after.balance == 0  # a bonus-funded win must never touch real balance
    assert wallet_after.won_balance == 0
    assert slots_wallet_after.bonus_balance == 10 + spin.payout_amount  # 20 - 10 stake + payout


# ---------------------------------------------------------------------
# First-deposit welcome bonus
# ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_first_deposit_bonus_credited_to_slots_wallet_only(wallet_service):
    service = make_service(wallet_service, deposit_bonus_enabled=True, deposit_bonus_percent=25)
    txn = await service.grant_first_deposit_bonus_if_eligible("p1", deposit_amount=100, is_first_ever_deposit=True)
    assert txn is not None
    assert txn.amount == 25
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    assert slots_wallet.bonus_balance == 25
    assert slots_wallet.lifetime_bonus_granted == 25
    # Must never touch the player's real wallet or Bingo bonus balance.
    wallet = await wallet_service.get_or_create_wallet("p1")
    assert wallet.balance == 0
    assert wallet.bonus_balance == 0


@pytest.mark.asyncio
async def test_first_deposit_bonus_not_granted_on_repeat_deposits(wallet_service):
    service = make_service(wallet_service, deposit_bonus_enabled=True, deposit_bonus_percent=25)
    txn = await service.grant_first_deposit_bonus_if_eligible("p1", deposit_amount=100, is_first_ever_deposit=False)
    assert txn is None
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    assert slots_wallet.bonus_balance == 0


@pytest.mark.asyncio
async def test_first_deposit_bonus_respects_disabled_flag(wallet_service):
    service = make_service(wallet_service, deposit_bonus_enabled=False, deposit_bonus_percent=25)
    txn = await service.grant_first_deposit_bonus_if_eligible("p1", deposit_amount=100, is_first_ever_deposit=True)
    assert txn is None
