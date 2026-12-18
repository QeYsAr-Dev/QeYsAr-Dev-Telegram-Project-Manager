from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.qcoin_service import QCoinWalletService
from bot.services.plan_service import FREE_PLAN, PREMIUM_PLAN, get_max_buttons, get_user_plan


def test_qcoin_button_pack_grants_ten_button_capacity_until_expiry(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)
    settings = FeatureSettingsStore()
    settings.set("qcoin", "enabled", True)
    settings.set("qcoin", "button_pack_10_enabled", True)
    settings.set("qcoin", "button_pack_10_price", 10)
    settings.set("qcoin", "button_pack_10_duration_days", 30)

    wallet = QCoinWalletService()
    wallet.credit(
        7001,
        20,
        actor_id=9001,
        reason="test credit",
        idempotency_key="plan-test-credit-stage10",
    )

    assert get_user_plan(7001) == FREE_PLAN
    assert get_max_buttons(7001) == 5

    wallet.purchase_button_pack_10(
        7001,
        idempotency_key="plan-test-pack-purchase",
        now=datetime.now(UTC),
    )

    assert get_user_plan(7001) == PREMIUM_PLAN
    assert get_max_buttons(7001) == 10

    # Expiry is time-based; after the configured term the Free limit returns.
    assert wallet.has_active_button_pack(
        7001,
        now=datetime(2027, 1, 18, tzinfo=UTC),
    ) is False
