from unittest.mock import AsyncMock

import pytest

from src.models.schemas import KenoRound, KenoSettings
from src.services import keno_service as keno_module
from src.services.keno_service import KenoService


class FakeRoundRepository:
    def __init__(self):
        self.claimed_numbers = None

    async def get_or_create(self, round_id):
        return KenoRound(id=round_id)

    async def claim_draw(self, round_id, drawn_numbers):
        self.claimed_numbers = drawn_numbers
        return True


def test_keno_default_betting_window_is_60_seconds():
    settings = KenoSettings()
    info = KenoService().round_info(settings, now_ms=0)

    assert settings.bet_window_seconds == 60
    assert info["remaining_ms"] == 60_000


@pytest.mark.asyncio
async def test_draw_preserves_random_sample_order_without_duplicates(monkeypatch):
    sampled_order = [42, 7, 80, 3, 61, 19, 55, 2, 70, 11, 36, 5, 77, 28, 64, 14, 49, 1, 73, 22]
    rounds = FakeRoundRepository()
    service = KenoService(round_repo=rounds)
    service._settle_round = AsyncMock()
    fake_random = type("FakeRandom", (), {"sample": lambda self, population, count: sampled_order.copy()})()
    monkeypatch.setattr(keno_module, "_secure_random", fake_random)

    round_ = await service.get_or_advance_round(123, "drawing")

    assert round_.drawn_numbers == sampled_order
    assert rounds.claimed_numbers == sampled_order
    assert len(set(round_.drawn_numbers)) == len(round_.drawn_numbers) == 20
    assert round_.drawn_numbers != sorted(round_.drawn_numbers)


@pytest.mark.asyncio
async def test_settle_round_clamps_to_max_payout_per_ticket():
    settings = KenoSettings(max_payout_per_ticket=5000)

    class FakeTicket:
        id = "t1"
        player_id = "p1"
        picks = [1, 2, 3]
        bet_amount = 1000
        funded_by = "real"

    class FakeTicketRepo:
        async def list_unsettled_for_round(self, round_id):
            return [FakeTicket()]

        async def mark_settled(self, ticket_id, hits, payout_amount, is_win, real_bal, bonus_bal):
            assert payout_amount == 5000  # Clamped from 40000 (40x * 1000)

    service = KenoService()
    service.get_settings = AsyncMock(return_value=settings)
    service.tickets = FakeTicketRepo()
    service.get_balances = AsyncMock(return_value=(type("W", (), {"balance": 10000, "won_balance": 5000})(), type("KW", (), {"bonus_balance": 0})()))
    service._credit_payout = AsyncMock(return_value=(type("W", (), {"balance": 15000, "won_balance": 10000})(), type("KW", (), {"bonus_balance": 0})()))

    await service._settle_round(1, [1, 2, 3, 4, 5])

