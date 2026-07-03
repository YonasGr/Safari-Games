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
    display_name: str
    avatar_url: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class GameRoom(BaseModel):
    """A Bingo game room/session."""

    id: str = Field(default_factory=new_id)
    host_id: str
    variant: str = "75"  # "75" or "90"
    number_range_min: int = 1
    number_range_max: int = 75
    cards_per_player: int = 1
    pattern: Dict[str, Any] = Field(default_factory=dict)
    state: str = "lobby"  # lobby | running | finished
    called_numbers: List[int] = Field(default_factory=list)
    draw_pool: List[int] = Field(default_factory=list)
    winners: List[Dict[str, Any]] = Field(default_factory=list)
    draw_interval: int = 5
    auto_draw: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @property
    def room_code(self) -> str:
        """Short, human-shareable code derived from the room id."""
        return self.id[:8].upper()


class Card(BaseModel):
    """A single bingo card belonging to a player within a room."""

    id: str = Field(default_factory=new_id)
    room_id: str
    owner_id: str
    variant: str
    grid: List[List[Dict[str, Any]]]
    created_at: datetime = Field(default_factory=utcnow)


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
