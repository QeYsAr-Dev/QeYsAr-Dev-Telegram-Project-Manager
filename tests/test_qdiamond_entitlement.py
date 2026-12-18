from datetime import UTC, datetime, timedelta

import pytest

from bot.services.post_quota_service import DuplicatePaymentReference, PostQuotaService


def test_qdiamond_is_independent_and_valid_for_30_days(tmp_path):
    service = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)

    expiry = service.activate_qdiamond(101, "qd-payment-101", now=now)

    assert expiry == now + timedelta(days=30)
    assert service.is_qdiamond_active(101, now=now + timedelta(days=29))
    assert not service.is_qdiamond_active(101, now=expiry)
    assert not service.is_vip_active(101, now=now)


def test_qdiamond_payment_is_idempotent_and_redacted_on_cleanup(tmp_path):
    service = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)

    first = service.activate_qdiamond(101, "unique-qdiamond-payment", now=now)
    repeated = service.activate_qdiamond(101, "unique-qdiamond-payment", now=now)
    assert repeated == first

    service.delete_user_data(101)
    payload = service._read()
    assert payload["users"].get("101") is None
    assert next(iter(payload["processed_qdiamond_payments"].values())) == {"redacted": True}

    with pytest.raises(DuplicatePaymentReference):
        service.activate_qdiamond(202, "unique-qdiamond-payment", now=now)
