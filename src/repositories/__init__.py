"""Postgres (Supabase) repository layer.

Each repository encapsulates all reads/writes for one table, so the rest
of the app (API routes, bot handlers) never talks to the database
directly.
"""
from .admin_repository import AdminRepository
from .bot_repository import BotRepository
from .card_repository import CardRepository
from .claim_repository import ClaimRepository
from .draw_log_repository import DrawLogRepository
from .keno_round_repository import KenoRoundRepository
from .keno_settings_repository import KenoSettingsRepository
from .keno_ticket_repository import KenoTicketRepository
from .keno_wallet_repository import KenoWalletRepository
from .link_code_repository import LinkCodeRepository
from .payment_method_repository import PaymentMethodRepository
from .player_repository import PlayerRepository
from .referral_repository import ReferralRepository
from .room_repository import RoomRepository
from .settings_repository import SettingsRepository
from .slot_spin_repository import SlotSpinRepository
from .slots_settings_repository import SlotsSettingsRepository
from .slots_wallet_repository import SlotsWalletRepository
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
    "AdminRepository",
    "PaymentMethodRepository",
    "SettingsRepository",
    "ReferralRepository",
    "LinkCodeRepository",
    "BotRepository",
    "SlotsSettingsRepository",
    "SlotsWalletRepository",
    "SlotSpinRepository",
    "KenoSettingsRepository",
    "KenoWalletRepository",
    "KenoRoundRepository",
    "KenoTicketRepository",
]
