"""
Data schemas for Ethio Bingo.

These are plain Pydantic models (not an ORM). The persistence layer stores JSON-compatible values, so
these classes exist purely to give the rest of the codebase typed,
validated objects to work with; `src/repositories` is responsible for
converting to/from the JSON-compatible values stored by PostgreSQL.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Player(BaseModel):
    """A registered Telegram user."""

    id: str = Field(default_factory=new_id)
    telegram_id: str
    display_name: str  # Telegram name - used everywhere, incl. after registration
    avatar_url: Optional[str] = None
    phone_number: Optional[str] = None  # from Telegram's shared-contact button
    # Full/real name used to reconcile payment screenshots. NOT collected at
    # registration (that used to cause drop-off) - it's asked for the first
    # time the player deposits or withdraws, via the wallet flows.
    payment_name: Optional[str] = None
    registration_state: str = "pending_contact"  # pending_contact | complete - sharing
    # contact via the Telegram button is now the only step needed to finish registering.
    # Saved withdrawal destinations, keyed by payment method id, e.g.
    # {"telebirr": "0912345678", "cbe": "1000123456789"}. Players must set
    # these once before they can request a withdrawal via that method.
    withdrawal_accounts: Dict[str, str] = Field(default_factory=dict)
    # When on, the Mini App submits the bingo claim for the player the
    # instant their card completes a valid pattern, without waiting for a
    # manual tap. Purely a client convenience flag, mirrored server-side so
    # it persists across sessions/devices.
    auto_bingo_enabled: bool = False
    referred_by: Optional[str] = None  # telegram_id of the player who invited them
    # Number of referrals that have actually EARNED this player a bonus so
    # far (capped by SystemSettings.max_referrals_per_user - see
    # ReferralService). The full "who invited who" audit trail, including
    # any over-cap/unpaid referrals, lives in the Referral collection.
    referral_count: int = 0
    # Set by a super admin (e.g. via the admin panel) after repeated fraud -
    # most commonly fake/doctored deposit screenshots or claimed amounts
    # that don't match what was actually sent. A banned player is blocked
    # from the bot and the Mini App entirely (see require_admin/_require_
    # player_identity) until unbanned.
    is_banned: bool = False
    ban_reason: Optional[str] = None
    is_bot: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def is_registered(self) -> bool:
        return self.registration_state == "complete"


class GameRoom(BaseModel):
    """A Bingo session on one of the 3 lobby tracks (real_10, real_50,
    bonus). At most one room per TRACK may be active (state in
    {waiting, running}) at any time - the 3 tracks run independently and
    concurrently, but within a track it's still one room at a time. See
    `RoomService`."""

    id: str = Field(default_factory=new_id)
    # Which lobby room this belongs to: "real_10", "real_50", or "bonus".
    # Determines which wallet balance stakes are drawn from (real balance
    # for the real_* tracks, bonus_balance for "bonus") - see
    # WalletService.debit_for_stake's funding_mode. Real and bonus money
    # never share a room, so they can never share a prize pool either.
    track: str = "real_10"
    host_id: Optional[str] = None  # None: system/bot-owned global session
    variant: str = "75"  # only "75" is offered to hosts; kept for the pattern engine
    number_range_min: int = 1
    number_range_max: int = 75
    cards_per_player: int = 4
    pattern: Dict[str, Any] = Field(default_factory=dict)
    # waiting -> running -> ended. There is deliberately no separate
    # "finishing"/"verifying" state anymore: a claim is verified, paid out,
    # and recorded as a single atomic operation (see
    # RoomService.claim_win), so the round can only ever be in exactly one
    # of these three states - there's no in-between window for a client to
    # catch a room in and mishandle.
    state: str = "waiting"
    called_numbers: List[int] = Field(default_factory=list)
    draw_pool: List[int] = Field(default_factory=list)
    # One entry per winner (normally just one - the first valid claim wins
    # the round and ends it). Empty if the round ended with no winner
    # (pool exhausted / inactivity timeout) - see `end_reason`.
    winners: List[Dict[str, Any]] = Field(default_factory=list)
    # Why an "ended" round ended - purely informational/for transparency
    # (e.g. shown in the winner/round-summary screen and admin reports).
    end_reason: Optional[str] = None  # "winner" | "no_winner_pool_exhausted" | "no_winner_inactivity" | None
    # Deprecated, no longer written - kept only for older persisted
    # documents from before this field was retired still deserialize.
    pending_winner: Optional[Dict[str, Any]] = None
    # Once an "ended" round has been explicitly acknowledged (a player
    # clicked "Go to Lobby" - see RoomService.advance_round), this flips to
    # True and the NEXT call to get_or_create_waiting_session() starts a
    # fresh round. Until then, this exact room keeps being "the" session
    # for anyone who polls or reloads, so nobody's celebration screen is
    # ever silently swapped out for an empty lobby.
    advanced: bool = False
    draw_interval: int = 2
    auto_draw: bool = True
    stake_amount: int = 10  # ETB cost to join, deducted from wallet on cartela selection
    prize_pool: int = 0  # sum of stakes collected so far this round
    # How much of `prize_pool` actually came from real (deposited) money
    # vs bonus credit - set once, from every charged card's funded_by, the
    # instant the round starts. This is what any payout must be split
    # against, NOT the winning card's own funding: the whole pot's money
    # is real money's money and bonus credit's money mixed together, and
    # a payout can only ever contain as much real, withdrawable money as
    # actually went into the pot - regardless of whose card happens to
    # win it.
    prize_pool_real: int = 0
    prize_pool_bonus: int = 0
    taken_cartelas: List[int] = Field(default_factory=list)  # cartela numbers already claimed this round
    # Admin-managed threshold. The admin service rejects values below two;
    # this model default keeps new deployments safe.
    min_players_to_start: int = 2
    countdown_seconds: int = 30  # time players get to pick cartelas before auto-start
    # Cartela number range players can pick from.
    cartela_min: int = 1
    cartela_max: int = 250
    # Wall-clock time the countdown began (first cartela reserved this
    # round). Lets the server correctly resume a countdown - or an
    # in-progress draw loop - after a restart, instead of leaving the round
    # stuck forever because the in-memory background task died with the
    # old process.
    countdown_started_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def room_code(self) -> str:
        """Short, human-shareable code derived from the room id."""
        return self.id[:8].upper()


class Card(BaseModel):
    """A single bingo card (cartela) belonging to a player within a session."""

    id: str = Field(default_factory=new_id)
    room_id: str
    owner_id: str
    variant: str
    cartela_number: int  # 1-100, chosen by the player; determines the layout
    grid: List[List[Dict[str, Any]]]
    # Set to "real", "bonus", or a recorded mixed split only when the
    # round charges the stake.  Until then it is deliberately unfunded, so a
    # malformed/legacy card cannot default to a withdrawable payout.
    funded_by: str = "unfunded"
    created_at: datetime = Field(default_factory=utcnow)


class Wallet(BaseModel):
    """A player's play-money balance. Real money never touches the bot -
    admins reconcile top-ups/withdrawals manually against this ledger."""

    id: str = Field(default_factory=new_id)
    player_id: str
    balance: int = 0  # ETB, integer units - all real money (deposited + won combined)
    # Subset of `balance` that came from game winnings and is therefore
    # withdrawable. Deposited money itself is playable but NOT
    # withdrawable - only winnings are (see WalletService for the
    # enforcement). Invariant: 0 <= won_balance <= balance.
    won_balance: int = 0
    # Promotional balance (registration bonus, etc). Playable just like real
    # balance, but NOT withdrawable - this is disclosed to the player in the
    # UI, not hidden. Keeps the bonus program sustainable without needing to
    # secretly manipulate any player's odds of winning, which this app never
    # does: every draw is the same fair, verifiable RNG for everyone.
    bonus_balance: int = 0
    # Monotonically-increasing lifetime total of approved deposits, for
    # profile-display purposes only (never decreases, never used in any
    # withdrawal/spend calculation).
    lifetime_deposited: int = 0
    free_credit_granted: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Transaction(BaseModel):
    """An audit-logged change to a wallet's balance."""

    id: str = Field(default_factory=new_id)
    player_id: str
    type: str  # top_up_pending | top_up_approved | top_up_rejected | free_credit |
    # game_stake | win_payout | stake_refund | admin_adjustment | withdrawal_pending |
    # withdrawal_approved | withdrawal_rejected
    amount: int  # positive = credit, negative = debit
    balance_after: Optional[int] = None
    status: str = "completed"  # pending | completed | rejected
    payment_method: Optional[str] = None  # payment method id (e.g. "telebirr", "cbe")
    screenshot_file_id: Optional[str] = None  # Telegram file_id (bot-submitted deposits)
    screenshot_url: Optional[str] = None  # served URL (Mini-App-submitted deposits)
    room_id: Optional[str] = None
    admin_id: Optional[str] = None
    note: Optional[str] = None
    # Deposit-specific SMS text and extracted verification URL for duplicate protection.
    sms_text: Optional[str] = None
    payment_verification_url: Optional[str] = None
    # Withdrawal-specific fields (unused for deposits/game transactions).
    legal_name: Optional[str] = None
    withdrawal_address: Optional[str] = None  # phone/account number payout was sent to
    # Where the admin-alert message for this transaction was sent, so it
    # can be edited (buttons removed, resolution shown) no matter whether
    # the transaction actually gets resolved from the bot/group or the web
    # admin panel - both stay in sync on the exact same message.
    notification_chat_id: Optional[str] = None
    notification_message_id: Optional[int] = None
    notification_is_photo: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: Optional[datetime] = None
    # Not stored: set by approve_topup so the caller can message the player.
    bonus_grant: Optional[dict] = Field(default=None, exclude=True)


class PaymentMethod(BaseModel):
    """An admin-managed deposit/withdrawal channel (e.g. Telebirr, CBE Birr).
    Fully editable at runtime by admins - no redeploy needed to change an
    account number or turn a method on/off."""

    id: str = Field(default_factory=new_id)
    key: str  # stable machine key, e.g. "telebirr", "cbe"
    name: str  # display name, e.g. "Telebirr"
    account_info: str  # the number/handle players send money to, e.g. "0909823587"
    account_holder: Optional[str] = None  # name the account is registered under
    instructions: Optional[str] = None  # any extra instructions shown to players
    active: bool = True  # inactive methods are hidden from players
    supports_deposit: bool = True
    supports_withdrawal: bool = True
    display_order: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AdminUser(BaseModel):
    """A Telegram user granted admin access. The super admin (bootstrapped
    from the SUPER_ADMIN_TELEGRAM_ID env var) can add/remove other admins;
    regular admins can approve deposits/withdrawals but cannot manage other
    admins."""

    id: str = Field(default_factory=new_id)
    telegram_id: str
    is_super_admin: bool = False
    added_by: Optional[str] = None  # telegram_id of the admin who added this one
    created_at: datetime = Field(default_factory=utcnow)


class SystemSettings(BaseModel):
    """Singleton document (id is always "global") holding all the runtime-
    tunable knobs a super admin can change without redeploying."""

    id: str = "global"
    stake_amount: int = 10
    free_credit_amount: int = 50
    lobby_countdown_seconds: int = 30
    # Seconds between each ball being drawn once a round starts. This is
    # the SINGLE source of truth for draw pacing - the bot, the Mini App,
    # and every new room all derive it from here (via SettingsRepository),
    # never from a hardcoded constant.
    draw_interval: int = 2
    min_deposit: int = 50
    max_deposit: int = 70000
    min_withdrawal: int = 200
    max_withdrawal: int = 10000
    payout_ratio: float = 0.8  # fraction of the prize pool paid to the winner
    referral_bonus: int = 20  # ETB credited to the REFERRER's bonus balance per successful referral
    max_referrals_per_user: int = 3  # bonus-earning cap; further referrals still tracked, just unpaid
    # Max cartelas a single player may hold in one round (admin-tunable).
    # Passed to every new GameRoom on creation so the frontend constraint
    # is authoritative and there is no separate hardcoded constant.
    cards_per_player: int = 4
    # Minimum players needed for a round to auto-start. Default 5 ensures
    # a lively game; set to 1 for testing via the admin panel.
    min_players_to_start: int = 5
    # Cartela number range players can pick from (1-250 by default).
    # Admin-tunable so the game can be shrunk or expanded without redeploy.
    cartela_min: int = 1
    cartela_max: int = 250
    # Currently unused. Base rule as of this version: a round only ever
    # ends because a player won it - never on a timer, regardless of how
    # long it's been idle. Field kept (rather than removed) purely so
    # existing persisted settings and the admin settings form don't need
    # a migration; the draw loop no longer reads it.
    game_inactivity_timeout_minutes: int = 0
    support_contact: str = "@safari_support_1"
    bot_system_enabled: bool = False  # legacy/global fallback, superseded by per-track fields below
    deposits_enabled: bool = True
    max_bots_to_join: int = 10  # legacy/global fallback, superseded by per-track fields below

    # ------------------------------------------------------------------
    # Per-track settings: the lobby offers 3 independent, concurrently
    # running rooms - a 10 birr real-money room, a 50 birr real-money
    # room, and a bonus-balance-only room. Each is tuned and toggled
    # independently in the admin panel.
    # ------------------------------------------------------------------
    stake_amount_real_10: int = 10  # kept in sync with legacy `stake_amount`
    stake_amount_real_50: int = 50
    stake_amount_bonus: int = 10
    bot_enabled_real_10: bool = False
    bot_enabled_real_50: bool = False
    bot_enabled_bonus: bool = False
    max_bots_real_10: int = 10
    max_bots_real_50: int = 10
    max_bots_bonus: int = 10
    updated_at: datetime = Field(default_factory=utcnow)


class BotPlayer(BaseModel):
    """An automated bot player profile."""

    id: str = Field(default_factory=new_id)
    player_id: str
    display_name: str
    avatar_url: Optional[str] = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    # When this bot last joined a room. None means it has never played.
    # Used to rotate through the full bot pool (least-recently-used
    # first) instead of the same bots tending to get picked every round.
    last_played_at: Optional[datetime] = None


class Referral(BaseModel):
    """One referral relationship: `referrer_id` (internal player id, e.g.
    "tg_123") invited `referred_id`. Created the moment a brand-new
    player's very first /start carries a `ref_<telegram_id>` deep-link
    payload - one record per referred player, regardless of whether it
    ends up earning a bonus (the referrer's per-user cap may already be
    reached). This is the single source of truth for "who invited who" -
    replaces reconstructing it by scanning every player's `referred_by`
    field, which doesn't scale and can't reliably answer "when" or
    "was this one actually paid"."""

    id: str = Field(default_factory=new_id)
    referrer_id: str
    referred_id: str
    bonus_amount: int = 0  # 0 until awarded (or if this referral was over the referrer's cap)
    awarded: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    awarded_at: Optional[datetime] = None


class Claim(BaseModel):
    """A player's claim that they have a winning card."""

    id: str = Field(default_factory=new_id)
    room_id: str
    player_id: str
    card_id: str
    claimed_pattern: str
    status: str = "pending"  # pending | accepted | rejected
    verification_message: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    verified_at: Optional[datetime] = None


class DrawLog(BaseModel):
    """Audit trail of the RNG seed and draw order for a room."""

    id: str = Field(default_factory=new_id)
    room_id: str
    seed: str
    sequence: List[Dict[str, Any]] = Field(default_factory=list)
    final_hash: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)


class LinkCode(BaseModel):
    """A short-lived, one-time code that lets someone using the web
    version outside Telegram (an anonymous `web_<uuid>` session, with no
    initData to verify) prove they own a real Telegram account and
    "log in" as that account going forward. Flow: the web page requests
    a code, the player sends/deep-links it to the bot, the bot verifies
    it and marks this record `linked` - see `/api/link/*` in api/main.py
    and `start_command`'s `link_<code>` payload handling in the bot."""

    id: str = Field(default_factory=new_id)
    code: str
    web_player_id: str
    status: str = "pending"  # pending | linked | expired
    telegram_id: Optional[str] = None
    linked_player_id: Optional[str] = None  # "tg_<telegram_id>" once linked
    session_token: Optional[str] = None  # issued once linked; the web page's new long-lived credential
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: Optional[datetime] = None  # set explicitly at creation (short TTL)


# ============================================================================
# Fruit Slots - a second game, sharing players/wallets (real balance) with
# Bingo but with its own settings and its own promotional bonus ledger. See
# supabase/migrations/20260725_add_fruit_slots.sql for the schema design
# rationale behind keeping these fully separate from the Bingo tables.
#
# Ruleset ported 1:1 from the "Fruit Reels" reference implementation
# (slot-game/ in this repo - a PixiJS/GSAP browser slot machine) so the
# Mini App's visuals can reuse that project's rendering/animation code
# unchanged. The one thing NOT reused from that project is its RNG: there,
# `SlotMachineRNG.generateSpin()` runs in the browser, which is fine for a
# portfolio demo but unusable for real money (anyone can force any result
# via dev tools). Here, the grid is always drawn server-side (see
# SlotsService._draw_grid) and the frontend only plays back an
# already-decided result - same principle as Bingo's server-side draw loop.
# ============================================================================

# The 8 symbols used everywhere (RNG weights, payouts, grid contents) - a
# single source of truth so the backend and frontend can never drift on
# what a valid symbol key is. Named after the actual pixel-art assets in
# slot-game/assets/ (a nautical/treasure theme - the reference game's own
# generic tinted-placeholder spritesheet was swapped out for these once
# it became clear they were the actual intended art, per
# slot-game/assets/screenshot.png). "wheel" (ship's wheel) is the wild:
# it substitutes for any other symbol when matching a line, and three
# wilds on a line is the machine's top jackpot.
SLOT_SYMBOLS = ["rope", "seastar", "lifebuoy", "wheel", "binocular", "chest", "anchor", "shell"]
WILD_SYMBOL = "wheel"
# Symbol keys eligible for a payout at partial (1 or 2 in a row) match, on
# top of the standard 3-in-a-row payout every symbol can win. Only shell,
# per the reference game's "classic cherry rule" (a small, common find
# that still pays something even 1-2 in a row).
PARTIAL_MATCH_SYMBOLS = ["shell"]

# Each payline lists its 3 cell indices IN COLUMN ORDER (col0, col1, col2)
# on a row-major 3x3 grid (0..8):
#   0 1 2
#   3 4 5
#   6 7 8
# Column order matters here (unlike a plain "3 cells match" check) because
# matching is left-to-right: a line's win is determined by the longest run
# of (same symbol OR wild) starting at column 0, matching the reference
# game's evaluateLine() exactly.
SLOT_PAYLINES = [
    ("top", (0, 1, 2)),
    ("middle", (3, 4, 5)),
    ("bottom", (6, 7, 8)),
    ("down_diagonal", (0, 4, 8)),   # col0 row0, col1 row1, col2 row2
    ("up_diagonal", (6, 4, 2)),     # col0 row2, col1 row1, col2 row0
]
MAX_ACTIVE_LINES = len(SLOT_PAYLINES)


class SlotsSettings(BaseModel):
    """Singleton document (id is always "global") for everything Fruit
    Slots-specific - kept entirely separate from Bingo's SystemSettings so
    the two games are tuned independently in the admin panel.

    Betting is coin-bet x active-lines (matching the reference game),
    not a single flat bet amount: a player picks a coin size from
    `coin_bet_options` and how many of the 5 paylines are active
    (1..MAX_ACTIVE_LINES), and each *winning* line pays
    multiplier x coin_bet - the total stake for a spin is
    coin_bet x active_lines.
    """

    id: str = "global"
    enabled: bool = True  # master kill switch, independent of admin_only_mode
    admin_only_mode: bool = True  # while true, only accounts in `admins` may play
    coin_bet_options: List[int] = Field(default_factory=lambda: [5, 10, 20, 50, 100])
    default_coin_bet: int = 10
    default_active_lines: int = 3
    stop_loss_enabled: bool = True  # pauses spins if rolling 24h net loss exceeds limit
    daily_loss_limit: int = 5000  # ETB threshold for stop-loss guard
    deposit_bonus_enabled: bool = True
    deposit_bonus_percent: int = 25  # 0-100; applied to a player's FIRST approved deposit only
    # Per-symbol RNG weight (higher = appears more often).
    symbol_weights: Dict[str, int] = Field(default_factory=lambda: {
        "rope": 18, "seastar": 17, "lifebuoy": 15, "wheel": 7,
        "binocular": 13, "chest": 8, "anchor": 11, "shell": 15,
    })
    payouts: Dict[str, Dict[str, int]] = Field(default_factory=lambda: {
        "rope": {"3": 6},
        "seastar": {"3": 7},
        "lifebuoy": {"3": 9},
        "wheel": {"3": 45},
        "binocular": {"3": 12},
        "chest": {"3": 30},
        "anchor": {"3": 15},
        "shell": {"1": 1, "2": 4, "3": 18},
    })
    updated_at: datetime = Field(default_factory=utcnow)


SLOTS_PRESETS = {
    "standard": {
        "symbol_weights": {"rope": 18, "seastar": 17, "lifebuoy": 15, "wheel": 7, "binocular": 13, "chest": 8, "anchor": 11, "shell": 15},
        "payouts": {"rope": {"3": 6}, "seastar": {"3": 7}, "lifebuoy": {"3": 9}, "wheel": {"3": 45}, "binocular": {"3": 12}, "chest": {"3": 30}, "anchor": {"3": 15}, "shell": {"1": 1, "2": 4, "3": 18}},
    },
    "conservative": {
        "symbol_weights": {"rope": 20, "seastar": 18, "lifebuoy": 16, "wheel": 5, "binocular": 14, "chest": 6, "anchor": 9, "shell": 16},
        "payouts": {"rope": {"3": 5}, "seastar": {"3": 6}, "lifebuoy": {"3": 8}, "wheel": {"3": 35}, "binocular": {"3": 10}, "chest": {"3": 22}, "anchor": {"3": 12}, "shell": {"1": 1, "2": 3, "3": 15}},
    },
    "high_margin": {
        "symbol_weights": {"rope": 22, "seastar": 20, "lifebuoy": 17, "wheel": 4, "binocular": 14, "chest": 5, "anchor": 8, "shell": 17},
        "payouts": {"rope": {"3": 4}, "seastar": {"3": 5}, "lifebuoy": {"3": 7}, "wheel": {"3": 25}, "binocular": {"3": 8}, "chest": {"3": 18}, "anchor": {"3": 10}, "shell": {"1": 1, "2": 2, "3": 12}},
    },
}


class SlotsWallet(BaseModel):
    """A player's Fruit Slots promotional bonus balance - ONLY this. Real,
    withdrawable balance lives on the shared `Wallet` (wallets table) and
    is never duplicated here; see WalletService/SlotsService for how a
    spin's stake and payout are split across the two."""

    id: str = Field(default_factory=new_id)
    player_id: str
    bonus_balance: int = 0
    lifetime_bonus_granted: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SlotSpin(BaseModel):
    """One resolved spin - the Fruit Slots equivalent of a Bingo DrawLog +
    Claim combined into a single audit row, since a spin resolves
    completely and atomically server-side in one request."""

    id: str = Field(default_factory=new_id)
    player_id: str
    coin_bet: int
    active_lines: int
    bet_amount: int  # coin_bet * active_lines - the actual amount debited
    funded_by: str  # "real" | "bonus" | "mixed:<real>:<bonus>"
    grid: List[str]  # 9 symbol keys, row-major
    win_lines: List[Dict[str, Any]] = Field(default_factory=list)
    payout_amount: int = 0
    is_win: bool = False
    real_balance_after: int = 0
    bonus_balance_after: int = 0
    created_at: datetime = Field(default_factory=utcnow)


# ============================================================================
# Keno Master - a third game, sharing players/wallets (real balance) with
# Bingo and Fruit Slots but with its own settings and its own promotional
# bonus ledger. See supabase/migrations/20260727_add_keno.sql for the full
# schema rationale, in particular why the RNG here is NOT the client-side
# time-seeded formula the reference implementation (keno-master.html)
# used - that formula is publicly reproducible for any future round
# before betting even opens, which is unusable for real money. Numbers are
# drawn server-side by KenoService, once per round, the moment the
# betting window for that round closes.
# ============================================================================

KENO_TOTAL_NUMBERS = 80
KENO_DRAW_COUNT = 20
KENO_MAX_PICKS = 10
KENO_MIN_PICKS = 1

# picks-count (as a string, matching the JSONB round-trip) -> {hits: multiplier}.
# Ported from the keno-master.html reference paytable unchanged.
DEFAULT_KENO_PAYOUTS: Dict[str, Dict[str, int]] = {
    "1": {"1": 3},
    "2": {"2": 12},
    "3": {"2": 1, "3": 40},
    "4": {"2": 1, "3": 4, "4": 100},
    "5": {"3": 1, "4": 15, "5": 300},
    "6": {"3": 1, "4": 4, "5": 50, "6": 500},
    "7": {"4": 2, "5": 15, "6": 100, "7": 500},
    "8": {"4": 1, "5": 8, "6": 50, "7": 200, "8": 600},
    "9": {"4": 1, "5": 4, "6": 15, "7": 80, "8": 300, "9": 800},
    "10": {"5": 2, "6": 15, "7": 30, "8": 100, "9": 500, "10": 1000},
}


class KenoSettings(BaseModel):
    """Singleton document (id is always "global") for everything Keno
    Master-specific - kept entirely separate from Bingo's SystemSettings
    and Fruit Slots' SlotsSettings so all three games are tuned
    independently in the admin panel."""

    id: str = "global"
    enabled: bool = True  # master kill switch, independent of admin_only_mode
    admin_only_mode: bool = True  # while true, only accounts in `admins` may play
    bet_options: List[int] = Field(default_factory=lambda: [5, 10, 20, 50, 100])
    default_bet: int = 10
    bet_window_seconds: int = 60
    draw_interval_seconds: int = 2
    result_pause_seconds: int = 6
    max_payout_per_ticket: int = 10000  # maximum win ceiling per ticket (0 for unlimited)
    max_tickets_per_player: int = 5  # maximum tickets a single player can place per round
    stop_loss_enabled: bool = True  # pauses tickets if rolling 24h net loss exceeds limit
    daily_loss_limit: int = 5000  # ETB threshold for stop-loss guard
    deposit_bonus_enabled: bool = True
    deposit_bonus_percent: int = 25  # 0-100; applied to a player's FIRST approved deposit only
    payouts: Dict[str, Dict[str, int]] = Field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_KENO_PAYOUTS.items()})
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def cycle_seconds(self) -> int:
        return self.bet_window_seconds + (KENO_DRAW_COUNT * self.draw_interval_seconds) + self.result_pause_seconds


KENO_PRESETS = {
    "standard": {
        "max_payout_per_ticket": 10000,
        "max_tickets_per_player": 5,
        "payouts": DEFAULT_KENO_PAYOUTS,
    },
    "conservative": {
        "max_payout_per_ticket": 5000,
        "max_tickets_per_player": 3,
        "payouts": {
            "1": {"1": 3},
            "2": {"2": 10},
            "3": {"2": 1, "3": 30},
            "4": {"2": 1, "3": 3, "4": 80},
            "5": {"3": 1, "4": 10, "5": 200},
            "6": {"3": 1, "4": 3, "5": 35, "6": 350},
            "7": {"4": 2, "5": 10, "6": 75, "7": 350},
            "8": {"4": 1, "5": 6, "6": 35, "7": 150, "8": 400},
            "9": {"4": 1, "5": 3, "6": 10, "7": 50, "8": 200, "9": 500},
            "10": {"5": 2, "6": 10, "7": 20, "8": 75, "9": 350, "10": 700},
        },
    },
    "high_margin": {
        "max_payout_per_ticket": 2500,
        "max_tickets_per_player": 2,
        "payouts": {
            "1": {"1": 2},
            "2": {"2": 8},
            "3": {"2": 1, "3": 20},
            "4": {"2": 1, "3": 3, "4": 50},
            "5": {"3": 1, "4": 8, "5": 120},
            "6": {"3": 1, "4": 3, "5": 25, "6": 200},
            "7": {"4": 1, "5": 8, "6": 50, "7": 200},
            "8": {"4": 1, "5": 5, "6": 25, "7": 100, "8": 250},
            "9": {"4": 1, "5": 3, "6": 8, "7": 35, "8": 120, "9": 300},
            "10": {"5": 1, "6": 8, "7": 15, "8": 50, "9": 200, "10": 400},
        },
    },
}


class KenoWallet(BaseModel):
    """A player's Keno Master promotional bonus balance - ONLY this. Real,
    withdrawable balance lives on the shared `Wallet` (wallets table) and
    is never duplicated here."""

    id: str = Field(default_factory=new_id)
    player_id: str
    bonus_balance: int = 0
    lifetime_bonus_granted: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class KenoRound(BaseModel):
    """One shared round. `id` is a deterministic function of time (every
    client polling at the same moment computes/lands on the same id), but
    `drawn_numbers` is generated server-side, once, via a secure RNG - see
    module docstring above."""

    id: int
    drawn_numbers: Optional[List[int]] = None
    settled_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)


class KenoTicket(BaseModel):
    """One reserved ticket - the Keno equivalent of a Fruit Slots SlotSpin,
    except it resolves later (when its round's betting window closes)
    rather than immediately."""

    id: str = Field(default_factory=new_id)
    round_id: int
    player_id: str
    picks: List[int]
    bet_amount: int
    funded_by: str  # "real" | "bonus" | "mixed:<real>:<bonus>"
    hits: Optional[int] = None
    payout_amount: int = 0
    is_win: bool = False
    settled: bool = False
    real_balance_after: Optional[int] = None
    bonus_balance_after: Optional[int] = None
    created_at: datetime = Field(default_factory=utcnow)


# ============================================================================
# Aviator - a fourth game, sharing players/wallets (real balance) with
# Bingo, Fruit Slots, and Keno but with its own settings and no bonus
# ledger of its own (bets are real/bonus-mixed via the same WalletService
# split every other game uses). See
# supabase/migrations/20260806_add_aviator.sql for the full schema
# rationale, in particular the provably-fair commit/reveal shape of
# AviatorRound.
# ============================================================================


class AviatorSettings(BaseModel):
    """Singleton document (id is always "global") for everything Aviator-
    specific - kept entirely separate from Bingo/Slots/Keno settings so
    each game is tuned independently in the admin panel."""

    id: str = "global"
    enabled: bool = True
    admin_only_mode: bool = True
    min_bet: int = 5
    max_bet: int = 1000
    # Long-run house edge baked into the crash-point formula - 4.0 means
    # ~96% RTP. See AviatorService.crash_point for the exact math.
    house_edge_percent: float = 4.0
    betting_window_seconds: float = 6.0
    # multiplier = e^(growth_rate * elapsed_seconds)
    growth_rate: float = 0.15
    max_multiplier_cap: float = 1000.0
    crashed_pause_seconds: float = 3.0
    stop_loss_enabled: bool = True  # pauses bets if rolling 24h net loss exceeds limit
    daily_loss_limit: int = 5000  # ETB threshold for stop-loss guard
    updated_at: datetime = Field(default_factory=utcnow)


AVIATOR_PRESETS = {
    "standard": {
        "house_edge_percent": 4.0,
        "max_multiplier_cap": 1000.0,
        "max_bet": 1000,
    },
    "conservative": {
        "house_edge_percent": 7.0,
        "max_multiplier_cap": 200.0,
        "max_bet": 500,
    },
    "high_margin": {
        "house_edge_percent": 10.0,
        "max_multiplier_cap": 100.0,
        "max_bet": 250,
    },
}


class AviatorRound(BaseModel):
    """One round of the shared global Aviator session - the provably-fair
    audit trail. `server_seed_hash` is published to every client before
    betting closes; `server_seed` is populated only once the round has
    crashed, so a client can recompute sha256(server_seed) against the
    commit and recompute `crash_point` from the same formula, proving the
    result wasn't decided after seeing bets. See
    AviatorService.crash_point / AviatorService.commit_hash."""

    id: str = Field(default_factory=new_id)
    round_number: Optional[int] = None  # DB identity column, set on read
    server_seed_hash: str
    server_seed: Optional[str] = None
    house_edge_percent: float
    growth_rate: float
    crash_point: float
    status: str = "waiting"  # "waiting" | "running" | "crashed"
    started_at: Optional[datetime] = None
    crashed_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)


class AviatorBet(BaseModel):
    """One player's bet in one round - resolves either by the player
    cashing out before the crash (status="won") or by the round crashing
    first (status="lost")."""

    id: str = Field(default_factory=new_id)
    round_id: str
    player_id: str
    stake: int
    bet_slot: int = 1  # 1 or 2 (dual betting support)
    funded_by: str  # "real" | "bonus" | "mixed:<real>:<bonus>"
    auto_cashout_at: Optional[float] = None
    cashed_out_at: Optional[float] = None  # multiplier at cashout
    payout: int = 0
    status: str = "pending"  # "pending" | "won" | "lost"
    created_at: datetime = Field(default_factory=utcnow)
    settled_at: Optional[datetime] = None
