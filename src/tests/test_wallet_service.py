"""
Tests for WalletService, focused on the deposited-vs-won balance split:
deposited money is playable but never withdrawable; only game winnings
(won_balance) can be withdrawn. This is a business-critical rule enforced
entirely server-side (see WalletService.request_withdrawal).
"""
import pytest

from src.models.schemas import SystemSettings, Transaction, Wallet
from src.services.wallet_service import (
    InsufficientBalanceError,
    InvalidAmountError,
    WalletService,
    WithdrawalAddressMissingError,
)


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

    async def claim_pending(self, transaction_id, fields):
        if self.transactions[transaction_id].status != "pending":
            return False
        await self.update(transaction_id, fields)
        return True

    async def list_pending_topups(self):
        return [t for t in self.transactions.values() if t.type == "top_up_pending" and t.status == "pending"]

    async def list_pending_withdrawals(self):
        return [t for t in self.transactions.values() if t.type == "withdrawal_pending" and t.status == "pending"]


class FakeSettingsRepository:
    def __init__(self):
        self._settings = SystemSettings()

    async def get(self):
        return self._settings

    async def get_or_create(self):
        return self._settings

    async def update(self, fields):
        for k, v in fields.items():
            setattr(self._settings, k, v)
        return self._settings


@pytest.fixture
def wallets():
    return WalletService(
        wallet_repo=FakeWalletRepository(),
        transaction_repo=FakeTransactionRepository(),
        settings_repo=FakeSettingsRepository(),
    )


@pytest.mark.asyncio
async def test_deposit_does_not_increase_won_balance(wallets):
    txn = await wallets.request_deposit("player-1", 500, "telebirr")
    await wallets.approve_topup(txn.id, "admin-1")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.balance == 500
    assert wallet.won_balance == 0
    assert wallet.lifetime_deposited == 500


@pytest.mark.asyncio
async def test_winning_increases_won_balance(wallets):
    await wallets.get_or_create_wallet("player-1")
    await wallets.credit_payout("player-1", 200, "room-1", funded_by="real")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.balance == 200
    assert wallet.won_balance == 200


@pytest.mark.asyncio
async def test_stake_uses_real_balance_before_bonus(wallets):
    wallet = await wallets.get_or_create_wallet("player-1")
    wallet.balance = 30
    wallet.bonus_balance = 50

    wallet, funded_by = await wallets.debit_for_stake("player-1", 40, "room-1")

    assert funded_by == "mixed:30:10"
    assert wallet.balance == 0
    assert wallet.bonus_balance == 40


@pytest.mark.asyncio
async def test_bonus_is_used_when_no_real_balance_exists(wallets):
    wallet = await wallets.get_or_create_wallet("player-1")
    wallet.bonus_balance = 50

    wallet, funded_by = await wallets.debit_for_stake("player-1", 40, "room-1")

    assert funded_by == "bonus"
    assert wallet.balance == 0
    assert wallet.bonus_balance == 10


@pytest.mark.asyncio
async def test_cannot_withdraw_more_than_winnings(wallets):
    # Deposit 500 (playable, not withdrawable), win 250 (withdrawable).
    txn = await wallets.request_deposit("player-1", 500, "telebirr")
    await wallets.approve_topup(txn.id, "admin-1")
    await wallets.credit_payout("player-1", 250, "room-1", funded_by="real")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.balance == 750
    assert wallet.won_balance == 250

    await wallets.wallet_repo.update("player-1", {})  # no-op, just confirming state
    # Player tries to withdraw the full 750 - must be rejected; the cap is
    # the 250 they actually won, not their total spendable balance.
    with pytest.raises(InsufficientBalanceError):
        await wallets.request_withdrawal("player-1", 750, "telebirr", "Test Player", "0912345678")

    # Exactly their winnings should succeed.
    wallet_txn = await wallets.request_withdrawal("player-1", 250, "telebirr", "Test Player", "0912345678")
    assert wallet_txn.status == "pending"
    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.won_balance == 0
    assert wallet.balance == 500  # deposited principal remains, untouched and unwithdrawable


@pytest.mark.asyncio
async def test_stake_spend_preserves_won_balance_until_deposited_runs_out(wallets):
    """Spending order: bonus -> deposited principal -> won_balance last,
    so a player's withdrawable winnings survive as long as possible."""
    txn = await wallets.request_deposit("player-1", 50, "telebirr")
    await wallets.approve_topup(txn.id, "admin-1")
    await wallets.credit_payout("player-1", 100, "room-1", funded_by="real")
    # balance = 150, won_balance = 100, deposited portion = 50

    wallet, funded_by = await wallets.debit_for_stake("player-1", 15, "room-2")
    assert funded_by == "real"
    assert wallet.balance == 135
    assert wallet.won_balance == 100  # untouched - the deposited portion easily covered the stake


@pytest.mark.asyncio
async def test_stake_spend_dips_into_won_balance_once_deposited_exhausted(wallets):
    txn = await wallets.request_deposit("player-1", 50, "telebirr")
    await wallets.approve_topup(txn.id, "admin-1")
    await wallets.credit_payout("player-1", 100, "room-1", funded_by="real")
    # balance = 150, won_balance = 100, deposited portion = 50

    wallet, funded_by = await wallets.debit_for_stake("player-1", 70, "room-2")
    assert funded_by == "real"
    assert wallet.balance == 80
    # 50 came from deposited portion, remaining 20 had to come from won_balance
    assert wallet.won_balance == 80


@pytest.mark.asyncio
async def test_rejected_withdrawal_refunds_won_balance(wallets):
    # Model an already-approved historical deposit without adding principal
    # to this focused refund scenario.
    await wallets.get_or_create_wallet("player-1")
    await wallets.wallet_repo.update("player-1", {"lifetime_deposited": 500})
    await wallets.credit_payout("player-1", 300, "room-1", funded_by="real")
    txn = await wallets.request_withdrawal("player-1", 200, "telebirr", "Test Player", "0912345678")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.won_balance == 100
    assert wallet.balance == 100

    await wallets.reject_withdrawal(txn.id, "admin-1", note="bad screenshot")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.won_balance == 300
    assert wallet.balance == 300


@pytest.mark.asyncio
async def test_no_deposit_cannot_withdraw_legacy_won_balance(wallets):
    """A historical/misclassified bonus payout cannot be cashed out."""
    wallet = await wallets.get_or_create_wallet("player-1")
    await wallets.wallet_repo.update("player-1", {"balance": 300, "won_balance": 300})

    with pytest.raises(InsufficientBalanceError, match="approved real-money deposit"):
        await wallets.request_withdrawal("player-1", 200, "telebirr", "Test Player", "0912345678")


@pytest.mark.asyncio
async def test_unknown_funding_payout_fails_closed_to_bonus(wallets):
    await wallets.credit_payout("player-1", 250, "room-1", funded_by="unfunded")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.balance == 0
    assert wallet.won_balance == 0
    assert wallet.bonus_balance == 250


@pytest.mark.asyncio
async def test_bonus_win_never_becomes_withdrawable(wallets):
    """Bonus-funded wins stay locked in bonus_balance - they must never
    leak into won_balance regardless of how the rest of the wallet math
    changes."""
    wallet = await wallets.get_or_create_wallet("player-1")
    await wallets.wallet_repo.update("player-1", {"bonus_balance": 50})
    await wallets.credit_payout("player-1", 40, "room-1", funded_by="bonus")

    wallet = await wallets.get_or_create_wallet("player-1")
    assert wallet.bonus_balance == 90
    assert wallet.won_balance == 0
    assert wallet.balance == 0


# ---------------------------------------------------------------------
# merge_wallets - folding a web-only session into a linked Telegram
# account (see /api/link/* + telegram_bot.py's _complete_account_link).
# ---------------------------------------------------------------------

@pytest.mark.asyncio
async def test_merge_wallets_moves_everything_additively(wallets):
    # Web session already has some money in every bucket.
    await wallets.request_deposit("web_abc", 300, "telebirr")
    txn = (await wallets.transaction_repo.list_pending_topups())[0]
    await wallets.approve_topup(txn.id, "admin-1")
    await wallets.credit_payout("web_abc", 150, "room-1", funded_by="real")

    # Telegram account already had its own balance too.
    await wallets.request_deposit("tg_999", 100, "telebirr")
    txn2 = (await wallets.transaction_repo.list_pending_topups())[0]
    await wallets.approve_topup(txn2.id, "admin-1")

    merged = await wallets.merge_wallets("web_abc", "tg_999")

    assert merged.balance == 300 + 150 + 100
    assert merged.won_balance == 150  # only the payout counted as winnings
    assert merged.lifetime_deposited == 300 + 100

    # Source wallet is zeroed out, not deleted.
    source = await wallets.get_or_create_wallet("web_abc")
    assert source.balance == 0
    assert source.won_balance == 0
    assert source.bonus_balance == 0


@pytest.mark.asyncio
async def test_merge_wallets_combines_bonus_balances(wallets):
    await wallets.grant_free_credit_if_eligible("web_abc")  # +50 bonus by default fallback
    merged = await wallets.merge_wallets("web_abc", "tg_999")
    assert merged.bonus_balance == 50
    assert merged.free_credit_granted is True


@pytest.mark.asyncio
async def test_merge_wallets_free_credit_flag_prevents_double_grant(wallets):
    """A player can't farm a second free credit by generating a fresh
    anonymous web session and linking it into an account that already
    got one."""
    await wallets.grant_free_credit_if_eligible("tg_999")  # already has it
    await wallets.merge_wallets("web_new_session", "tg_999")

    merged = await wallets.get_or_create_wallet("tg_999")
    assert merged.free_credit_granted is True
    # Attempting to grant again must be a no-op (already granted).
    result = await wallets.grant_free_credit_if_eligible("tg_999")
    assert result is None


@pytest.mark.asyncio
async def test_merge_wallets_with_nothing_to_move_is_a_cheap_noop(wallets):
    """A brand new, completely empty web session merging in should not
    blow up and should not create bogus transaction records."""
    merged = await wallets.merge_wallets("web_empty", "tg_999")
    assert merged.balance == 0
    assert merged.bonus_balance == 0
    assert merged.won_balance == 0


@pytest.mark.asyncio
async def test_merge_wallets_preserves_destination_existing_funds(wallets):
    await wallets.request_deposit("tg_999", 1000, "telebirr")
    txn = (await wallets.transaction_repo.list_pending_topups())[0]
    await wallets.approve_topup(txn.id, "admin-1")

    merged = await wallets.merge_wallets("web_empty_session", "tg_999")
    assert merged.balance == 1000
