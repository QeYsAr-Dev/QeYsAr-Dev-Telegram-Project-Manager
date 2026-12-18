from datetime import UTC, datetime, timedelta

import pytest

from bot.services.qdiamond_commerce import (
    QDiamondOrderError,
    QDiamondPurchaseOrderStore,
)
from bot.services.qdiamond_tiers import QDiamondTierService


def configured_store(tmp_path):
    tiers = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )

    plans = tiers.get_plans()["plans"]
    plans["diamond_1"]["price"] = 50
    plans["diamond_2"]["price"] = 120
    plans["diamond_3"]["price"] = 250
    tiers.save_plans(plans)

    orders = QDiamondPurchaseOrderStore(
        tmp_path / "orders.json",
        tiers,
    )

    return tiers, orders


def test_order_snapshots_price_duration_and_expiry(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    order = orders.create_order(1001, "diamond_2", now=now)

    assert order["stars_amount"] == 120
    assert order["duration_days"] == 30
    assert order["currency"] == "XTR"
    assert order["status"] == "pending"
    assert datetime.fromisoformat(order["expires_at"]) == now + timedelta(minutes=30)


def test_order_requires_configured_and_enabled_plan(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, orders = configured_store(tmp_path)

    tiers.update_plan("diamond_1", price=None, enabled=True)

    with pytest.raises(QDiamondOrderError):
        orders.create_order(1001, "diamond_1")

    tiers.update_plan("diamond_1", price=50, enabled=False)

    with pytest.raises(QDiamondOrderError):
        orders.create_order(1001, "diamond_1")


def test_precheckout_requires_exact_user_amount_and_currency(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    order = orders.create_order(1001, "diamond_1", now=now)

    assert orders.validate_pre_checkout(
        order["order_id"], 1001, 50, "XTR", now=now
    )

    assert not orders.validate_pre_checkout(
        order["order_id"], 2002, 50, "XTR", now=now
    )

    assert not orders.validate_pre_checkout(
        order["order_id"], 1001, 49, "XTR", now=now
    )

    assert not orders.validate_pre_checkout(
        order["order_id"], 1001, 50, "USD", now=now
    )


def test_expired_order_cannot_pass_precheckout(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    order = orders.create_order(1001, "diamond_1", now=now)

    assert not orders.validate_pre_checkout(
        order["order_id"],
        1001,
        50,
        "XTR",
        now=now + timedelta(minutes=31),
    )


def test_mark_paid_is_idempotent_and_fulfillment_is_persistent(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)
    order = orders.create_order(1001, "diamond_1")

    first = orders.mark_paid(
        order["order_id"], 1001, 50, "telegram-charge-001"
    )

    repeated = orders.mark_paid(
        order["order_id"], 1001, 50, "telegram-charge-001"
    )

    assert first["status"] == "paid"
    assert repeated["telegram_payment_charge_id"] == "telegram-charge-001"

    fulfilled = orders.mark_fulfilled(order["order_id"])
    assert fulfilled["status"] == "fulfilled"
    assert orders.get_order(order["order_id"])["status"] == "fulfilled"


def test_one_telegram_charge_cannot_pay_two_orders(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)

    first = orders.create_order(1001, "diamond_1")
    second = orders.create_order(2002, "diamond_1")

    orders.mark_paid(first["order_id"], 1001, 50, "charge-shared")

    with pytest.raises(QDiamondOrderError):
        orders.mark_paid(second["order_id"], 2002, 50, "charge-shared")


def test_paid_subscription_renews_and_records_transaction_once(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, _ = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    expiry = tiers.activate_paid_subscription(
        1001,
        "diamond_1",
        payment_reference="charge-idempotent",
        order_id="order-001",
        stars_amount=50,
        duration_days=30,
        now=now,
    )

    repeated = tiers.activate_paid_subscription(
        1001,
        "diamond_1",
        payment_reference="charge-idempotent",
        order_id="order-001",
        stars_amount=50,
        duration_days=30,
        now=now + timedelta(days=5),
    )

    assert expiry == now + timedelta(days=30)
    assert repeated == expiry
    assert tiers.get_tier(1001, now=now) == "diamond_1"
    assert len(tiers.get_transactions()) == 1


def test_reused_payment_reference_cannot_change_order_or_amount(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, _ = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    tiers.activate_paid_subscription(
        1001,
        "diamond_1",
        payment_reference="charge-unique",
        order_id="order-unique",
        stars_amount=50,
        duration_days=30,
        now=now,
    )

    with pytest.raises(ValueError):
        tiers.activate_paid_subscription(
            1001,
            "diamond_1",
            payment_reference="charge-unique",
            order_id="other-order",
            stars_amount=50,
            duration_days=30,
            now=now,
        )

    with pytest.raises(ValueError):
        tiers.activate_paid_subscription(
            1001,
            "diamond_1",
            payment_reference="charge-unique",
            order_id="order-unique",
            stars_amount=75,
            duration_days=30,
            now=now,
        )


def test_paid_upgrade_preserves_and_extends_higher_active_tier(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, _ = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    tiers.set_subscription(
        1001,
        "diamond_2",
        now + timedelta(days=10),
    )

    expiry = tiers.activate_paid_subscription(
        1001,
        "diamond_1",
        payment_reference="charge-lower-tier",
        order_id="order-lower-tier",
        stars_amount=50,
        duration_days=30,
        now=now,
    )

    assert tiers.get_tier(1001, now=now) == "diamond_2"
    assert expiry == now + timedelta(days=40)


def test_higher_active_tier_cannot_create_lower_tier_order(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, orders = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    tiers.set_subscription(
        1001,
        "diamond_3",
        now + timedelta(days=10),
    )

    with pytest.raises(QDiamondOrderError):
        orders.create_order(1001, "diamond_1", now=now)


def test_owner_cannot_create_paid_order(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    _, orders = configured_store(tmp_path)

    with pytest.raises(QDiamondOrderError):
        orders.create_order(9001, "diamond_1")


def test_order_cleanup_removes_pending_and_redacts_paid(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)

    pending = orders.create_order(1001, "diamond_1")
    paid = orders.create_order(1001, "diamond_2")

    orders.mark_paid(
        paid["order_id"],
        1001,
        120,
        "charge-redaction",
    )

    assert orders.delete_user_data(1001)
    assert orders.get_order(pending["order_id"]) is None

    redacted = orders.get_order(paid["order_id"])

    assert redacted is not None
    assert redacted["user_id"] is None
    assert redacted["telegram_payment_charge_id"] is None
    assert redacted["redacted"] is True


def test_plan_price_duration_and_enabled_settings_are_validated(tmp_path):
    tiers, _ = configured_store(tmp_path)

    with pytest.raises(ValueError):
        tiers.update_plan("diamond_1", price=-1, enabled=True)

    with pytest.raises(ValueError):
        tiers.update_plan("diamond_1", price=True, enabled=True)

    with pytest.raises(ValueError):
        tiers.update_plan("diamond_1", price=75, enabled=True, duration_days=0)

    tiers.update_plan(
        "diamond_1",
        price=75,
        enabled=False,
        duration_days=45,
    )

    plan = tiers.get_plans()["plans"]["diamond_1"]

    assert plan["price"] == 75
    assert plan["enabled"] is False
    assert plan["duration_days"] == 45


def test_user_transaction_identity_can_be_redacted(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, _ = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    tiers.activate_paid_subscription(
        1001,
        "diamond_1",
        payment_reference="charge-redact-user",
        order_id="order-redact-user",
        stars_amount=50,
        duration_days=30,
        now=now,
    )

    assert tiers.redact_user_transactions(1001)

    transaction = tiers.get_transactions()[0]

    assert transaction["user_id"] is None
    assert transaction["order_id"] is None
    assert transaction["payment_reference"] is None
    assert transaction["redacted"] is True


def test_active_subscriptions_report(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers, _ = configured_store(tmp_path)
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    tiers.set_subscription(
        1001,
        "diamond_2",
        now + timedelta(days=10),
    )

    active = tiers.list_active_subscriptions(now=now)

    assert len(active) == 1
    assert active[0]["user_id"] == 1001
    assert active[0]["tier"] == "diamond_2"


def test_order_report_lists_pending_and_fulfilled_orders(
    tmp_path,
    monkeypatch,
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    _, orders = configured_store(tmp_path)

    pending = orders.create_order(1001, "diamond_1")
    paid = orders.create_order(2002, "diamond_2")

    orders.mark_paid(
        paid["order_id"],
        2002,
        120,
        "charge-report",
    )
    orders.mark_fulfilled(paid["order_id"])

    records = {item["order_id"]: item for item in orders.list_orders(20)}

    assert records[pending["order_id"]]["status"] == "pending"
    assert records[paid["order_id"]]["status"] == "fulfilled"