from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bot.features.feature_settings_store import FeatureSettingsError, FeatureSettingsStore
from bot.features.qcoin_service import (
    QCoinDisabledError,
    QCoinIdempotencyConflict,
    QCoinInsufficientFunds,
    QCoinWalletService,
)


def configured_wallet(tmp_path: Path, *, price: int = 25, duration: int = 30):
    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "enabled", True)
    settings.set("qcoin", "button_pack_10_enabled", True)
    settings.set("qcoin", "button_pack_10_price", price)
    settings.set("qcoin", "button_pack_10_duration_days", duration)
    return QCoinWalletService(tmp_path / "qcoin_wallet.json", settings_store=settings), settings


def seed_wallet(wallet: QCoinWalletService, user_id: int = 7001, amount: int = 100) -> None:
    wallet.credit(
        user_id,
        amount,
        actor_id=9001,
        reason="Stage 10 test credit",
        idempotency_key=f"seed-credit-{user_id}-stage10",
    )


def test_purchase_spends_qcoin_and_grants_ten_button_entitlement_atomically(tmp_path: Path):
    wallet, _ = configured_wallet(tmp_path, price=25, duration=30)
    seed_wallet(wallet)
    now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)

    result = wallet.purchase_button_pack_10(
        7001,
        idempotency_key="purchase-button-pack-7001",
        now=now,
    )

    assert result["price"] == 25
    assert result["balance_after"] == 75
    assert datetime.fromisoformat(result["expires_at"]) == now + timedelta(days=30)
    assert wallet.has_active_button_pack(7001, now=now) is True
    assert wallet.balance(7001) == 75

    purchase_rows = [
        row for row in wallet.history(7001, limit=20)
        if row["type"] == "purchase_button_pack_10"
    ]
    assert len(purchase_rows) == 1
    assert purchase_rows[0]["delta"] == -25


def test_purchase_is_idempotent_and_does_not_double_charge(tmp_path: Path):
    wallet, _ = configured_wallet(tmp_path, price=17)
    seed_wallet(wallet)
    now = datetime(2026, 12, 19, tzinfo=UTC)

    first = wallet.purchase_button_pack_10(
        7001,
        idempotency_key="purchase-idempotency-7001",
        now=now,
    )
    repeated = wallet.purchase_button_pack_10(
        7001,
        idempotency_key="purchase-idempotency-7001",
        now=now + timedelta(minutes=5),
    )

    assert repeated == first
    assert wallet.balance(7001) == 83
    purchase_rows = [
        row for row in wallet.history(7001, limit=20)
        if row["type"] == "purchase_button_pack_10"
    ]
    assert len(purchase_rows) == 1


def test_repurchase_extends_from_current_expiry_instead_of_overwriting_it(tmp_path: Path):
    wallet, _ = configured_wallet(tmp_path, price=10, duration=30)
    seed_wallet(wallet, amount=100)
    now = datetime(2026, 12, 19, tzinfo=UTC)

    first = wallet.purchase_button_pack_10(
        7001,
        idempotency_key="renew-first-button-pack",
        now=now,
    )
    second = wallet.purchase_button_pack_10(
        7001,
        idempotency_key="renew-second-button-pack",
        now=now + timedelta(days=10),
    )

    assert datetime.fromisoformat(second["expires_at"]) == (
        datetime.fromisoformat(first["expires_at"]) + timedelta(days=30)
    )
    assert wallet.balance(7001) == 80


def test_expired_pack_no_longer_grants_premium_capacity(tmp_path: Path):
    wallet, _ = configured_wallet(tmp_path, duration=30)
    seed_wallet(wallet)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    wallet.purchase_button_pack_10(7001, idempotency_key="expired-pack-stage10", now=now)

    assert wallet.has_active_button_pack(7001, now=now + timedelta(days=29, hours=23)) is True
    assert wallet.has_active_button_pack(7001, now=now + timedelta(days=30)) is False


def test_insufficient_balance_does_not_write_purchase_or_entitlement(tmp_path: Path):
    wallet, _ = configured_wallet(tmp_path, price=250)
    seed_wallet(wallet, amount=100)

    with pytest.raises(QCoinInsufficientFunds):
        wallet.purchase_button_pack_10(
            7001,
            idempotency_key="insufficient-button-pack",
            now=datetime(2026, 12, 19, tzinfo=UTC),
        )

    assert wallet.balance(7001) == 100
    assert wallet.has_active_button_pack(7001) is False
    assert not [r for r in wallet.history(7001, limit=20) if r["type"] == "purchase_button_pack_10"]


def test_sales_must_be_explicitly_enabled_and_price_must_be_positive(tmp_path: Path):
    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "enabled", True)
    wallet = QCoinWalletService(tmp_path / "wallet.json", settings_store=settings)

    with pytest.raises(QCoinDisabledError):
        wallet.purchase_button_pack_10(7001, idempotency_key="pack-disabled-sale")

    settings.set("qcoin", "button_pack_10_enabled", True)
    with pytest.raises(ValueError, match="positive integer"):
        wallet.purchase_button_pack_10(7001, idempotency_key="pack-zero-price")


def test_reusing_idempotency_key_after_price_change_is_rejected(tmp_path: Path):
    wallet, settings = configured_wallet(tmp_path, price=20)
    seed_wallet(wallet)
    key = "pack-price-conflict"
    wallet.purchase_button_pack_10(7001, idempotency_key=key)

    settings.set("qcoin", "button_pack_10_price", 21)
    with pytest.raises(QCoinIdempotencyConflict):
        wallet.purchase_button_pack_10(7001, idempotency_key=key)


def test_existing_stage09_wallet_schema_migrates_without_losing_balance_or_ledger(tmp_path: Path):
    settings = FeatureSettingsStore(tmp_path / "settings")
    settings.set("qcoin", "enabled", True)
    path = tmp_path / "old-wallet.json"
    original = {
        "version": 1,
        "wallets": {"7001": {"balance": 56, "updated_at": "2026-12-19T00:00:00+00:00"}},
        "transactions": [
            {
                "id": "legacy-transaction",
                "user_id": 7001,
                "type": "admin_credit",
                "amount": 56,
                "delta": 56,
                "balance_after": 56,
                "actor_id": 9001,
                "counterparty_id": None,
                "reason": "legacy seed",
                "reference": "legacy-reference",
                "created_at": "2026-12-19T00:00:00+00:00",
            }
        ],
        "processed": {},
    }
    path.write_text(json.dumps(original), encoding="utf-8")
    wallet = QCoinWalletService(path, settings_store=settings)

    assert wallet.balance(7001) == 56
    assert wallet.has_active_button_pack(7001) is False
    settings.set("qcoin", "button_pack_10_enabled", True)
    settings.set("qcoin", "button_pack_10_price", 20)
    wallet.purchase_button_pack_10(
        7001,
        idempotency_key="legacy-wallet-add-pack",
        now=datetime(2026, 12, 19, tzinfo=UTC),
    )

    migrated = json.loads(path.read_text(encoding="utf-8"))
    assert migrated["wallets"]["7001"]["balance"] == 36
    assert migrated["transactions"][0]["id"] == "legacy-transaction"
    assert migrated["entitlements"]["7001"]["product"] == "button_pack_10"


def test_qcoin_settings_validate_pack_price_and_duration(tmp_path: Path):
    settings = FeatureSettingsStore(tmp_path / "settings")
    assert settings.get("qcoin")["button_pack_10_enabled"] is False
    assert settings.get("qcoin")["button_pack_10_price"] == 0
    assert settings.set("qcoin", "button_pack_10_price", 500)["button_pack_10_price"] == 500
    duration = settings.set("qcoin", "button_pack_10_duration_days", 90)
    assert duration["button_pack_10_duration_days"] == 90
    with pytest.raises(FeatureSettingsError):
        settings.set("qcoin", "button_pack_10_price", -1)
    with pytest.raises(FeatureSettingsError):
        settings.set("qcoin", "button_pack_10_duration_days", 0)


def test_bad_entitlement_record_is_rejected_without_resetting_wallet(tmp_path: Path):
    settings = FeatureSettingsStore(tmp_path / "settings")
    path = tmp_path / "bad-entitlement.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "wallets": {"7001": {"balance": 42}},
            "transactions": [],
            "processed": {},
            "entitlements": {"7001": {"product": "unknown", "expires_at": "bad"}},
        }),
        encoding="utf-8",
    )
    wallet = QCoinWalletService(path, settings_store=settings)

    with pytest.raises(Exception, match="entitlement record is invalid"):
        wallet.balance(7001)
    assert json.loads(path.read_text(encoding="utf-8"))["wallets"]["7001"]["balance"] == 42
