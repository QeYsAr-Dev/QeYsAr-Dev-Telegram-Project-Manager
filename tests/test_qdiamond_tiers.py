from datetime import UTC, datetime, timedelta

import pytest

from bot.services.qdiamond_tiers import QDiamondTierService, is_owner


def test_three_tiers_inherit_lower_features(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)
    for tier in ("diamond_1", "diamond_2", "diamond_3"):
        service.set_subscription(101, tier, now + timedelta(days=30))
        assert service.get_tier(101, now=now) == tier
        assert service.has_feature(101, "rich_message_basic", now=now)
    service.set_subscription(101, "diamond_3", now + timedelta(days=30))
    assert service.has_feature(101, "rich_message_forms", now=now)


def test_expiry_disables_access_without_deleting_record(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    expiry = datetime(2026, 12, 2, tzinfo=UTC)
    service.set_subscription(101, "diamond_2", expiry)
    assert service.get_tier(101, now=expiry) == "free"
    assert "101" in service._read(service.subscriptions_path, {"version": 1, "users": {}})["users"]


def test_owner_always_has_tier_three_and_all_features(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "777")
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    assert is_owner(777)
    assert service.get_tier(777) == "diamond_3"
    assert service.has_feature(777, "future_feature")
    assert service.get_limit(777, "templates") is None


def test_higher_tier_inherits_lower_limits_and_features(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)
    service.set_subscription(101, "diamond_2", now + timedelta(days=10))
    assert service.get_limit(101, "templates", now=now) == 25


def test_channel_limits_increase_by_tier_and_are_unlimited_for_diamond_three(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)

    assert service.get_limit(101, "channels", now=now) == 1
    service.set_subscription(101, "diamond_1", now + timedelta(days=30))
    assert service.get_limit(101, "channels", now=now) == 3
    service.set_subscription(101, "diamond_2", now + timedelta(days=30))
    assert service.get_limit(101, "channels", now=now) == 10
    service.set_subscription(101, "diamond_3", now + timedelta(days=30))
    assert service.get_limit(101, "channels", now=now) is None


def test_legacy_plan_file_gets_channel_limits_without_losing_custom_values(
    tmp_path, monkeypatch
):
    import json

    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    plans_path = tmp_path / "plans.json"
    plans_path.write_text(
        json.dumps(
            {
                "version": 1,
                "plans": {
                    "diamond_1": {
                        "enabled": False,
                        "duration_days": 45,
                        "price": 123,
                        "features": ["custom_feature"],
                        "limits": {"templates": 7},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    service = QDiamondTierService(plans_path, tmp_path / "subs.json")

    plans = service.get_plans()["plans"]
    assert plans["diamond_1"]["enabled"] is False
    assert plans["diamond_1"]["duration_days"] == 45
    assert plans["diamond_1"]["price"] == 123
    assert plans["diamond_1"]["features"] == ["custom_feature"]
    assert plans["diamond_1"]["limits"]["templates"] == 7
    assert plans["diamond_1"]["limits"]["channels"] == 3
    assert plans["diamond_2"]["limits"]["channels"] == 10
    assert plans["diamond_3"]["limits"]["channels"] is None


def test_owner_can_configure_channel_limits(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    service.update_channel_limit("diamond_1", 2)
    service.update_channel_limit("diamond_2", 8)
    service.update_channel_limit("diamond_3", None)
    plans = service.get_plans()["plans"]
    assert plans["diamond_1"]["limits"]["channels"] == 2
    assert plans["diamond_2"]["limits"]["channels"] == 8
    assert plans["diamond_3"]["limits"]["channels"] is None


def test_channel_limit_uses_exact_tier_configuration_not_lower_tier_inheritance(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)
    service.update_channel_limit("diamond_1", None)
    service.update_channel_limit("diamond_2", 4)
    service.set_subscription(101, "diamond_2", now + timedelta(days=30))

    assert service.get_limit(101, "channels", now=now) == 4


def test_message_button_limits_are_tier_specific_and_inherited(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    now = datetime(2026, 12, 1, tzinfo=UTC)

    assert service.get_limit(101, "buttons_per_message", now=now) == 0
    service.set_subscription(101, "diamond_1", now + timedelta(days=30))
    assert service.get_limit(101, "buttons_per_message", now=now) == 5
    service.set_subscription(101, "diamond_2", now + timedelta(days=30))
    assert service.get_limit(101, "buttons_per_message", now=now) == 10
    service.set_subscription(101, "diamond_3", now + timedelta(days=30))
    assert service.get_limit(101, "buttons_per_message", now=now) == 50


def test_legacy_plan_file_gets_button_quota_without_overwriting_custom_values(
    tmp_path, monkeypatch
):
    import json

    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    plans_path = tmp_path / "plans.json"
    plans_path.write_text(
        json.dumps(
            {
                "version": 1,
                "plans": {
                    "diamond_1": {
                        "enabled": False,
                        "duration_days": 45,
                        "price": 123,
                        "features": ["custom_feature"],
                        "limits": {"templates": 7, "buttons_per_message": 2},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    service = QDiamondTierService(plans_path, tmp_path / "subs.json")
    plans = service.get_plans()["plans"]

    assert plans["diamond_1"]["enabled"] is False
    assert plans["diamond_1"]["duration_days"] == 45
    assert plans["diamond_1"]["price"] == 123
    assert plans["diamond_1"]["features"] == ["custom_feature"]
    assert plans["diamond_1"]["limits"]["templates"] == 7
    assert plans["diamond_1"]["limits"]["buttons_per_message"] == 2
    assert plans["diamond_2"]["limits"]["buttons_per_message"] == 10
    assert plans["diamond_3"]["limits"]["buttons_per_message"] == 50


def test_plan_quota_updates_validate_and_preserve_other_limits(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")

    service.update_plan_limit("diamond_1", "buttons_per_message", 5)
    service.update_plan_limit("diamond_2", "buttons_per_message", 2)
    service.update_plan_limit("diamond_2", "media_per_message", 8)
    service.update_plan_limit("diamond_2", "channels", 4)
    now = datetime.now(UTC)
    service.set_subscription(101, "diamond_2", now + timedelta(days=30))
    assert service.get_limit(101, "buttons_per_message", now=now) == 2
    assert service.get_limit(101, "media_per_message", now=now) == 8
    limits = service.get_plans()["plans"]["diamond_2"]["limits"]
    assert limits["buttons_per_message"] == 2
    assert limits["media_per_message"] == 8
    assert limits["channels"] == 4

    service.update_plan_limit("diamond_2", "buttons_per_message", 0)
    assert service.get_limit(101, "buttons_per_message", now=now) == 0
    service.update_plan_limit("diamond_2", "buttons_per_message", None)
    assert service.get_limit(101, "buttons_per_message", now=now) is None
    assert service.get_plans()["plans"]["diamond_2"]["limits"]["buttons_per_message"] is None

    for invalid in (-1, 51, True, 1.5):
        with pytest.raises(ValueError):
            service.update_plan_limit("diamond_2", "buttons_per_message", invalid)
    with pytest.raises(ValueError):
        service.update_plan_limit("diamond_2", "unknown_quota", 1)
