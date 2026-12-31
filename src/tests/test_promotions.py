import pytest

from src.services import promo_rules as rules
from src.services.wallet_service import WalletService
from src.tests.test_wallet_service import (
    FakeSettingsRepository,
    FakeTransactionRepository,
    FakeWalletRepository,
)


def test_winner_lines_are_parsed_and_full_phones_masked():
    winners, errors = rules.parse_winner_list(
        "Yonas girma 5000 ETB +2519********89\n\n1. አበበ ከበደ, 1,200 ብር, 0712 345 678"
    )
    assert errors == []
    assert [(w.name, w.amount, w.phone) for w in winners] == [
        ("Yonas girma", 5000, "+2519********89"),
        ("አበበ ከበደ", 1200, "+2517******78"),
    ]


@pytest.mark.parametrize("line", ["Yonas 5000 +251911223344", "Yonas 0 ETB 0911223344", "Yonas 50 ETB 12345678"])
def test_bad_winner_lines_are_reported(line):
    winners, errors = rules.parse_winner_list(line)
    assert winners == [] and errors[0].startswith("Line 1")


def test_placeholder_typed_in_a_name_is_not_expanded():
    assert rules.render("{name} {phone}", {"name": "{phone}", "phone": "x"}) == "{phone} x"


def test_bonus_amount_threshold_percent_and_cap():
    assert rules.bonus_amount(99, 100, "fixed", 50) == 0
    assert rules.bonus_amount(100, 100, "fixed", 50) == 50
    assert rules.bonus_amount(1000, 100, "percent", 10) == 100
    assert rules.bonus_amount(1000, 100, "percent", 10, cap=30) == 30


class FakePromo:
    def __init__(self):
        self.calls = []

    async def grant_deposit_bonus(self, deposit_id, player_id, amount):
        self.calls.append(deposit_id)
        return {"amount": 50}


@pytest.mark.asyncio
async def test_bonus_is_requested_once_and_never_for_a_lost_claim():
    promo = FakePromo()
    transactions = FakeTransactionRepository()
    wallets = WalletService(FakeWalletRepository(), transactions, FakeSettingsRepository(), promo_service=promo)
    txn = await wallets.request_deposit("tg_1", 200, "telebirr")

    async def lost(*_):
        return False

    real_claim, transactions.claim_pending = transactions.claim_pending, lost
    await wallets.approve_topup(txn.id, "a")
    assert promo.calls == []
    assert (await wallets.get_or_create_wallet("tg_1")).balance == 0

    transactions.claim_pending = real_claim
    approved = await wallets.approve_topup(txn.id, "a")
    await wallets.approve_topup(txn.id, "b")
    assert approved.bonus_grant == {"amount": 50}
    assert promo.calls == [txn.id]


def test_every_admin_command_is_documented():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[2]
    source = (root / "src/bot/admin_commands.py").read_text()
    names = re.findall(r'"(\w+)"', source.split("for name in (")[1].split("):")[0])
    guide = (root / "docs/ADMIN_COMMANDS.md").read_text()
    assert len(names) >= 25
    assert [n for n in names if f"/{n}" not in guide] == []


def test_command_values_keep_their_type():
    from src.bot.admin_commands import parse_value

    assert parse_value("on", False) is True
    assert parse_value("50", 10) == 50
    with pytest.raises(ValueError):
        parse_value("-1", 10)
    with pytest.raises(ValueError):
        parse_value("yes", True)
