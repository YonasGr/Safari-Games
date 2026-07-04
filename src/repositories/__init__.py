"""Firestore repository layer.

Each repository encapsulates all Firestore reads/writes for one
collection, so the rest of the app (API routes, bot handlers) never
talks to Firestore directly.
"""
from .card_repository import CardRepository
from .claim_repository import ClaimRepository
from .draw_log_repository import DrawLogRepository
from .player_repository import PlayerRepository
from .room_repository import RoomRepository
from .transaction_repository import TransactionRepository
from .wallet_repository import WalletRepository

__all__ = [
    "PlayerRepository",
    "RoomRepository",
    "CardRepository",
    "ClaimRepository",
    "DrawLogRepository",
    "WalletRepository",
    "TransactionRepository",
]
