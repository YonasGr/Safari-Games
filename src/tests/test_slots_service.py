"""
Tests for SlotsService - Fruit Slots' game engine, ported from the
"Fruit Reels" reference game (slot-game/ in this repo).

Covers: payline evaluation (deterministic, no RNG involved - wild
substitution, left-to-right matching, shell partial-match), the RTP
simulator, dual-currency stake/payout splitting (real wallet spent first,
Fruit-Slots-only bonus wallet second - and payouts routed back
proportionally), access gating (admin_only_mode / enabled), coin-bet x
active-lines validation, and the first-deposit welcome bonus.
"""
import pytest

from src.models.schemas import (
    AdminUser,
    MAX_ACTIVE_LINES,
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

    async def atomic_debit_real(self, player_id, amount):
        wallet = self.wallets.get(player_id)
        if not wallet or wallet.balance < amount:
            return None
        wallet.balance -= amount
        wallet.won_balance = min(wallet.won_balance, wallet.balance)
        return wallet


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


# Default payout table used across most tests below (mirrors SlotsSettings'
# own default, spelled out here so tests read standalone).
DEFAULT_PAYOUTS = {
    "rope": {"3": 6}, "seastar": {"3": 7}, "lifebuoy": {"3": 9}, "wheel": {"3": 45},
    "binocular": {"3": 12}, "chest": {"3": 30}, "anchor": {"3": 15}, "shell": {"1": 1, "2": 4, "3": 18},
}


# ---------------------------------------------------------------------
# Payline evaluation (pure function, no RNG) - column-ordered [col0, col1, col2]
# ---------------------------------------------------------------------
def test_three_wilds_pays_the_wild_jackpot():
    result = SlotsService._evaluate_line(["wheel", "wheel", "wheel"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "wheel", "count": 3, "multiplier": 45}


def test_three_of_a_kind_regular_symbol_pays_its_multiplier():
    result = SlotsService._evaluate_line(["rope", "rope", "rope"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "rope", "count": 3, "multiplier": 6}


def test_wild_substitutes_to_complete_a_three_of_a_kind():
    result = SlotsService._evaluate_line(["wheel", "rope", "rope"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "rope", "count": 3, "multiplier": 6}


def test_non_partial_match_symbol_does_not_pay_partially():
    result = SlotsService._evaluate_line(["rope", "rope", "anchor"], DEFAULT_PAYOUTS)
    assert result is None


def test_shell_pays_on_a_single_leading_match():
    result = SlotsService._evaluate_line(["shell", "rope", "anchor"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "shell", "count": 1, "multiplier": 1}


def test_shell_run_extended_by_a_wild():
    result = SlotsService._evaluate_line(["shell", "wheel", "anchor"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "shell", "count": 2, "multiplier": 4}


def test_shell_three_of_a_kind():
    result = SlotsService._evaluate_line(["shell", "shell", "shell"], DEFAULT_PAYOUTS)
    assert result == {"symbol": "shell", "count": 3, "multiplier": 18}


def test_match_must_start_at_column_zero():
    result = SlotsService._evaluate_line(["anchor", "rope", "rope"], DEFAULT_PAYOUTS)
    assert result is None


def test_no_match_at_all_returns_none():
    result = SlotsService._evaluate_line(["rope", "anchor", "shell"], DEFAULT_PAYOUTS)
    assert result is None


def test_zero_payout_multiplier_does_not_count_as_a_win():
    payouts = {**DEFAULT_PAYOUTS, "rope": {"3": 0}}
    result = SlotsService._evaluate_line(["rope", "rope", "rope"], payouts)
    assert result is None


# ---------------------------------------------------------------------
# Full-spin evaluation across multiple paylines
# ---------------------------------------------------------------------
def test_evaluate_sums_multiple_winning_lines():
    grid = ["rope", "rope", "rope", "anchor", "anchor", "anchor", "chest", "seastar", "binocular"]
    win_lines, total = SlotsService._evaluate(grid, DEFAULT_PAYOUTS, coin_bet=10, active_lines=5)
    lines = {wl["line"] for wl in win_lines}
    assert lines == {"top", "middle"}
    assert total == (6 * 10) + (15 * 10)


def test_evaluate_only_considers_active_lines():
    grid = ["rope", "rope", "rope", "anchor", "anchor", "anchor", "chest", "seastar", "binocular"]
    win_lines, total = SlotsService._evaluate(grid, DEFAULT_PAYOUTS, coin_bet=10, active_lines=1)
    assert len(win_lines) == 1
    assert win_lines[0]["line"] == "top"
    assert total == 6 * 10


def test_evaluate_pays_per_line_not_on_total_stake():
    grid = ["rope", "rope", "rope", "x1", "x2", "x3", "x4", "x5", "x6"]
    win_lines, total = SlotsService._evaluate(grid, DEFAULT_PAYOUTS, coin_bet=10, active_lines=5)
    assert total == 6 * 10  # only the top line wins, regardless of active_lines


# ---------------------------------------------------------------------
# RTP simulator
# ---------------------------------------------------------------------
def test_estimate_rtp_default_settings_is_healthy():
    s = SlotsSettings()
    rtp = SlotsService.estimate_rtp(s.symbol_weights, s.payouts, trials=20_000)
    assert 75 <= rtp <= 100


def test_estimate_rtp_zero_total_weight_is_safe():
    assert SlotsService.estimate_rtp({"rope": 0}, DEFAULT_PAYOUTS, trials=100) == 0.0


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
    await service.assert_can_play("111")


@pytest.mark.asyncio
async def test_public_mode_allows_anyone(wallet_service):
    service = make_service(wallet_service, admin_ids=[], admin_only_mode=False)
    await service.assert_can_play("anyone")


@pytest.mark.asyncio
async def test_disabled_blocks_even_admins(wallet_service):
    service = make_service(wallet_service, admin_ids=["111"], admin_only_mode=False, enabled=False)
    with pytest.raises(SlotsUnavailableError):
        await service.assert_can_play("111")


# ---------------------------------------------------------------------
# Spin: bet validation + stake/payout splitting across real + bonus wallet
# ---------------------------------------------------------------------
@pytest.mark.asyncio
async def test_spin_rejects_coin_bet_not_in_options(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[5, 10, 20])
    await wallet_service.get_or_create_wallet("p1")
    with pytest.raises(InvalidAmountError):
        await service.spin("p1", "1", coin_bet=7, active_lines=1)


@pytest.mark.asyncio
async def test_spin_rejects_active_lines_out_of_range(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[10])
    await wallet_service.get_or_create_wallet("p1")
    with pytest.raises(InvalidAmountError):
        await service.spin("p1", "1", coin_bet=10, active_lines=0)
    with pytest.raises(InvalidAmountError):
        await service.spin("p1", "1", coin_bet=10, active_lines=MAX_ACTIVE_LINES + 1)


@pytest.mark.asyncio
async def test_spin_rejects_insufficient_balance(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[10])
    await wallet_service.get_or_create_wallet("p1")  # balance 0
    with pytest.raises(InsufficientBalanceError):
        await service.spin("p1", "1", coin_bet=10, active_lines=1)


@pytest.mark.asyncio
async def test_spin_spends_real_balance_before_bonus(wallet_service):
    zero_payouts = {k: {"3": 0} for k in DEFAULT_PAYOUTS}
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[10, 30], payouts=zero_payouts)
    wallet = await wallet_service.get_or_create_wallet("p1")
    wallet.balance = 30
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    slots_wallet.bonus_balance = 100

    # coin_bet=10 * active_lines=5 = total stake 50
    spin = await service.spin("p1", "1", coin_bet=10, active_lines=5)

    assert spin.bet_amount == 50
    assert spin.funded_by == "mixed:30:20"
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    assert wallet_after.balance == 0
    assert slots_wallet_after.bonus_balance == 80  # 100 - 20


@pytest.mark.asyncio
async def test_spin_win_pays_back_to_the_pool_that_funded_it(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[10])
    wallet = await wallet_service.get_or_create_wallet("p1")
    wallet.balance = 10  # exactly enough for a real-only-funded single-line stake
    service._draw_grid = lambda weights: ["wheel"] * 9  # guarantee a win, deterministically

    spin = await service.spin("p1", "1", coin_bet=10, active_lines=1)

    assert spin.funded_by == "real"
    assert spin.is_win is True
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    assert slots_wallet_after.bonus_balance == 0
    assert wallet_after.balance == spin.payout_amount
    assert wallet_after.won_balance == spin.payout_amount


@pytest.mark.asyncio
async def test_spin_bonus_funded_win_stays_in_bonus_balance(wallet_service):
    service = make_service(wallet_service, admin_only_mode=False, coin_bet_options=[10])
    await wallet_service.get_or_create_wallet("p1")  # real balance 0
    slots_wallet = await service.get_or_create_slots_wallet("p1")
    slots_wallet.bonus_balance = 20
    service._draw_grid = lambda weights: ["wheel"] * 9

    spin = await service.spin("p1", "1", coin_bet=10, active_lines=1)

    assert spin.funded_by == "bonus"
    wallet_after, slots_wallet_after = await service.get_balances("p1")
    assert wallet_after.balance == 0
    assert wallet_after.won_balance == 0
    assert slots_wallet_after.bonus_balance == 10 + spin.payout_amount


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
