"""
Admin service - everything a super admin needs to run the product without
a redeveloy: manage who else is an admin, edit payment method details
(account numbers, active/inactive), and tune the game/deposit/withdrawal
knobs at runtime.

Identity model: admins are identified by their Telegram numeric user id.
The Mini App sends this id (from Telegram WebApp `initDataUnsafe.user.id`)
on every admin API call; `AdminService.is_admin` / `is_super_admin` gate
access. NOTE: this trusts the client-supplied id - for production, verify
Telegram's `initData` HMAC signature server-side before trusting it. That
verification step is not implemented here and should be added before
going live with real money.
"""
from typing import List, Optional

from src.core.config import settings as env_settings
from src.models.schemas import AdminUser, PaymentMethod, SystemSettings
from src.repositories import AdminRepository, PaymentMethodRepository, SettingsRepository


class NotSuperAdminError(Exception):
    pass


class AdminService:
    def __init__(
        self,
        admin_repo: Optional[AdminRepository] = None,
        payment_repo: Optional[PaymentMethodRepository] = None,
        settings_repo: Optional[SettingsRepository] = None,
    ):
        self.admins = admin_repo or AdminRepository()
        self.payments = payment_repo or PaymentMethodRepository()
        self.settings_repo = settings_repo or SettingsRepository()

    # ------------------------------------------------------------------
    # Bootstrap / lookup
    # ------------------------------------------------------------------

    async def ensure_super_admin_bootstrapped(self) -> None:
        """Called once at startup. If SUPER_ADMIN_TELEGRAM_ID is set and
        that id has no admin record yet, create one as super admin. Safe
        to call every startup - it's a no-op once bootstrapped."""
        telegram_id = env_settings.super_admin_telegram_id
        if not telegram_id:
            return
        existing = await self.admins.get_by_telegram_id(str(telegram_id))
        if existing:
            if not existing.is_super_admin:
                existing.is_super_admin = True
                await self.admins.create(existing)
            return
        await self.admins.create(AdminUser(telegram_id=str(telegram_id), is_super_admin=True))

    async def get_admin(self, telegram_id: str) -> Optional[AdminUser]:
        return await self.admins.get_by_telegram_id(str(telegram_id))

    async def is_admin(self, telegram_id: str) -> bool:
        if telegram_id and int(telegram_id) in env_settings.admin_ids:
            return True  # legacy env-based admins still honored
        return (await self.get_admin(telegram_id)) is not None

    async def is_super_admin(self, telegram_id: str) -> bool:
        admin = await self.get_admin(telegram_id)
        return bool(admin and admin.is_super_admin)

    # ------------------------------------------------------------------
    # Admin management (super admin only)
    # ------------------------------------------------------------------

    async def list_admins(self) -> List[AdminUser]:
        return await self.admins.list_all()

    async def add_admin(self, requester_telegram_id: str, new_admin_telegram_id: str) -> AdminUser:
        if not await self.is_super_admin(requester_telegram_id):
            raise NotSuperAdminError("Only the super admin can add other admins")
        return await self.admins.create(
            AdminUser(telegram_id=str(new_admin_telegram_id), added_by=str(requester_telegram_id))
        )

    async def remove_admin(self, requester_telegram_id: str, target_telegram_id: str) -> None:
        if not await self.is_super_admin(requester_telegram_id):
            raise NotSuperAdminError("Only the super admin can remove admins")
        target = await self.get_admin(target_telegram_id)
        if target and target.is_super_admin:
            raise NotSuperAdminError("The super admin cannot be removed")
        await self.admins.delete(str(target_telegram_id))

    async def promote_to_super_admin(self, requester_telegram_id: str, target_telegram_id: str) -> AdminUser:
        """Promote an existing admin to super admin. Only the current super
        admin can do this. This is how super adminship is transferred or
        expanded to multiple super admins."""
        if not await self.is_super_admin(requester_telegram_id):
            raise NotSuperAdminError("Only the super admin can promote other admins")
        admin = await self.get_admin(target_telegram_id)
        if not admin:
            # Auto-create admin record if they don't have one yet
            admin = AdminUser(telegram_id=str(target_telegram_id), added_by=str(requester_telegram_id))
        admin.is_super_admin = True
        return await self.admins.create(admin)

    # ------------------------------------------------------------------
    # Payment methods
    # ------------------------------------------------------------------

    async def list_payment_methods(self, active_only: bool = False) -> List[PaymentMethod]:
        all_methods = await self.payments.list_all()
        existing_keys = {m.key for m in all_methods}
        missing = [d for d in self.DEFAULT_PAYMENT_METHODS if d["key"] not in existing_keys]
        if missing:
            # Someone deleted a default (or this is a fresh/partially
            # seeded deployment) - fill in exactly what's missing rather
            # than leaving deposits/withdrawals permanently broken until a
            # redeploy. An admin-deactivated (but not deleted) default is
            # NOT "missing" and is left alone.
            await self.ensure_default_payment_methods()
            all_methods = await self.payments.list_all()
        return [m for m in all_methods if m.active] if active_only else all_methods

    async def upsert_payment_method(
        self,
        key: str,
        name: str,
        account_info: str,
        account_holder: Optional[str] = None,
        instructions: Optional[str] = None,
        active: bool = True,
        supports_deposit: bool = True,
        supports_withdrawal: bool = True,
        display_order: int = 0,
        method_id: Optional[str] = None,
    ) -> PaymentMethod:
        if method_id:
            existing = await self.payments.get(method_id)
        else:
            existing = await self.payments.get_by_key(key)
        fields = dict(
            key=key,
            name=name,
            account_info=account_info,
            account_holder=account_holder,
            instructions=instructions,
            active=active,
            supports_deposit=supports_deposit,
            supports_withdrawal=supports_withdrawal,
            display_order=display_order,
        )
        if existing:
            await self.payments.update(existing.id, fields)
            return await self.payments.get(existing.id)
        method = PaymentMethod(**fields)
        return await self.payments.create(method)

    async def delete_payment_method(self, method_id: str) -> None:
        await self.payments.delete(method_id)

    # The baseline set of payment methods that must always be available to
    # players. Each is only ever CREATED if its key is missing - an admin
    # editing or deactivating one of these later is never overwritten or
    # silently resurrected by this. (To fully remove one, set it inactive
    # from the admin panel rather than deleting it, since deleting would
    # cause it to be re-created on the next restart.)
    DEFAULT_PAYMENT_METHODS = [
        dict(key="telebirr_yonas", name="Telebirr", account_info="+251909823587", account_holder="Yonas Girma", display_order=0),
        dict(key="cbe_yonas", name="CBE Birr", account_info="+251909823587", account_holder="Yonas Girma", display_order=1),
        dict(key="telebirr_temesgen", name="Telebirr", account_info="0924362627", account_holder="Temesgen Girma", display_order=2),
        dict(key="cbe_temesgen", name="CBE Birr", account_info="0924362627", account_holder="Temesgen Girma", display_order=3),
    ]

    async def seed_default_payment_methods_if_empty(self) -> None:
        """Back-compat alias - ensures every baseline payment method
        exists, whether the collection was totally empty or just missing
        one or two entries (e.g. after a new default was added)."""
        await self.ensure_default_payment_methods()

    async def ensure_default_payment_methods(self) -> None:
        existing_keys = {m.key for m in await self.payments.list_all()}
        for defaults in self.DEFAULT_PAYMENT_METHODS:
            if defaults["key"] not in existing_keys:
                await self.upsert_payment_method(**defaults)

    # ------------------------------------------------------------------
    # Runtime settings
    # ------------------------------------------------------------------

    async def get_settings(self) -> SystemSettings:
        return await self.settings_repo.get_or_create()

    async def update_settings(self, requester_telegram_id: str, fields: dict) -> SystemSettings:
        if not await self.is_super_admin(requester_telegram_id):
            raise NotSuperAdminError("Only the super admin can change system settings")
        allowed = {
            "stake_amount",
            "free_credit_amount",
            "lobby_countdown_seconds",
            "draw_interval",
            "min_deposit",
            "max_deposit",
            "min_withdrawal",
            "max_withdrawal",
            "payout_ratio",
            "referral_bonus",
            "max_referrals_per_user",
            "cards_per_player",
            "min_players_to_start",
            "cartela_min",
            "cartela_max",
            "game_inactivity_timeout_minutes",
            "support_contact",
        }
        clean = {k: v for k, v in fields.items() if k in allowed and v is not None}
        return await self.settings_repo.update(clean)
