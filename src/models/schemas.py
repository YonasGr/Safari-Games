"""
Data schemas for Safari Bingo.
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
    display_name: str
    avatar_url: Optional[str] = None
    phone_number: Optional[str] = None
    payment_name: Optional[str] = None
    registration_state: str = "pending_contact" # pending_contact | complete
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def is_registered(self) -> bool:
        return self.registration_state == "complete"


class GameRoom(BaseModel):
    """The single global Bingo session."""

    id: str = Field(default_factory=new_id)
    host_id: Optional[str] = None
    variant: str = "75"
    number_range_min: int = 1
    number_range_max: int = 75
    cards_per_player: int = 1
    pattern: Dict[str, Any] = Field(default_factory=dict)
    state: str = "waiting" # waiting | running | verifying | finished
    called_numbers: List[int] = Field(default_factory=list)
    draw_pool: List[int] = Field(default_factory=list)
    winners: List[Dict[str, Any]] = Field(default_factory=list)
    draw_interval: int = 5
    auto_draw: bool = True
    stake_amount: int = 10
    prize_pool: int = 0
    taken_cartelas: List[int] = Field(default_factory=list)
    min_players_to_start: int = 1
    countdown_seconds: int = 30
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def room_code(self) -> str:
        return self.id[:8].upper()


class Card(BaseModel):
    """A single bingo card (cartela)."""

    id: str = Field(default_factory=new_id)
    room_id: str
    owner_id: str
    variant: str
    cartela_number: int
    grid: List[List[Dict[str, Any]]]
    created_at: datetime = Field(default_factory=utcnow)


class Wallet(BaseModel):
    """A player's balance."""

    id: str = Field(default_factory=new_id)
    player_id: str
    balance: int = 0
    bonus_balance: int = 0
    free_credit_granted: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Transaction(BaseModel):
    """An audit-logged change to a wallet."""

    id: str = Field(default_factory=new_id)
    player_id: str
    type: str # top_up_pending | top_up_approved | free_credit | game_stake | win_payout | withdrawal_pending | etc
    amount: int
    balance_after: Optional[int] = None
    status: str = "completed" # pending | completed | rejected
    payment_method: Optional[str] = None
    is_bonus: bool = False
    screenshot_file_id: Optional[str] = None
    room_id: Optional[str] = None
    admin_id: Optional[str] = None
    note: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: Optional[datetime] = None


class Claim(BaseModel):
    """A player's claim."""

    id: str = Field(default_factory=new_id)
    room_id: str
    player_id: str
    card_id: str
    claimed_pattern: str
    status: str = "pending"
    verification_message: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    verified_at: Optional[datetime] = None


class DrawLog(BaseModel):
    """Audit trail of draws."""

    id: str = Field(default_factory=new_id)
    room_id: str
    seed: str
    sequence: List[Dict[str, Any]] = Field(default_factory=list)
    final_hash: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
