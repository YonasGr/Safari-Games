"""Unit tests for Stop-Loss Guards and Preset Profiles across Keno, Slots, and Aviator."""
import pytest
from src.models.schemas import KenoSettings, SlotsSettings, AviatorSettings
from src.services.keno_service import KenoService, KenoUnavailableError
from src.services.slots_service import SlotsService, SlotsUnavailableError
from src.services.aviator_service import AviatorService, AviatorUnavailableError


class FakeKenoTicketRepo:
    def __init__(self, net_loss: int = 0):
        self.net_loss = net_loss

    async def stats_today(self):
        return {"total_wagered": 1000, "total_paid_out": 1000 + self.net_loss}


class FakeSlotSpinRepo:
    def __init__(self, net_loss: int = 0):
        self.net_loss = net_loss

    async def stats_today(self):
        return {"total_wagered": 1000, "total_paid_out": 1000 + self.net_loss}


class FakeAviatorBetRepo:
    def __init__(self, net_loss: int = 0):
        self.net_loss = net_loss

    async def stats_today(self):
        return {"total_wagered": 1000, "total_paid_out": 1000 + self.net_loss}


class FakeSettingsRepo:
    def __init__(self, settings):
        self.settings = settings

    async def get_or_create(self):
        return self.settings

    async def update(self, fields):
        for k, v in fields.items():
            setattr(self.settings, k, v)
        return self.settings


class FakeAdminService:
    async def is_admin(self, telegram_id):
        return True


@pytest.mark.asyncio
async def test_keno_stop_loss_blocks_bets_when_limit_exceeded():
    settings = KenoSettings(admin_only_mode=False, stop_loss_enabled=True, daily_loss_limit=500)
    service = KenoService(
        settings_repo=FakeSettingsRepo(settings),
        ticket_repo=FakeKenoTicketRepo(net_loss=600),
        admin_service=FakeAdminService(),
    )
    with pytest.raises(KenoUnavailableError, match="risk maintenance"):
        await service.assert_can_play("12345")


@pytest.mark.asyncio
async def test_keno_apply_preset():
    settings = KenoSettings()
    settings_repo = FakeSettingsRepo(settings)
    service = KenoService(settings_repo=settings_repo, admin_service=FakeAdminService())
    
    updated = await service.apply_preset("high_margin")
    assert updated.max_payout_per_ticket == 2500
    assert updated.max_tickets_per_player == 2


@pytest.mark.asyncio
async def test_slots_stop_loss_blocks_spins_when_limit_exceeded():
    settings = SlotsSettings(admin_only_mode=False, stop_loss_enabled=True, daily_loss_limit=500)
    service = SlotsService(
        settings_repo=FakeSettingsRepo(settings),
        spin_repo=FakeSlotSpinRepo(net_loss=600),
        admin_service=FakeAdminService(),
    )
    with pytest.raises(SlotsUnavailableError, match="risk maintenance"):
        await service.assert_can_play("12345")


@pytest.mark.asyncio
async def test_slots_apply_preset():
    settings = SlotsSettings()
    settings_repo = FakeSettingsRepo(settings)
    service = SlotsService(settings_repo=settings_repo, admin_service=FakeAdminService())

    updated = await service.apply_preset("high_margin")
    assert updated.symbol_weights["wheel"] == 4
    assert updated.payouts["wheel"]["3"] == 25


@pytest.mark.asyncio
async def test_aviator_stop_loss_blocks_bets_when_limit_exceeded():
    settings = AviatorSettings(admin_only_mode=False, stop_loss_enabled=True, daily_loss_limit=500)
    service = AviatorService(
        settings_repo=FakeSettingsRepo(settings),
        bet_repo=FakeAviatorBetRepo(net_loss=600),
        admin_service=FakeAdminService(),
    )
    with pytest.raises(AviatorUnavailableError, match="risk maintenance"):
        await service.assert_can_play("12345")


@pytest.mark.asyncio
async def test_aviator_apply_preset():
    settings = AviatorSettings()
    settings_repo = FakeSettingsRepo(settings)
    service = AviatorService(settings_repo=settings_repo, admin_service=FakeAdminService())

    updated = await service.apply_preset("conservative")
    assert updated.house_edge_percent == 7.0
    assert updated.max_multiplier_cap == 200.0
