from datetime import UTC, datetime, timedelta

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
