"""
Fruit Slots - a second, independent game living alongside Bingo.

Shares players/wallets for REAL, withdrawable balance (a spin debits and
credits `wallets.balance`/`won_balance` exactly the way a Bingo stake
does), but has its own settings (SlotsSettingsRepository) and its own
promotional bonus ledger (SlotsWalletRepository) - the Bingo
`wallets.bonus_balance` is never read or written by anything in this
module. See supabase/migrations/20260725_add_fruit_slots.sql for the full
rationale.

RNG is server-authoritative, per-cell weighted random draws using
admin-configurable symbol weights - the same "one fair RNG for everyone,
nothing hidden" principle Bingo's draw loop already follows. The payout
table and symbol weights are both admin-tunable at runtime (no redeploy),
and `estimate_rtp()` gives the admin a live, honest readout of what those
numbers actually pay back on average before they save them.
"""
import logging
import random
from typing import Dict, List, Optional, Tuple

from src.models.schemas import (
    MAX_ACTIVE_LINES,
    PARTIAL_MATCH_SYMBOLS,
    SLOT_PAYLINES,
    SLOT_SYMBOLS,
    SLOTS_PRESETS,
    WILD_SYMBOL,
    SlotSpin,
    SlotsSettings,
    SlotsWallet,
    Transaction,
    Wallet,
)
from src.repositories.slot_spin_repository import SlotSpinRepository
from src.repositories.slots_settings_repository import SlotsSettingsRepository
from src.repositories.slots_wallet_repository import SlotsWalletRepository
from src.services.admin_service import AdminService
from src.services.wallet_service import InsufficientBalanceError, InvalidAmountError, WalletService

logger = logging.getLogger(__name__)


class SlotsUnavailableError(Exception):
    """Raised when the game is disabled, or admin_only_mode is on and the
    caller isn't an admin. Message is always safe to show the player."""


class SlotsService:
    def __init__(
        self,
        settings_repo: Optional[SlotsSettingsRepository] = None,
        slots_wallet_repo: Optional[SlotsWalletRepository] = None,
        spin_repo: Optional[SlotSpinRepository] = None,
        wallet_service: Optional[WalletService] = None,
        admin_service: Optional[AdminService] = None,
    ):
        self.settings_repo = settings_repo or SlotsSettingsRepository()
        self.slots_wallets = slots_wallet_repo or SlotsWalletRepository()
        self.spins = spin_repo or SlotSpinRepository()
        self.wallet_service = wallet_service or WalletService()
        self.admin_service = admin_service or AdminService()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    async def get_settings(self) -> SlotsSettings:
        return await self.settings_repo.get_or_create()

    async def update_settings(self, fields: dict) -> SlotsSettings:
        return await self.settings_repo.update(fields)

    @staticmethod
    def estimate_rtp(
        symbol_weights: Dict[str, int], payouts: Dict[str, Dict[str, int]],
        active_lines: int = MAX_ACTIVE_LINES, trials: int = 30_000,
    ) -> float:
        """Estimated long-run return-to-player, as a percentage of total
        wagered, given a set of symbol weights and a payout table -
        computed by simulation rather than a closed-form formula.

        A closed-form calculation is impractical here: wild substitution
        and the shell partial-match rule mean a line's outcome depends on
        the *run* of (symbol-or-wild) starting at column 0, not simple
        independent 3-of-a-kind probabilities, and the two interact (a
        wild can complete either a partial shell run or a full 3-of-a-kind
        of any other symbol). Simulating real spins through the exact same
        `_evaluate_line` used for real money is more accurate than a
        hand-derived formula and can't silently drift from what actually
        gets paid out. Coin bet is irrelevant to the resulting percentage
        (everything scales linearly), so a fixed bet of 10 is used purely
        as an arithmetic anchor.
        """
        total_weight = sum(max(w, 0) for w in symbol_weights.values())
        if total_weight <= 0:
            return 0.0
        symbols = [s for s in SLOT_SYMBOLS if symbol_weights.get(s, 0) > 0]
        weights = [symbol_weights[s] for s in symbols]
        if not symbols:
            return 0.0

        coin_bet = 10
        lines = SLOT_PAYLINES[:active_lines]
        total_wagered = trials * coin_bet * len(lines)
        total_paid = 0
        for _ in range(trials):
            grid = random.choices(symbols, weights=weights, k=9)
            for _name, idxs in lines:
                line_symbols = [grid[i] for i in idxs]
                result = SlotsService._evaluate_line(line_symbols, payouts)
                if result:
                    total_paid += result["multiplier"] * coin_bet
        return round(total_paid / total_wagered * 100, 2) if total_wagered else 0.0

    # ------------------------------------------------------------------
    # Balances
    # ------------------------------------------------------------------

    async def get_or_create_slots_wallet(self, player_id: str) -> SlotsWallet:
        wallet = await self.slots_wallets.get_by_player(player_id)
        if wallet:
            return wallet
        return await self.slots_wallets.create(SlotsWallet(player_id=player_id))

    async def get_balances(self, player_id: str) -> Tuple[Wallet, SlotsWallet]:
        wallet = await self.wallet_service.get_or_create_wallet(player_id)
        slots_wallet = await self.get_or_create_slots_wallet(player_id)
        return wallet, slots_wallet

    # ------------------------------------------------------------------
    # Access gating
    # ------------------------------------------------------------------

    async def assert_can_play(self, telegram_id: str, s: Optional[SlotsSettings] = None) -> SlotsSettings:
        """Raises SlotsUnavailableError with a player-safe message if this
        account can't play right now; otherwise returns the current
        settings (so callers that already need them don't fetch twice)."""
        s = s or await self.get_settings()
        if not s.enabled:
            raise SlotsUnavailableError("Fruit Slots is temporarily unavailable. Please check back soon.")
        if s.admin_only_mode and not await self.admin_service.is_admin(telegram_id):
            raise SlotsUnavailableError("Fruit Slots is still in private testing and isn't open to everyone yet.")
        if s.stop_loss_enabled and hasattr(self.spins, "stats_today"):
            try:
                st = await self.spins.stats_today()
                if hasattr(st, "__await__"):
                    st = await st
                net_loss = st.get("total_paid_out", 0) - st.get("total_wagered", 0)
                if net_loss >= s.daily_loss_limit:
                    raise SlotsUnavailableError("Fruit Slots is temporarily pausing spins for risk maintenance. Check back shortly.")
            except SlotsUnavailableError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("Could not check stop-loss stats for Fruit Slots", exc_info=True)
        return s

    async def apply_preset(self, preset_name: str) -> SlotsSettings:
        if preset_name not in SLOTS_PRESETS:
            raise ValueError(f"Unknown preset {preset_name!r}. Available: {list(SLOTS_PRESETS.keys())}")
        preset_values = SLOTS_PRESETS[preset_name]
        return await self.settings_repo.update(preset_values)

    # ------------------------------------------------------------------
    # First-deposit welcome bonus (called from WalletService.approve_topup)
    # ------------------------------------------------------------------

    async def grant_first_deposit_bonus_if_eligible(
        self, player_id: str, deposit_amount: int, is_first_ever_deposit: bool
    ) -> Optional[Transaction]:
        """Credits a percentage of a player's FIRST-EVER approved deposit
        into their Fruit Slots bonus balance (never Bingo's). No-ops
        silently (returns None) if this isn't their first deposit, the
        bonus is disabled, or the computed amount is zero - none of these
        are error conditions, so approve_topup can call this
        unconditionally on every approval without checking first."""
        if not is_first_ever_deposit:
            return None
        try:
            s = await self.get_settings()
        except Exception:  # noqa: BLE001
            logger.exception("Could not load slots_settings while granting first-deposit bonus")
            return None
        if not s.deposit_bonus_enabled or s.deposit_bonus_percent <= 0:
            return None
        bonus_amount = round(deposit_amount * s.deposit_bonus_percent / 100)
        if bonus_amount <= 0:
            return None

        wallet = await self.get_or_create_slots_wallet(player_id)
        new_bonus = wallet.bonus_balance + bonus_amount
        new_lifetime = wallet.lifetime_bonus_granted + bonus_amount
        await self.slots_wallets.update(
            player_id, {"bonus_balance": new_bonus, "lifetime_bonus_granted": new_lifetime}
        )
        # Recorded in the SAME shared transactions ledger Bingo uses, so
        # this shows up in the admin panel's existing player ledger/Economy
        # lookup for free - no separate audit UI needed.
        return await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="slots_first_deposit_bonus",
                amount=bonus_amount,
                balance_after=new_bonus,
                status="completed",
                note=(
                    f"Fruit Slots welcome bonus: {s.deposit_bonus_percent}% of first deposit "
                    f"({deposit_amount} ETB) - credited to Fruit Slots bonus balance, not withdrawable, "
                    f"not usable in Bingo."
                ),
            )
        )

    # ------------------------------------------------------------------
    # Spin
    # ------------------------------------------------------------------

    def _draw_grid(self, symbol_weights: Dict[str, int]) -> List[str]:
        weighted = [(s, max(symbol_weights.get(s, 0), 0)) for s in SLOT_SYMBOLS]
        symbols = [s for s, w in weighted if w > 0]
        weights = [w for s, w in weighted if w > 0]
        if not symbols:  # a misconfigured all-zero weight table must never crash a spin
            symbols, weights = SLOT_SYMBOLS, [1] * len(SLOT_SYMBOLS)
        return [random.choices(symbols, weights=weights, k=1)[0] for _ in range(9)]

    @staticmethod
    def _evaluate_line(line_symbols: List[str], payouts: Dict[str, Dict[str, int]]) -> Optional[dict]:
        """Port of the reference game's evaluateLine(): line_symbols is
        ordered column 0, 1, 2 (left to right). Three wilds pays the
        wild's own jackpot; otherwise the line pays based on the run of
        (first-non-wild-symbol OR wild) starting at column 0. A
        partial-match symbol (shell, by default) pays
        on a run of 1, 2, or 3; every other symbol needs a full run of 3."""
        wild_count = sum(1 for s in line_symbols if s == WILD_SYMBOL)
        if wild_count == len(line_symbols):
            multiplier = payouts.get(WILD_SYMBOL, {}).get("3")
            if not multiplier:
                return None
            return {"symbol": WILD_SYMBOL, "count": len(line_symbols), "multiplier": multiplier}

        base_symbol = next((s for s in line_symbols if s != WILD_SYMBOL), None)
        if base_symbol is None:
            return None

        count = 0
        for s in line_symbols:
            if s == base_symbol or s == WILD_SYMBOL:
                count += 1
            else:
                break

        symbol_payouts = payouts.get(base_symbol, {})
        if base_symbol in PARTIAL_MATCH_SYMBOLS:
            multiplier = symbol_payouts.get(str(count))
            if not multiplier:
                return None
            return {"symbol": base_symbol, "count": count, "multiplier": multiplier}

        if count < 3:
            return None
        multiplier = symbol_payouts.get("3")
        if not multiplier:
            return None
        return {"symbol": base_symbol, "count": count, "multiplier": multiplier}

    @staticmethod
    def _evaluate(
        grid: List[str], payouts: Dict[str, Dict[str, int]], coin_bet: int, active_lines: int,
    ) -> Tuple[List[dict], int]:
        """Evaluates the first `active_lines` paylines. Each WINNING line
        pays multiplier x coin_bet (not the total stake) - matching the
        reference game exactly, where more active lines means more
        chances to win, not a bigger per-line prize."""
        win_lines: List[dict] = []
        total_payout = 0
        for name, idxs in SLOT_PAYLINES[:active_lines]:
            line_symbols = [grid[i] for i in idxs]
            result = SlotsService._evaluate_line(line_symbols, payouts)
            if result:
                payout = result["multiplier"] * coin_bet
                win_lines.append({
                    "line": name, "symbol": result["symbol"], "count": result["count"],
                    "multiplier": result["multiplier"], "payout": payout,
                })
                total_payout += payout
        return win_lines, total_payout

    async def _debit_stake(self, player_id: str, amount: int) -> Tuple[Wallet, SlotsWallet, str, int, int]:
        """Spends real balance first, then the Fruit Slots bonus balance -
        same spend-priority convention as Bingo's debit_for_stake, just
        split across two separate repositories instead of one wallet's
        two columns. Returns (wallet, slots_wallet, funded_by,
        spend_from_real, spend_from_bonus)."""
        wallet, slots_wallet = await self.get_balances(player_id)
        total_available = wallet.balance + slots_wallet.bonus_balance
        if total_available < amount:
            raise InsufficientBalanceError(
                f"Player {player_id} has {total_available} ETB available for Fruit Slots, needs {amount}"
            )

        spend_real = min(wallet.balance, amount)
        spend_bonus = amount - spend_real
        if spend_bonus == 0:
            funded_by = "real"
        elif spend_real == 0:
            funded_by = "bonus"
        else:
            funded_by = f"mixed:{spend_real}:{spend_bonus}"

        new_balance = wallet.balance - spend_real
        # Spend the deposited portion of real balance before touching
        # won_balance, same protection Bingo gives withdrawable winnings.
        deposited_portion = wallet.balance - wallet.won_balance
        spend_from_deposited = min(deposited_portion, spend_real)
        spend_from_won = spend_real - spend_from_deposited
        new_won = wallet.won_balance - spend_from_won
        new_bonus = slots_wallet.bonus_balance - spend_bonus

        await self.wallet_service.wallet_repo.update(player_id, {"balance": new_balance, "won_balance": new_won})
        if spend_bonus:
            await self.slots_wallets.update(player_id, {"bonus_balance": new_bonus})
        await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="slots_stake",
                amount=-amount,
                balance_after=new_balance,
                status="completed",
                note=f"funded_by={funded_by}",
            )
        )
        wallet.balance, wallet.won_balance = new_balance, new_won
        slots_wallet.bonus_balance = new_bonus
        return wallet, slots_wallet, funded_by, spend_real, spend_bonus

    async def _credit_payout(
        self, player_id: str, payout_amount: int, spend_real: int, spend_bonus: int,
        wallet: Wallet, slots_wallet: SlotsWallet,
    ) -> Tuple[Wallet, SlotsWallet]:
        """Pays winnings back to the SAME pool that funded the spin's
        stake, proportionally for a mixed-funded spin - real winnings go
        to withdrawable balance/won_balance, bonus winnings stay locked
        in the Fruit Slots bonus balance. Mirrors Bingo's credit_payout."""
        if payout_amount <= 0:
            return wallet, slots_wallet
        stake_total = spend_real + spend_bonus
        real_payout = round(payout_amount * spend_real / stake_total) if stake_total else payout_amount
        bonus_payout = payout_amount - real_payout

        new_balance = wallet.balance + real_payout
        new_won = wallet.won_balance + real_payout
        new_bonus = slots_wallet.bonus_balance + bonus_payout

        await self.wallet_service.wallet_repo.update(player_id, {"balance": new_balance, "won_balance": new_won})
        if bonus_payout:
            await self.slots_wallets.update(player_id, {"bonus_balance": new_bonus})
        await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="slots_payout",
                amount=payout_amount,
                balance_after=new_balance,
                status="completed",
                note=f"real={real_payout} bonus={bonus_payout}",
            )
        )
        wallet.balance, wallet.won_balance = new_balance, new_won
        slots_wallet.bonus_balance = new_bonus
        return wallet, slots_wallet

    async def spin(self, player_id: str, telegram_id: str, coin_bet: int, active_lines: int) -> SlotSpin:
        s = await self.assert_can_play(telegram_id)
        if coin_bet not in s.coin_bet_options:
            raise InvalidAmountError(f"Coin bet must be one of: {', '.join(str(c) for c in s.coin_bet_options)}")
        if not (1 <= active_lines <= MAX_ACTIVE_LINES):
            raise InvalidAmountError(f"Active lines must be between 1 and {MAX_ACTIVE_LINES}")
        total_bet = coin_bet * active_lines

        wallet, slots_wallet, funded_by, spend_real, spend_bonus = await self._debit_stake(player_id, total_bet)

        grid = self._draw_grid(s.symbol_weights)
        win_lines, payout_amount = self._evaluate(grid, s.payouts, coin_bet, active_lines)

        wallet, slots_wallet = await self._credit_payout(
            player_id, payout_amount, spend_real, spend_bonus, wallet, slots_wallet
        )

        spin = SlotSpin(
            player_id=player_id,
            coin_bet=coin_bet,
            active_lines=active_lines,
            bet_amount=total_bet,
            funded_by=funded_by,
            grid=grid,
            win_lines=win_lines,
            payout_amount=payout_amount,
            is_win=payout_amount > 0,
            real_balance_after=wallet.balance,
            bonus_balance_after=slots_wallet.bonus_balance,
        )
        return await self.spins.create(spin)

    # ------------------------------------------------------------------
    # History / admin stats
    # ------------------------------------------------------------------

    async def list_player_history(self, player_id: str, limit: int = 30) -> List[SlotSpin]:
        return await self.spins.list_recent(limit=limit, player_id=player_id)

    async def list_recent_spins(self, limit: int = 50) -> List[SlotSpin]:
        return await self.spins.list_recent(limit=limit)

    async def admin_stats(self) -> dict:
        lifetime = await self.spins.stats_summary()
        today = await self.spins.stats_today()
        s = await self.get_settings()
        return {
            "lifetime": lifetime,
            "today": today,
            "estimated_rtp": self.estimate_rtp(s.symbol_weights, s.payouts),
            "admin_only_mode": s.admin_only_mode,
            "enabled": s.enabled,
        }
