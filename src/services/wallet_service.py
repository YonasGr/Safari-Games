"""
Wallet service - all balance changes in the bot go through here, so every
credit/debit is paired with a `Transaction` audit record. No real money is
ever handled in code: top-ups are approved by a human admin after reviewing
a payment screenshot, and withdrawals are handled entirely off-bot by
admins using the ledger as their source of truth.
"""
from typing import List, Optional

from src.core.config import settings
from src.models.schemas import Transaction, Wallet, utcnow
from src.repositories.transaction_repository import TransactionRepository
from src.repositories.wallet_repository import WalletRepository


class InsufficientBalanceError(Exception):
    pass


class TransactionNotFoundError(Exception):
    pass


class WalletService:
    def __init__(
        self,
        wallet_repo: Optional[WalletRepository] = None,
        transaction_repo: Optional[TransactionRepository] = None,
    ):
        self.wallet_repo = wallet_repo or WalletRepository()
        self.transaction_repo = transaction_repo or TransactionRepository()

    async def get_or_create_wallet(self, player_id: str) -> Wallet:
        wallet = await self.wallet_repo.get_by_player(player_id)
        if wallet:
            return wallet
        return await self.wallet_repo.create(Wallet(player_id=player_id))

    async def grant_free_credit_if_eligible(self, player_id: str) -> Optional[Transaction]:
        """First-time-user incentive: a one-off free credit (default 20 ETB,
        enough for two 10 ETB games) so new players can try the game before
        topping up. Only granted once per player."""
        wallet = await self.get_or_create_wallet(player_id)
        if wallet.free_credit_granted:
            return None
        new_balance = wallet.balance + settings.free_credit_amount
        await self.wallet_repo.update(
            player_id, {"balance": new_balance, "free_credit_granted": True}
        )
        return await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="free_credit",
                amount=settings.free_credit_amount,
                balance_after=new_balance,
                status="completed",
                note="First-time free credit",
            )
        )

    async def request_topup(
        self, player_id: str, amount: int, payment_method: str, screenshot_file_id: str
    ) -> Transaction:
        """Player has sent a payment screenshot; balance is NOT changed yet
        - an admin must approve it first."""
        return await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="top_up_pending",
                amount=amount,
                status="pending",
                payment_method=payment_method,
                screenshot_file_id=screenshot_file_id,
            )
        )

    async def approve_topup(self, transaction_id: str, admin_id: str) -> Transaction:
        txn = await self.transaction_repo.get(transaction_id)
        if not txn:
            raise TransactionNotFoundError(transaction_id)
        if txn.status != "pending":
            return txn  # already resolved, avoid double-crediting
        wallet = await self.get_or_create_wallet(txn.player_id)
        new_balance = wallet.balance + txn.amount
        await self.wallet_repo.update(txn.player_id, {"balance": new_balance})
        await self.transaction_repo.update(
            transaction_id,
            {
                "type": "top_up_approved",
                "status": "completed",
                "balance_after": new_balance,
                "admin_id": admin_id,
                "resolved_at": utcnow(),
            },
        )
        txn.type = "top_up_approved"
        txn.status = "completed"
        txn.balance_after = new_balance
        return txn

    async def reject_topup(self, transaction_id: str, admin_id: str, note: str = "") -> Transaction:
        txn = await self.transaction_repo.get(transaction_id)
        if not txn:
            raise TransactionNotFoundError(transaction_id)
        if txn.status != "pending":
            return txn
        await self.transaction_repo.update(
            transaction_id,
            {
                "type": "top_up_rejected",
                "status": "rejected",
                "admin_id": admin_id,
                "note": note,
                "resolved_at": utcnow(),
            },
        )
        txn.type = "top_up_rejected"
        txn.status = "rejected"
        return txn

    async def list_pending_topups(self) -> List[Transaction]:
        return await self.transaction_repo.list_pending_topups()

    async def debit_for_stake(self, player_id: str, amount: int, room_id: str) -> Wallet:
        """Charge the entry stake when a player picks a cartela. Raises if
        balance is insufficient so the caller can reject the join."""
        wallet = await self.get_or_create_wallet(player_id)
        if wallet.balance < amount:
            raise InsufficientBalanceError(
                f"Player {player_id} has {wallet.balance}, needs {amount}"
            )
        new_balance = wallet.balance - amount
        await self.wallet_repo.update(player_id, {"balance": new_balance})
        await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="game_stake",
                amount=-amount,
                balance_after=new_balance,
                status="completed",
                room_id=room_id,
            )
        )
        wallet.balance = new_balance
        return wallet

    async def refund_stake(self, player_id: str, amount: int, room_id: str) -> Wallet:
        """Used if a round is cancelled (e.g. not enough players joined)."""
        wallet = await self.get_or_create_wallet(player_id)
        new_balance = wallet.balance + amount
        await self.wallet_repo.update(player_id, {"balance": new_balance})
        await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="admin_adjustment",
                amount=amount,
                balance_after=new_balance,
                status="completed",
                room_id=room_id,
                note="Stake refund - round cancelled",
            )
        )
        wallet.balance = new_balance
        return wallet

    async def credit_payout(self, player_id: str, amount: int, room_id: str) -> Wallet:
        wallet = await self.get_or_create_wallet(player_id)
        new_balance = wallet.balance + amount
        await self.wallet_repo.update(player_id, {"balance": new_balance})
        await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="win_payout",
                amount=amount,
                balance_after=new_balance,
                status="completed",
                room_id=room_id,
            )
        )
        wallet.balance = new_balance
        return wallet

    async def admin_adjust(self, player_id: str, amount: int, admin_id: str, note: str = "") -> Wallet:
        """Manual balance correction by an admin (e.g. reconciling a
        withdrawal, or a goodwill credit)."""
        wallet = await self.get_or_create_wallet(player_id)
        new_balance = wallet.balance + amount
        await self.wallet_repo.update(player_id, {"balance": new_balance})
        await self.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="admin_adjustment",
                amount=amount,
                balance_after=new_balance,
                status="completed",
                admin_id=admin_id,
                note=note,
            )
        )
        wallet.balance = new_balance
        return wallet
