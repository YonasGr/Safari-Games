"""
Data schemas for Ethio Bingo.

These are plain Pydantic models (not an ORM). Firestore is schemaless, so
these classes exist purely to give the rest of the codebase typed,
validated objects to work with; `src/repositories` is responsible for
converting to/from the dictionaries Firestore actually stores.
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
    display_name: str  # Telegram name, used until registration completes
    avatar_url: Optional[str] = None
    phone_number: Optional[str] = None  # from Telegram's shared-contact button
    payment_name: Optional[str] = None  # full name used to reconcile payment screenshots
    registration_state: str = "pending_contact"  # pending_contact | pending_name | complete
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def is_registered(self) -> bool:
        return self.registration_state == "complete"


class GameRoom(BaseModel):
    """The single global Bingo session. Only one may be active
    (state in {waiting, running}) at any time - see `RoomService`."""

    id: str = Field(default_factory=new_id)
    host_id: Optional[str] = None  # None: system/bot-owned global session
    variant: str = "75"  # only "75" is offered to hosts; kept for the pattern engine
    number_range_min: int = 1
    number_range_max: int = 75
    cards_per_player: int = 1
    pattern: Dict[str, Any] = Field(default_factory=dict)
    state: str = "waiting"  # waiting | running | verifying | finished
    called_numbers: List[int] = Field(default_factory=list)
    draw_pool: List[int] = Field(default_factory=list)
    winners: List[Dict[str, Any]] = Field(default_factory=list)
    draw_interval: int = 5
    auto_draw: bool = True
    stake_amount: int = 10  # ETB cost to join, deducted from wallet on cartela selection
    prize_pool: int = 0  # sum of stakes collected so far this round
    taken_cartelas: List[int] = Field(default_factory=list)  # cartela numbers already claimed this round
    min_players_to_start: int = 2
    countdown_seconds: int = 30  # time players get to pick cartelas before auto-start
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
    created_at: datetime = Field(default_factory=utcnow)


class Wallet(BaseModel):
    """A player's play-money balance. Real money never touches the bot -
    admins reconcile top-ups/withdrawals manually against this ledger."""

    id: str = Field(default_factory=new_id)
    player_id: str
    balance: int = 0  # ETB, integer units
    free_credit_granted: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Transaction(BaseModel):
    """An audit-logged change to a wallet's balance."""

    id: str = Field(default_factory=new_id)
    player_id: str
    type: str  # top_up_pending | top_up_approved | top_up_rejected | free_credit |
    # game_stake | win_payout | admin_adjustment
    amount: int  # positive = credit, negative = debit
    balance_after: Optional[int] = None
    status: str = "completed"  # pending | completed | rejected
    payment_method: Optional[str] = None
    screenshot_file_id: Optional[str] = None  # Telegram file_id of the payment screenshot
    room_id: Optional[str] = None
    admin_id: Optional[str] = None
    note: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: Optional[datetime] = None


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
