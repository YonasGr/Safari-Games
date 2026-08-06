import pytest
from unittest.mock import AsyncMock, MagicMock

from src.models.schemas import AviatorSettings
from src.services.aviator_service import AviatorService, AviatorUnavailableError


class DummySettingsRepo:
    def __init__(self, admin_only_mode=True, enabled=True):
        self._s = AviatorSettings(admin_only_mode=admin_only_mode, enabled=enabled)

    async def get_or_create(self):
        return self._s

    async def update(self, fields):
        self._s = self._s.model_copy(update=fields)
        return self._s


class DummyAdminService:
    def __init__(self, admin_ids):
        self._admin_ids = set(admin_ids)

    async def is_admin(self, telegram_id: str) -> bool:
        return telegram_id in self._admin_ids


def make_service(admin_ids=None, admin_only_mode=True, enabled=True):
    settings_repo = DummySettingsRepo(admin_only_mode=admin_only_mode, enabled=enabled)
    admin_service = DummyAdminService(admin_ids or [])
    return AviatorService(settings_repo=settings_repo, admin_service=admin_service)


@pytest.mark.asyncio
async def test_aviator_admin_only_mode_blocks_non_admin():
    service = make_service(admin_ids=["999"], admin_only_mode=True)
    with pytest.raises(AviatorUnavailableError):
        await service.assert_can_play("111")
    with pytest.raises(AviatorUnavailableError):
        await service.assert_can_play("tg_111")


@pytest.mark.asyncio
async def test_aviator_admin_only_mode_allows_admin():
    service = make_service(admin_ids=["111"], admin_only_mode=True)
    await service.assert_can_play("111")
    await service.assert_can_play("tg_111")


@pytest.mark.asyncio
async def test_aviator_public_mode_allows_anyone():
    service = make_service(admin_ids=[], admin_only_mode=False)
    await service.assert_can_play("anyone")
    await service.assert_can_play("tg_anyone")


@pytest.mark.asyncio
async def test_aviator_disabled_blocks_even_admins():
    service = make_service(admin_ids=["111"], admin_only_mode=False, enabled=False)
    with pytest.raises(AviatorUnavailableError):
        await service.assert_can_play("111")
