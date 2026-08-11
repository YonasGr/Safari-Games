"""
Keno Master - a third, independent game living alongside Bingo and Fruit
Slots.

Shares players/wallets for REAL, withdrawable balance (a ticket debits and
credits `wallets.balance`/`won_balance` exactly the way a Bingo stake or a
Fruit Slots spin does), but has its own settings (KenoSettingsRepository)
and its own promotional bonus ledger (KenoWalletRepository) - the Bingo
`wallets.bonus_balance` and the Fruit Slots `slots_wallets.bonus_balance`
are never read or written by anything in this module.

Round model, ported from the keno-master.html reference implementation
with one deliberate, important change:

  * Every client polling at the same wall-clock moment is in the same
    round (`round_id = floor(now_ms / cycle_ms)`), and the round moves
    through the same betting -> drawing -> result phases on the same
    timer, purely a function of time - this part is unchanged from the
    reference and needs no server push/websocket.

  * UNLIKE the reference, the 20 drawn numbers are NEVER computed by a
    formula the client can reproduce. The reference seeds a PRNG with
    only the round id (itself just derived from time), so anyone reading
    the page source could precompute any future round's winning numbers
    before a single ticket is placed - fatal for real money. Here, the
    draw is generated server-side with a cryptographically secure RNG
    (`secrets.SystemRandom`), exactly once per round, the instant that
    round's betting window closes - see `_advance_round`. Clients only
    ever see numbers for a round after they've already been decided
    server-side and betting on that round is impossible.
"""
import logging
import math
from typing import Dict, List, Optional, Tuple

from src.models.schemas import (
    DEFAULT_KENO_PAYOUTS,
    KENO_DRAW_COUNT,
    KENO_MAX_PICKS,
    KENO_MIN_PICKS,
    KENO_PRESETS,
    KENO_TOTAL_NUMBERS,
    KenoRound,
    KenoSettings,
    KenoTicket,
    KenoWallet,
    Transaction,
    Wallet,
)
from src.repositories.keno_round_repository import KenoRoundRepository
from src.repositories.keno_settings_repository import KenoSettingsRepository
from src.repositories.keno_ticket_repository import KenoTicketRepository
from src.repositories.keno_wallet_repository import KenoWalletRepository
from src.services.admin_service import AdminService
from src.services.wallet_service import InsufficientBalanceError, InvalidAmountError, WalletService

logger = logging.getLogger(__name__)

# A CSPRNG, not the general-purpose `random` module - this is the one
# piece of randomness in this file that decides real payouts, so it must
# never be seedable/predictable the way Python's default Mersenne
# Twister-backed `random` can be under some circumstances.
import secrets as _secrets

_secure_random = _secrets.SystemRandom()


class KenoUnavailableError(Exception):
    """Raised when the game is disabled, or admin_only_mode is on and the
    caller isn't an admin. Message is always safe to show the player."""


class KenoService:
    def __init__(
        self,
        settings_repo: Optional[KenoSettingsRepository] = None,
        keno_wallet_repo: Optional[KenoWalletRepository] = None,
        round_repo: Optional[KenoRoundRepository] = None,
        ticket_repo: Optional[KenoTicketRepository] = None,
        wallet_service: Optional[WalletService] = None,
        admin_service: Optional[AdminService] = None,
    ):
        self.settings_repo = settings_repo or KenoSettingsRepository()
        self.keno_wallets = keno_wallet_repo or KenoWalletRepository()
        self.rounds = round_repo or KenoRoundRepository()
        self.tickets = ticket_repo or KenoTicketRepository()
        self.wallet_service = wallet_service or WalletService()
        self.admin_service = admin_service or AdminService()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    async def get_settings(self) -> KenoSettings:
        return await self.settings_repo.get_or_create()

    async def update_settings(self, fields: dict) -> KenoSettings:
        return await self.settings_repo.update(fields)

    @staticmethod
    def estimate_rtp(payouts: Dict[str, Dict[str, int]], picks_count: int) -> float:
        """Exact (not simulated) return-to-player for a given number of
        picks, as a percentage of the amount wagered on a ticket with
        that many picks. Unlike Fruit Slots' line-based paytable, a Keno
        ticket's outcome has a closed-form distribution - the number of
        hits out of `picks_count` chosen numbers, given
        KENO_DRAW_COUNT drawn out of KENO_TOTAL_NUMBERS, follows the
        hypergeometric distribution exactly - so an exact sum is both
        more accurate and cheaper than Monte Carlo simulation."""
        counts = payouts.get(str(picks_count), {})
        if not counts or picks_count <= 0:
            return 0.0
        total = 0.0
        for hits_str, multiplier in counts.items():
            hits = int(hits_str)
            p = _hypergeometric_pmf(KENO_TOTAL_NUMBERS, KENO_DRAW_COUNT, picks_count, hits)
            total += p * multiplier
        return round(total * 100, 2)

    @staticmethod
    def estimate_rtp_table(payouts: Dict[str, Dict[str, int]]) -> Dict[int, float]:
        return {n: KenoService.estimate_rtp(payouts, n) for n in range(KENO_MIN_PICKS, KENO_MAX_PICKS + 1)}

    # ------------------------------------------------------------------
    # Balances
    # ------------------------------------------------------------------

    async def get_or_create_keno_wallet(self, player_id: str) -> KenoWallet:
        wallet = await self.keno_wallets.get_by_player(player_id)
        if wallet:
            return wallet
        return await self.keno_wallets.create(KenoWallet(player_id=player_id))

    async def get_balances(self, player_id: str) -> Tuple[Wallet, KenoWallet]:
        wallet = await self.wallet_service.get_or_create_wallet(player_id)
        keno_wallet = await self.get_or_create_keno_wallet(player_id)
        return wallet, keno_wallet

    # ------------------------------------------------------------------
    # Access gating
    # ------------------------------------------------------------------

    async def assert_can_play(self, telegram_id: str, s: Optional[KenoSettings] = None) -> KenoSettings:
        s = s or await self.get_settings()
        if not s.enabled:
            raise KenoUnavailableError("Keno Master is temporarily unavailable. Please check back soon.")
        if s.admin_only_mode and not await self.admin_service.is_admin(telegram_id):
            raise KenoUnavailableError("Keno Master is coming soon! We're still putting the finishing touches on it.")
        if s.stop_loss_enabled and hasattr(self.tickets, "stats_today"):
            try:
                st = await self.tickets.stats_today()
                if hasattr(st, "__await__"):
                    st = await st
                net_loss = st.get("total_paid_out", 0) - st.get("total_wagered", 0)
                if net_loss >= s.daily_loss_limit:
                    raise KenoUnavailableError("Keno Master is temporarily pausing bets for risk maintenance. Check back shortly.")
            except KenoUnavailableError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("Could not check stop-loss stats for Keno Master", exc_info=True)
        return s

    async def apply_preset(self, preset_name: str) -> KenoSettings:
        if preset_name not in KENO_PRESETS:
            raise ValueError(f"Unknown preset {preset_name!r}. Available: {list(KENO_PRESETS.keys())}")
        preset_values = KENO_PRESETS[preset_name]
        return await self.settings_repo.update(preset_values)

    # ------------------------------------------------------------------
    # First-deposit welcome bonus (called from WalletService.approve_topup)
    # ------------------------------------------------------------------

    async def grant_first_deposit_bonus_if_eligible(
        self, player_id: str, deposit_amount: int, is_first_ever_deposit: bool
    ) -> Optional[Transaction]:
        """Credits a percentage of a player's FIRST-EVER approved deposit
        into their Keno bonus balance (never Bingo's, never Fruit Slots').
        No-ops silently if this isn't their first deposit, the bonus is
        disabled, or the computed amount is zero."""
        if not is_first_ever_deposit:
            return None
        try:
            s = await self.get_settings()
        except Exception:  # noqa: BLE001
            logger.exception("Could not load keno_settings while granting first-deposit bonus")
            return None
        if not s.deposit_bonus_enabled or s.deposit_bonus_percent <= 0:
            return None
        bonus_amount = round(deposit_amount * s.deposit_bonus_percent / 100)
        if bonus_amount <= 0:
            return None

        wallet = await self.get_or_create_keno_wallet(player_id)
        new_bonus = wallet.bonus_balance + bonus_amount
        new_lifetime = wallet.lifetime_bonus_granted + bonus_amount
        await self.keno_wallets.update(
            player_id, {"bonus_balance": new_bonus, "lifetime_bonus_granted": new_lifetime}
        )
        return await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="keno_first_deposit_bonus",
                amount=bonus_amount,
                balance_after=new_bonus,
                status="completed",
                note=(
                    f"Keno Master welcome bonus: {s.deposit_bonus_percent}% of first deposit "
                    f"({deposit_amount} ETB) - credited to Keno bonus balance, not withdrawable, "
                    f"not usable in Bingo or Fruit Slots."
                ),
            )
        )

    # ------------------------------------------------------------------
    # Round timing (pure function of time + settings, no DB needed)
    # ------------------------------------------------------------------

    def round_info(self, s: KenoSettings, now_ms: Optional[int] = None) -> dict:
        import time as _time

        now_ms = now_ms if now_ms is not None else int(_time.time() * 1000)
        bet_window_ms = s.bet_window_seconds * 1000
        draw_duration_ms = KENO_DRAW_COUNT * s.draw_interval_seconds * 1000
        cycle_ms = bet_window_ms + draw_duration_ms + s.result_pause_seconds * 1000
        round_id = now_ms // cycle_ms
        elapsed = now_ms % cycle_ms
        if elapsed < bet_window_ms:
            phase, remaining_ms = "betting", bet_window_ms - elapsed
        elif elapsed < bet_window_ms + draw_duration_ms:
            phase, remaining_ms = "drawing", bet_window_ms + draw_duration_ms - elapsed
        else:
            phase, remaining_ms = "result", cycle_ms - elapsed
        balls_revealed = 0
        if phase != "betting":
            balls_revealed = min(
                KENO_DRAW_COUNT,
                max(0, int((elapsed - bet_window_ms) // (s.draw_interval_seconds * 1000)) + 1),
            )
        return {
            "round_id": round_id,
            "phase": phase,
            "remaining_ms": remaining_ms,
            "bet_window_seconds": s.bet_window_seconds,
            "draw_interval_seconds": s.draw_interval_seconds,
            "balls_revealed": balls_revealed,
        }

    # ------------------------------------------------------------------
    # Round lifecycle - generation + settlement
    # ------------------------------------------------------------------

    async def get_or_advance_round(self, round_id: int, phase: str) -> KenoRound:
        """Fetches (creating if needed) the round row. If the round's
        betting window has already closed (phase != "betting") and the
        draw hasn't been generated yet, generates it now via a secure RNG
        and settles every outstanding ticket for the round - guarded so
        this only ever happens once no matter how many concurrent
        pollers hit this at the same instant (see
        KenoRoundRepository.claim_draw)."""
        round_ = await self.rounds.get_or_create(round_id)
        if phase != "betting" and round_.drawn_numbers is None:
            # Preserve the sampled order. Sorting kept the set random but
            # made the live calls appear strictly smallest-to-largest.
            drawn = _secure_random.sample(range(1, KENO_TOTAL_NUMBERS + 1), KENO_DRAW_COUNT)
            won_race = await self.rounds.claim_draw(round_id, drawn)
            if won_race:
                round_.drawn_numbers = drawn
                try:
                    await self._settle_round(round_id, drawn)
                except Exception:  # noqa: BLE001
                    logger.exception("Failed to settle Keno round %s", round_id)
            else:
                round_ = await self.rounds.get(round_id)
        return round_

    async def _settle_round(self, round_id: int, drawn_numbers: List[int]) -> None:
        s = await self.get_settings()
        drawn_set = set(drawn_numbers)
        unsettled = await self.tickets.list_unsettled_for_round(round_id)
        for ticket in unsettled:
            hits = len(set(ticket.picks) & drawn_set)
            multiplier = s.payouts.get(str(len(ticket.picks)), {}).get(str(hits), 0)
            raw_payout = multiplier * ticket.bet_amount if multiplier else 0
            if s.max_payout_per_ticket > 0:
                payout_amount = min(raw_payout, s.max_payout_per_ticket)
            else:
                payout_amount = raw_payout
            spend_real, spend_bonus = _parse_funded_by(ticket.funded_by, ticket.bet_amount)
            wallet, keno_wallet = await self.get_balances(ticket.player_id)
            wallet, keno_wallet = await self._credit_payout(
                ticket.player_id, payout_amount, spend_real, spend_bonus, wallet, keno_wallet
            )
            await self.tickets.mark_settled(
                ticket.id, hits, payout_amount, payout_amount > 0,
                wallet.balance, keno_wallet.bonus_balance,
            )

    # ------------------------------------------------------------------
    # Ticket stake / payout - real-money balance enforcement
    # ------------------------------------------------------------------

    async def _debit_stake(
        self, player_id: str, amount: int, funding_mode: str = "real_only",
    ) -> Tuple[Wallet, KenoWallet, str, int, int]:
        if funding_mode == "real_only":
            wallet = await self.wallet_service.wallet_repo.atomic_debit_real(player_id, amount)
            if not wallet:
                current, _ = await self.get_balances(player_id)
                raise InsufficientBalanceError(
                    f"Player {player_id} has {current.balance} ETB real balance, needs {amount}"
                )
            keno_wallet = await self.get_or_create_keno_wallet(player_id)
            await self.wallet_service.transaction_repo.create(
                Transaction(
                    player_id=player_id,
                    type="keno_stake",
                    amount=-amount,
                    balance_after=wallet.balance,
                    status="completed",
                    note="funded_by=real",
                )
            )
            return wallet, keno_wallet, "real", amount, 0

        wallet, keno_wallet = await self.get_balances(player_id)
        total_available = wallet.balance + keno_wallet.bonus_balance
        if total_available < amount:
            raise InsufficientBalanceError(
                f"Player {player_id} has {total_available} ETB available for Keno, needs {amount}"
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
        deposited_portion = wallet.balance - wallet.won_balance
        spend_from_deposited = min(deposited_portion, spend_real)
        spend_from_won = spend_real - spend_from_deposited
        new_won = wallet.won_balance - spend_from_won
        new_bonus = keno_wallet.bonus_balance - spend_bonus

        await self.wallet_service.wallet_repo.update(player_id, {"balance": new_balance, "won_balance": new_won})
        if spend_bonus:
            await self.keno_wallets.update(player_id, {"bonus_balance": new_bonus})
        await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="keno_stake",
                amount=-amount,
                balance_after=new_balance,
                status="completed",
                note=f"funded_by={funded_by}",
            )
        )
        wallet.balance, wallet.won_balance = new_balance, new_won
        keno_wallet.bonus_balance = new_bonus
        return wallet, keno_wallet, funded_by, spend_real, spend_bonus

    async def _credit_payout(
        self, player_id: str, payout_amount: int, spend_real: int, spend_bonus: int,
        wallet: Wallet, keno_wallet: KenoWallet,
    ) -> Tuple[Wallet, KenoWallet]:
        if payout_amount <= 0:
            return wallet, keno_wallet
        stake_total = spend_real + spend_bonus
        real_payout = round(payout_amount * spend_real / stake_total) if stake_total else payout_amount
        bonus_payout = payout_amount - real_payout

        new_balance = wallet.balance + real_payout
        new_won = wallet.won_balance + real_payout
        new_bonus = keno_wallet.bonus_balance + bonus_payout

        await self.wallet_service.wallet_repo.update(player_id, {"balance": new_balance, "won_balance": new_won})
        if bonus_payout:
            await self.keno_wallets.update(player_id, {"bonus_balance": new_bonus})
        await self.wallet_service.transaction_repo.create(
            Transaction(
                player_id=player_id,
                type="keno_payout",
                amount=payout_amount,
                balance_after=new_balance,
                status="completed",
                note=f"real={real_payout} bonus={bonus_payout}",
            )
        )
        wallet.balance, wallet.won_balance = new_balance, new_won
        keno_wallet.bonus_balance = new_bonus
        return wallet, keno_wallet

    # ------------------------------------------------------------------
    # Placing a ticket
    # ------------------------------------------------------------------

    async def place_ticket(
        self, player_id: str, telegram_id: str, picks: List[int], bet_amount: int,
    ) -> KenoTicket:
        s = await self.assert_can_play(telegram_id)
        info = self.round_info(s)
        if info["phase"] != "betting":
            raise InvalidAmountError("Betting is closed for this round - wait for the next one.")

        round_ = await self.rounds.get_or_create(info["round_id"])
        if round_.drawn_numbers is not None:
            raise InvalidAmountError("Betting is closed for this round - wait for the next one.")

        existing_tickets = await self.tickets.list_for_round_and_player(info["round_id"], player_id)
        if len(existing_tickets) >= s.max_tickets_per_player:
            raise InvalidAmountError(f"Maximum of {s.max_tickets_per_player} tickets allowed per round.")

        picks = sorted(set(picks))
        if not (KENO_MIN_PICKS <= len(picks) <= KENO_MAX_PICKS):
            raise InvalidAmountError(f"Pick between {KENO_MIN_PICKS} and {KENO_MAX_PICKS} unique numbers")
        if any(not (1 <= n <= KENO_TOTAL_NUMBERS) for n in picks):
            raise InvalidAmountError(f"Numbers must be between 1 and {KENO_TOTAL_NUMBERS}")
        if bet_amount not in s.bet_options:
            raise InvalidAmountError(f"Bet must be one of: {', '.join(str(b) for b in s.bet_options)}")

        wallet, keno_wallet, funded_by, _spend_real, _spend_bonus = await self._debit_stake(
            player_id, bet_amount, funding_mode="real_only"
        )

        ticket = KenoTicket(
            round_id=info["round_id"],
            player_id=player_id,
            picks=picks,
            bet_amount=bet_amount,
            funded_by=funded_by,
            real_balance_after=wallet.balance,
            bonus_balance_after=keno_wallet.bonus_balance,
        )
        return await self.tickets.create(ticket)

    # ------------------------------------------------------------------
    # History / admin stats
    # ------------------------------------------------------------------

    async def list_player_history(self, player_id: str, limit: int = 30) -> List[KenoTicket]:
        return await self.tickets.list_recent(limit=limit, player_id=player_id)

    async def list_recent_tickets(self, limit: int = 50, wins_only: bool = False) -> List[KenoTicket]:
        return await self.tickets.list_recent(limit=limit, wins_only=wins_only)

    async def admin_stats(self) -> dict:
        lifetime = await self.tickets.stats_summary()
        today = await self.tickets.stats_today()
        s = await self.get_settings()
        return {
            "lifetime": lifetime,
            "today": today,
            "estimated_rtp": self.estimate_rtp_table(s.payouts),
            "admin_only_mode": s.admin_only_mode,
            "enabled": s.enabled,
        }


def _parse_funded_by(funded_by: str, total: int) -> Tuple[int, int]:
    """Inverse of the "real" | "bonus" | "mixed:<real>:<bonus>" encoding
    used at stake time, so settlement can split a payout back
    proportionally to what actually funded the ticket."""
    if funded_by == "real":
        return total, 0
    if funded_by == "bonus":
        return 0, total
    if funded_by.startswith("mixed:"):
        try:
            _, real_s, bonus_s = funded_by.split(":")
            return int(real_s), int(bonus_s)
        except ValueError:
            pass
    return total, 0


def _log_comb(n: int, r: int) -> float:
    if r < 0 or r > n:
        return float("-inf")
    return math.lgamma(n + 1) - math.lgamma(r + 1) - math.lgamma(n - r + 1)


def _hypergeometric_pmf(total: int, drawn: int, picks: int, hits: int) -> float:
    """P(exactly `hits` of the player's `picks` numbers appear among the
    `drawn` numbers pulled from a pool of `total`) - the exact
    distribution of a Keno ticket's outcome."""
    if hits < 0 or hits > picks or hits > drawn or (picks - hits) > (total - drawn):
        return 0.0
    log_p = _log_comb(picks, hits) + _log_comb(total - picks, drawn - hits) - _log_comb(total, drawn)
    return math.exp(log_p)
