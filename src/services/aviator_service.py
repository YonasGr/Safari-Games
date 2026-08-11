"""Aviator - a provably-fair crash game, a fourth game living alongside
Bingo, Fruit Slots, and Keno.

Shares players/wallets for REAL, withdrawable balance exactly the way a
Bingo stake or Slots spin does (a bet debits `wallets.balance`/
`won_balance`, a cashout credits it back) - there is no separate bonus
ledger for this game.

Round model: ONE shared global round at a time (WAITING -> RUNNING ->
CRASHED -> WAITING...), the same "one live session, everyone sees the
same thing" principle Bingo's draw loop uses. The round loop itself lives
in src/api/main.py (aviator_round_task), the same way auto_draw_task
drives Bingo - this module only holds the game rules, not the scheduler.

Provably fair: before a round opens for betting, a server_seed is drawn
via `secrets.token_hex` (same RNG family DrawEngine already uses) and its
crash point is computed immediately from
HMAC(server_seed, round_id) -> a uniform float -> a heavy-tailed
multiplier. Only sha256(server_seed) - the "commit" - is ever exposed
while the round is waiting or running (see `to_public_dict`). The seed
itself is revealed only after the round has crashed, so any player can
independently recompute the commit hash and the crash point and confirm
the result wasn't chosen after seeing bets.
"""
import hashlib
import hmac
import logging
import math
import secrets
from datetime import datetime
from typing import List, Optional

from src.models.schemas import AVIATOR_PRESETS, AviatorBet, AviatorRound, AviatorSettings, new_id, utcnow
from src.repositories.aviator_bet_repository import AviatorBetRepository
from src.repositories.aviator_round_repository import AviatorRoundRepository
from src.repositories.aviator_settings_repository import AviatorSettingsRepository
from src.services.admin_service import AdminService
from src.services.wallet_service import InsufficientBalanceError, InvalidAmountError, WalletService

logger = logging.getLogger(__name__)


class AviatorUnavailableError(Exception):
    """Raised when the game is disabled, or admin_only_mode is on and the
    caller isn't an admin. Message is always safe to show the player."""


class InvalidRoundStateError(Exception):
    """Raised when an action doesn't fit the round's current phase (e.g.
    betting after WAITING closed, cashing out after CRASHED)."""


class AlreadyBetError(Exception):
    """Raised on a second bet attempt in the same round by the same
    player - one pending bet per player per round, enforced both here
    and by the DB's partial unique index."""


class NoActiveBetError(Exception):
    """Raised when cashing out with no pending bet in the current round."""


class AviatorService:
    def __init__(
        self,
        settings_repo: Optional[AviatorSettingsRepository] = None,
        round_repo: Optional[AviatorRoundRepository] = None,
        bet_repo: Optional[AviatorBetRepository] = None,
        wallet_service: Optional[WalletService] = None,
        admin_service: Optional[AdminService] = None,
    ):
        self.settings_repo = settings_repo or AviatorSettingsRepository()
        self.rounds = round_repo or AviatorRoundRepository()
        self.bets = bet_repo or AviatorBetRepository()
        self.wallet_service = wallet_service or WalletService()
        self.admin_service = admin_service or AdminService()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    async def get_settings(self) -> AviatorSettings:
        return await self.settings_repo.get_or_create()

    async def update_settings(self, fields: dict) -> AviatorSettings:
        return await self.settings_repo.update(fields)

    async def assert_can_play(self, telegram_id: str, s: Optional[AviatorSettings] = None) -> AviatorSettings:
        s = s or await self.get_settings()
        if not s.enabled:
            raise AviatorUnavailableError("Aviator is temporarily unavailable. Please check back soon.")
        tid = str(telegram_id).removeprefix("tg_")
        if s.admin_only_mode and not await self.admin_service.is_admin(tid):
            raise AviatorUnavailableError("Aviator is still in private testing and isn't open to everyone yet.")
        if s.stop_loss_enabled and hasattr(self.bets, "stats_today"):
            try:
                st = await self.bets.stats_today()
                if hasattr(st, "__await__"):
                    st = await st
                net_loss = st.get("total_paid_out", 0) - st.get("total_wagered", 0)
                if net_loss >= s.daily_loss_limit:
                    raise AviatorUnavailableError("Aviator is temporarily pausing bets for risk maintenance. Check back shortly.")
            except AviatorUnavailableError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("Could not check stop-loss stats for Aviator", exc_info=True)
        return s

    async def apply_preset(self, preset_name: str) -> AviatorSettings:
        if preset_name not in AVIATOR_PRESETS:
            raise ValueError(f"Unknown preset {preset_name!r}. Available: {list(AVIATOR_PRESETS.keys())}")
        preset_values = AVIATOR_PRESETS[preset_name]
        return await self.settings_repo.update(preset_values)

    async def admin_stats(self) -> dict:
        lifetime = await self.bets.stats_summary()
        today = await self.bets.stats_today()
        s = await self.get_settings()
        return {
            "lifetime": lifetime,
            "today": today,
            "house_edge_percent": float(s.house_edge_percent),
            "admin_only_mode": s.admin_only_mode,
            "enabled": s.enabled,
        }

    async def list_recent_bets(self, limit: int = 50, wins_only: bool = False) -> List[AviatorBet]:
        return await self.bets.list_recent(limit=limit, wins_only=wins_only)


    # ------------------------------------------------------------------
    # Provably-fair crash point
    # ------------------------------------------------------------------

    @staticmethod
    def commit_hash(server_seed: str) -> str:
        return hashlib.sha256(server_seed.encode()).hexdigest()

    @staticmethod
    def crash_point(server_seed: str, round_id: str, house_edge_percent: float, max_cap: float) -> float:
        """Deterministic, independently-verifiable crash multiplier.

        Anyone with `server_seed` and `round_id` (both revealed after the
        round crashes) can recompute this exact value and confirm it
        matches what was shown - proving the result was fixed BEFORE
        betting closed, not chosen afterward. `r` is uniform on [0, 1);
        mapping it through 1/(1-r) produces the standard heavy-tailed
        crash-multiplier distribution whose long-run average pays back
        (100 - house_edge_percent)% of every unit wagered, matching
        SlotsService.estimate_rtp's role of keeping RTP an honest,
        checkable number rather than a hidden one.
        """
        digest = hmac.new(server_seed.encode(), round_id.encode(), hashlib.sha256).hexdigest()
        r = int(digest[:13], 16) / float(1 << 52)
        if r <= 0:
            return 1.00  # astronomically rare guard against a div-by-zero edge case
        edge = max(0.0, min(house_edge_percent, 100.0)) / 100.0
        raw = (1 - edge) / (1 - r)
        return max(1.00, min(round(raw, 2), max_cap))

    # ------------------------------------------------------------------
    # Round lifecycle - state transitions only; the polling loop that
    # calls these on a timer lives in src/api/main.py (aviator_round_task)
    # ------------------------------------------------------------------

    async def start_round(self, s: Optional[AviatorSettings] = None) -> AviatorRound:
        """Opens a new WAITING round: draws the seed, commits to a crash
        point immediately, but only publishes the hash (see
        `to_public_dict`)."""
        s = s or await self.get_settings()
        round_id = new_id()
        server_seed = secrets.token_hex(32)
        crash = self.crash_point(server_seed, round_id, s.house_edge_percent, s.max_multiplier_cap)
        round_ = AviatorRound(
            id=round_id,
            server_seed_hash=self.commit_hash(server_seed),
            server_seed=server_seed,
            house_edge_percent=s.house_edge_percent,
            growth_rate=s.growth_rate,
            crash_point=crash,
            status="waiting",
        )
        created = await self.rounds.create(round_)
        logger.info(f"Aviator round {round_id} opened, commit={round_.server_seed_hash[:12]}...")
        return created

    async def begin_running(self, round_id: str) -> Optional[AviatorRound]:
        return await self.rounds.update(round_id, {"status": "running", "started_at": utcnow()})

    async def crash_round(self, round_id: str) -> Optional[AviatorRound]:
        """Marks the round crashed and settles every still-pending bet as
        a loss - the seed is now part of the round row already (set at
        creation) and `to_public_dict` will start including it once
        status is "crashed"."""
        round_ = await self.rounds.update(round_id, {"status": "crashed", "crashed_at": utcnow()})
        pending = await self.bets.list_pending_for_round(round_id)
        for bet in pending:
            await self.bets.update(bet.id, {"status": "lost", "payout": 0, "settled_at": utcnow()})
        if pending:
            logger.info(f"Aviator round {round_id} crashed at {round_.crash_point}x, settled {len(pending)} losing bet(s)")
        return round_

    def elapsed_seconds(self, round_: AviatorRound, now: Optional[datetime] = None) -> float:
        if not round_.started_at:
            return 0.0
        now = now or utcnow()
        return max(0.0, (now - round_.started_at).total_seconds())

    def live_multiplier(self, round_: AviatorRound, now: Optional[datetime] = None) -> float:
        """The multiplier at this instant, computed from elapsed wall-clock
        time - never stored or replayed, so it's cheap to call on every
        broadcast tick and can't drift between server and displayed
        value. Clamped to the pre-committed crash point so a slow tick
        can never show a multiplier the round didn't actually reach."""
        elapsed = self.elapsed_seconds(round_, now)
        m = math.exp(round_.growth_rate * elapsed)
        return round(min(m, round_.crash_point), 2)

    def has_crashed(self, round_: AviatorRound, now: Optional[datetime] = None) -> bool:
        return self.live_multiplier(round_, now) >= round_.crash_point

    @staticmethod
    def to_public_dict(round_: AviatorRound) -> dict:
        """What clients are allowed to see. `crash_point` and
        `server_seed` are withheld until the round has actually crashed -
        this is the entire fairness guarantee, so it's centralized here
        rather than left to each call site to remember."""
        data = round_.model_dump(mode="json")
        if round_.status != "crashed":
            data.pop("crash_point", None)
            data.pop("server_seed", None)
        return data

    # ------------------------------------------------------------------
    # Betting
    # ------------------------------------------------------------------

    async def place_bet(
        self, player_id: str, round_: AviatorRound, stake: int, auto_cashout_at: Optional[float] = None, bet_slot: int = 1,
    ) -> AviatorBet:
        if bet_slot not in (1, 2):
            raise InvalidAmountError("Invalid bet slot specified.")
        s = await self.assert_can_play(player_id)
        if round_.status != "waiting":
            raise InvalidRoundStateError("Betting is closed for this round - wait for the next one.")
        if stake < s.min_bet or stake > s.max_bet:
            raise InvalidAmountError(f"Bet must be between {s.min_bet} and {s.max_bet}.")
        if auto_cashout_at is not None and auto_cashout_at < 1.01:
            raise InvalidAmountError("Auto cash-out target must be at least 1.01x.")
        existing = await self.bets.get_pending_for_player(round_.id, player_id, bet_slot=bet_slot)
        if existing:
            raise AlreadyBetError(f"You already have a bet placed for Slot {bet_slot} in this round.")

        wallet, funded_by = await self.wallet_service.debit_for_stake(player_id, stake, round_.id, funding_mode="real_only")
        bet = AviatorBet(
            round_id=round_.id, player_id=player_id, stake=stake, bet_slot=bet_slot,
            funded_by=funded_by, auto_cashout_at=auto_cashout_at,
        )
        return await self.bets.create(bet)

    async def cashout(
        self, player_id: str, round_: AviatorRound, bet_slot: int = 1, bet_id: Optional[str] = None,
    ) -> AviatorBet:
        if round_.status != "running":
            raise InvalidRoundStateError("There's no live round to cash out of right now.")
        
        if bet_id:
            bet = await self.bets.get(bet_id)
            if not bet or bet.player_id != player_id or bet.round_id != round_.id or bet.status != "pending":
                raise NoActiveBetError("Specified bet is not active or invalid.")
        else:
            bet = await self.bets.get_pending_for_player(round_.id, player_id, bet_slot=bet_slot)
            if not bet:
                raise NoActiveBetError("You have no active bet in this round.")
        
        if self.has_crashed(round_):
            raise InvalidRoundStateError("Too late - the plane already crashed.")

        multiplier = self.live_multiplier(round_)
        return await self._settle_win(bet, multiplier)

    async def _settle_win(self, bet: AviatorBet, multiplier: float) -> AviatorBet:
        payout = int(round(bet.stake * multiplier))
        await self.wallet_service.credit_payout(bet.player_id, payout, bet.round_id, funded_by=bet.funded_by)
        return await self.bets.update(
            bet.id, {"status": "won", "cashed_out_at": multiplier, "payout": payout, "settled_at": utcnow()},
        )

    async def process_auto_cashouts(self, round_: AviatorRound) -> List[AviatorBet]:
        """Server-side auto-cashout: called every tick from the round
        loop, same spirit as Bingo's server-side auto-claim in
        auto_draw_task. Settles (as wins) any pending bet whose
        auto_cashout_at target has now been reached, BEFORE the round
        crashes - so a player who set a target gets paid even if they
        never touch the client again."""
        if round_.status != "running":
            return []
        live = self.live_multiplier(round_)
        pending = await self.bets.list_pending_for_round(round_.id)
        settled = []
        for bet in pending:
            if bet.auto_cashout_at is not None and live >= bet.auto_cashout_at and bet.auto_cashout_at < round_.crash_point:
                settled.append(await self._settle_win(bet, bet.auto_cashout_at))
        return settled

    async def get_active_bet(self, round_: AviatorRound, player_id: str, bet_slot: int = 1) -> Optional[AviatorBet]:
        return await self.bets.get_pending_for_player(round_.id, player_id, bet_slot=bet_slot)

    async def get_active_bets(self, round_: AviatorRound, player_id: str) -> List[AviatorBet]:
        return await self.bets.list_pending_for_player(round_.id, player_id)

    async def recent_history(self, limit: int = 20) -> List[float]:
        """Crash points of the last N finished rounds, newest first - for
        the multiplier-history strip in the UI."""
        rounds = await self.rounds.list_recent(limit)
        return [r.crash_point for r in rounds]
