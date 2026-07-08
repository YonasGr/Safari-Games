"""Tests for AdminService payment-method management, focused on the
self-healing default logic: missing defaults get created, but an admin's
existing edits to a default (or a deliberate deactivation) must never be
silently overwritten."""
import pytest

from src.models.schemas import PaymentMethod
from src.services.admin_service import AdminService


class FakePaymentMethodRepository:
    def __init__(self):
        self.methods = {}

    async def get(self, method_id):
        return self.methods.get(method_id)

    async def get_by_key(self, key):
        for m in self.methods.values():
            if m.key == key:
                return m
        return None

    async def create(self, method: PaymentMethod):
        self.methods[method.id] = method
        return method

    async def update(self, method_id, fields):
        m = self.methods[method_id]
        for k, v in fields.items():
            setattr(m, k, v)

    async def delete(self, method_id):
        self.methods.pop(method_id, None)

    async def list_all(self):
        return sorted(self.methods.values(), key=lambda m: m.display_order)

    async def list_active(self):
        return [m for m in await self.list_all() if m.active]


class FakeAdminRepository:
    def __init__(self):
        self.admins = {}

    async def get_by_telegram_id(self, telegram_id):
        return self.admins.get(str(telegram_id))

    async def create(self, admin):
        self.admins[admin.telegram_id] = admin
        return admin

    async def delete(self, telegram_id):
        self.admins.pop(str(telegram_id), None)

    async def list_all(self):
        return list(self.admins.values())


class FakeSettingsRepository:
    async def get_or_create(self):
        from src.models.schemas import SystemSettings

        return SystemSettings()

    async def update(self, fields):
        return await self.get_or_create()


@pytest.fixture
def admin_service():
    return AdminService(
        admin_repo=FakeAdminRepository(),
        payment_repo=FakePaymentMethodRepository(),
        settings_repo=FakeSettingsRepository(),
    )


@pytest.mark.asyncio
async def test_ensure_default_payment_methods_creates_all_four(admin_service):
    await admin_service.ensure_default_payment_methods()
    methods = await admin_service.list_payment_methods()
    keys = {m.key for m in methods}
    assert keys == {"telebirr_yonas", "cbe_yonas", "telebirr_temesgen", "cbe_temesgen"}
    for m in methods:
        assert m.account_holder  # never blank/None -> never renders as N/A


@pytest.mark.asyncio
async def test_ensure_default_payment_methods_does_not_overwrite_admin_edits(admin_service):
    await admin_service.ensure_default_payment_methods()
    methods = await admin_service.list_payment_methods()
    telebirr_yonas = next(m for m in methods if m.key == "telebirr_yonas")

    # Admin edits the account number and deactivates it.
    await admin_service.upsert_payment_method(
        method_id=telebirr_yonas.id,
        key="telebirr_yonas",
        name="Telebirr",
        account_info="+251900000000",
        account_holder="Someone Else",
        active=False,
    )

    # Re-running ensure (as happens on every startup) must NOT revert the edit.
    await admin_service.ensure_default_payment_methods()
    methods = await admin_service.list_payment_methods()
    telebirr_yonas = next(m for m in methods if m.key == "telebirr_yonas")
    assert telebirr_yonas.account_info == "+251900000000"
    assert telebirr_yonas.account_holder == "Someone Else"
    assert telebirr_yonas.active is False


@pytest.mark.asyncio
async def test_list_payment_methods_self_heals_only_missing_defaults(admin_service):
    # Simulate a deployment that only ever had the two legacy methods.
    await admin_service.upsert_payment_method(
        key="telebirr_yonas", name="Telebirr", account_info="+251909823587", account_holder="Yonas Girma"
    )
    methods = await admin_service.list_payment_methods()
    keys = {m.key for m in methods}
    # The self-heal in list_payment_methods should have filled in the
    # other three defaults automatically.
    assert keys == {"telebirr_yonas", "cbe_yonas", "telebirr_temesgen", "cbe_temesgen"}


@pytest.mark.asyncio
async def test_deactivated_default_is_not_treated_as_missing(admin_service):
    await admin_service.ensure_default_payment_methods()
    methods = await admin_service.list_payment_methods()
    cbe_temesgen = next(m for m in methods if m.key == "cbe_temesgen")
    await admin_service.upsert_payment_method(
        method_id=cbe_temesgen.id,
        key="cbe_temesgen",
        name="CBE Birr",
        account_info=cbe_temesgen.account_info,
        account_holder=cbe_temesgen.account_holder,
        active=False,
    )

    active_methods = await admin_service.list_payment_methods(active_only=True)
    assert "cbe_temesgen" not in {m.key for m in active_methods}

    all_methods = await admin_service.list_payment_methods(active_only=False)
    assert "cbe_temesgen" in {m.key for m in all_methods}
    # Only one row for cbe_temesgen - it wasn't duplicated by the self-heal.
    assert sum(1 for m in all_methods if m.key == "cbe_temesgen") == 1
