from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.qcoin_service import (
    QCoinDisabledError,
    QCoinError,
    QCoinIdempotencyConflict,
    QCoinInsufficientFunds,
    QCoinLimitError,
    QCoinWalletService,
)


def make_wallet(
    tmp_path: Path, *, enabled: bool = True, transfers: bool = False
) -> QCoinWalletService:
    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "enabled", enabled)
    settings.set("qcoin", "transfer_enabled", transfers)
    if transfers:
        settings.set("qcoin", "daily_transfer_limit", 100)
    return QCoinWalletService(tmp_path / "qcoin.json", settings_store=settings)


def test_wallet_is_disabled_until_owner_enables_it(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path, enabled=False)
    with pytest.raises(QCoinDisabledError):
        wallet.credit(
            1001, 10, actor_id=9001, reason="initial grant",
            idempotency_key="grant-test-0001"
        )
    assert wallet.balance(1001) == 0


def test_owner_credit_and_debit_write_balances_and_ledger(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    credit = wallet.credit(
        1001, 500, actor_id=9001, reason="welcome reward", idempotency_key="grant-user1001-0001"
    )
    debit = wallet.debit(
        1001, 120, actor_id=9001, reason="manual correction", idempotency_key="debit-user1001-01"
    )
    assert credit["balance_after"] == 500
    assert debit["balance_after"] == 380
    assert wallet.balance(1001) == 380
    assert [item["type"] for item in wallet.history(1001)] == ["admin_debit", "admin_credit"]


def test_replayed_credit_is_idempotent_and_different_payload_is_rejected(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    first = wallet.credit(
        1001, 25, actor_id=9001, reason="welcome", idempotency_key="grant-once-user-1001"
    )
    second = wallet.credit(
        1001, 25, actor_id=9001, reason="welcome", idempotency_key="grant-once-user-1001"
    )
    assert first == second
    assert wallet.balance(1001) == 25
    with pytest.raises(QCoinIdempotencyConflict):
        wallet.credit(
            1001, 26, actor_id=9001, reason="changed", idempotency_key="grant-once-user-1001"
        )


def test_debit_and_spend_never_allow_negative_balance(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    with pytest.raises(QCoinInsufficientFunds):
        wallet.debit(
            1001, 1, actor_id=9001, reason="invalid debit", idempotency_key="debit-without-funds"
        )
    with pytest.raises(QCoinInsufficientFunds):
        wallet.spend(
            1001,
            10,
            reason="extra features",
            reference="extra-links",
            idempotency_key="spend-no-funds-01",
        )
    assert wallet.balance(1001) == 0


def test_spend_is_idempotent_and_records_feature_reference(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    wallet.credit(
        1001, 100, actor_id=9001, reason="test credit",
        idempotency_key="credit-user1001-01"
    )
    first = wallet.spend(
        1001, 40, reason="extra button capacity", reference="project:abc",
        idempotency_key="spend-project-abc-01",
    )
    second = wallet.spend(
        1001, 40, reason="extra button capacity", reference="project:abc",
        idempotency_key="spend-project-abc-01",
    )
    assert first == second
    assert wallet.balance(1001) == 60
    assert first["type"] == "spend"


def test_transfer_is_atomic_and_creates_two_ledger_entries(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path, transfers=True)
    wallet.credit(
        1001, 80, actor_id=9001, reason="seed sender",
        idempotency_key="grant-sender-0001"
    )
    result = wallet.transfer(
        1001, 1002, 35, idempotency_key="transfer-1001-to-1002-01", reason="shared project"
    )
    assert wallet.balance(1001) == 45
    assert wallet.balance(1002) == 35
    assert result["outgoing"]["type"] == "transfer_out"
    assert result["incoming"]["type"] == "transfer_in"
    assert result["outgoing"]["reference"] == result["incoming"]["reference"]


def test_transfer_replay_does_not_double_debit(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path, transfers=True)
    wallet.credit(
        1001, 80, actor_id=9001, reason="seed sender",
        idempotency_key="grant-sender-0002"
    )
    args = {
        "sender_id": 1001,
        "recipient_id": 1002,
        "amount": 20,
        "idempotency_key": "transfer-replay-1001-0001",
    }
    first = wallet.transfer(**args)
    second = wallet.transfer(**args)
    assert first == second
    assert wallet.balance(1001) == 60
    assert wallet.balance(1002) == 20


def test_transfer_requires_settings_minimum_and_daily_limit(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path, transfers=False)
    wallet.credit(
        1001, 100, actor_id=9001, reason="seed sender",
        idempotency_key="grant-sender-0003"
    )
    with pytest.raises(QCoinDisabledError):
        wallet.transfer(1001, 1002, 5, idempotency_key="disabled-transfer-001")

    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "transfer_enabled", True)
    settings.set("qcoin", "minimum_transfer", 10)
    settings.set("qcoin", "daily_transfer_limit", 30)
    with pytest.raises(QCoinLimitError, match="Minimum"):
        wallet.transfer(1001, 1002, 5, idempotency_key="under-minimum-001")
    now = datetime(2026, 12, 19, 10, tzinfo=UTC)
    wallet.transfer(1001, 1002, 20, idempotency_key="transfer-cap-first-01", now=now)
    with pytest.raises(QCoinLimitError, match="Daily"):
        wallet.transfer(1001, 1003, 15, idempotency_key="transfer-cap-second-01", now=now)


def test_transfer_rejects_self_and_recipient_balance_overflow(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path, transfers=True)
    with pytest.raises(ValueError, match="yourself"):
        wallet.transfer(1001, 1001, 1, idempotency_key="transfer-self-00001")
    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "max_balance", 100)
    wallet.credit(
        1001, 100, actor_id=9001, reason="sender",
        idempotency_key="grant-overflow-sender"
    )
    wallet.credit(
        1002, 95, actor_id=9001, reason="recipient",
        idempotency_key="grant-overflow-recipient"
    )
    with pytest.raises(QCoinLimitError, match="Recipient"):
        wallet.transfer(1001, 1002, 10, idempotency_key="transfer-overflow-0001")
    assert wallet.balance(1001) == 100
    assert wallet.balance(1002) == 95


def test_credit_respects_max_balance_setting(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    FeatureSettingsStore(tmp_path / "settings").set("qcoin", "max_balance", 50)
    with pytest.raises(QCoinLimitError):
        wallet.credit(
            1001, 51, actor_id=9001, reason="too much",
            idempotency_key="grant-too-much-0001"
        )


def test_corrupt_wallet_file_is_not_replaced(tmp_path: Path) -> None:
    path = tmp_path / "qcoin.json"
    path.write_text("{broken", encoding="utf-8")
    wallet = QCoinWalletService(path, settings_store=FeatureSettingsStore(tmp_path / "settings"))
    before = path.read_bytes()
    with pytest.raises(QCoinError):
        wallet.balance(1001)
    assert path.read_bytes() == before


def test_history_limit_is_bounded(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    with pytest.raises(ValueError):
        wallet.history(1001, limit=1000)


def test_owner_credit_rejects_invalid_integer_values(tmp_path: Path) -> None:
    wallet = make_wallet(tmp_path)
    with pytest.raises(ValueError):
        wallet.credit(
            1001, True, actor_id=9001, reason="bad type",
            idempotency_key="invalid-bool-amount"
        )
