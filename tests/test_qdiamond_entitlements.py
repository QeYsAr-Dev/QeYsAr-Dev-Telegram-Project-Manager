from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from bot.services import plan_service
from bot.services.qdiamond_tiers import QDiamondTierService

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
OWNER_ID = 900_000_001


class FakeQuotaService:
    def __init__(self) -> None:
        self.vip_expiries: dict[int, datetime] = {}
        self.qdiamond_expiries: dict[int, datetime] = {}

    def is_vip_active(self, user_id: int) -> bool:
        expiry = self.vip_expiries.get(user_id)
        return expiry is not None and expiry > datetime.now(UTC)

    def is_qdiamond_active(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> bool:
        expiry = self.qdiamond_expiries.get(user_id)
        current = now or NOW
        return expiry is not None and expiry > current


@pytest.fixture

def entitlement_context(tmp_path, monkeypatch):
    tiers = QDiamondTierService(
        tmp_path / "qdiamond_plans.json",
        tmp_path / "qdiamond_subscriptions.json",
    )
    quota = FakeQuotaService()

    monkeypatch.setattr(plan_service, "QDiamondTierService", lambda: tiers)
    monkeypatch.setattr(plan_service, "PostQuotaService", lambda: quota)
    monkeypatch.setattr(plan_service, "is_owner", lambda user_id: user_id == OWNER_ID)
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)

    return tiers, quota


def activate(tiers, user_id: int, tier: str, expiry: datetime | None = None) -> None:
    tiers.set_subscription(
        user_id,
        tier,
        expiry or NOW + timedelta(days=30),
    )


def test_free_user_has_no_qdiamond_features_or_limits(entitlement_context):
    _tiers, _quota = entitlement_context

    assert plan_service.get_user_tier(1001, now=NOW) == "free"
    assert not plan_service.has_feature(1001, "q_reactions", now=NOW)
    assert plan_service.get_feature_limit(1001, "templates", now=NOW) == 0


def test_diamond_one_gets_basic_features_and_tier_one_limits(entitlement_context):
    tiers, _quota = entitlement_context
    activate(tiers, 1001, "diamond_1")

    assert plan_service.get_user_tier(1001, now=NOW) == "diamond_1"
    assert plan_service.has_feature(1001, "q_reactions", now=NOW)
    assert plan_service.has_feature(1001, "rich_message_basic", now=NOW)
    assert plan_service.has_feature(1001, "rich_message_buttons", now=NOW)
    assert not plan_service.has_feature(1001, "rich_message_media", now=NOW)
    assert plan_service.get_feature_limit(1001, "templates", now=NOW) == 5
    assert plan_service.get_feature_limit(1001, "drafts", now=NOW) == 10
    assert plan_service.get_feature_limit(1001, "media_per_message", now=NOW) == 5
    assert plan_service.get_feature_limit(1001, "buttons_per_message", now=NOW) == 5


def test_diamond_two_inherits_tier_one_and_gets_tier_two_features(entitlement_context):
    tiers, _quota = entitlement_context
    activate(tiers, 1002, "diamond_2")

    assert plan_service.has_feature(1002, "q_reactions", now=NOW)
    assert plan_service.has_feature(1002, "rich_message_basic", now=NOW)
    assert plan_service.has_feature(1002, "rich_message_advanced_blocks", now=NOW)
    assert plan_service.has_feature(1002, "rich_message_media", now=NOW)
    assert plan_service.has_feature(1002, "rich_message_forms", now=NOW)
    assert plan_service.get_feature_limit(1002, "templates", now=NOW) == 25
    assert plan_service.get_feature_limit(1002, "drafts", now=NOW) == 50
    assert plan_service.get_feature_limit(1002, "media_per_message", now=NOW) == 20
    assert plan_service.get_feature_limit(1002, "buttons_per_message", now=NOW) == 10


def test_diamond_three_has_wildcard_access_and_configured_unlimited_limits(
    entitlement_context,
):
    tiers, _quota = entitlement_context
    activate(tiers, 1003, "diamond_3")

    assert plan_service.has_feature(1003, "a_future_feature", now=NOW)
    assert plan_service.get_feature_limit(1003, "templates", now=NOW) is None
    assert plan_service.get_feature_limit(1003, "drafts", now=NOW) is None
    assert plan_service.get_feature_limit(1003, "media_per_message", now=NOW) == 50
    assert plan_service.get_feature_limit(1003, "buttons_per_message", now=NOW) == 50


def test_expired_tier_returns_to_free_without_deleting_subscription(
    entitlement_context,
):
    tiers, _quota = entitlement_context
    expiry = NOW - timedelta(seconds=1)
    activate(tiers, 1004, "diamond_2", expiry)

    assert plan_service.get_user_tier(1004, now=NOW) == "free"
    assert not plan_service.has_feature(1004, "rich_message_media", now=NOW)
    assert plan_service.get_feature_limit(1004, "templates", now=NOW) == 0
    assert plan_service.get_feature_limit(1004, "buttons_per_message", now=NOW) == 0
    assert tiers.get_subscription(1004, now=NOW) is None
    assert "1004" in tiers.subscriptions_path.read_text(encoding="utf-8")


def test_legacy_qdiamond_only_preserves_q_reactions(entitlement_context):
    _tiers, quota = entitlement_context
    quota.qdiamond_expiries[1005] = NOW + timedelta(days=10)

    assert plan_service.has_feature(1005, "q_reactions", now=NOW)
    assert not plan_service.has_feature(1005, "rich_message_basic", now=NOW)
    assert plan_service.get_user_tier(1005, now=NOW) == "free"


def test_legacy_vip_button_plan_api_remains_compatible(entitlement_context):
    _tiers, quota = entitlement_context
    quota.vip_expiries[1006] = datetime.now(UTC) + timedelta(days=10)

    assert plan_service.get_user_plan(1006) == plan_service.PREMIUM_PLAN
    assert plan_service.get_max_buttons(1006) == plan_service.MAX_PREMIUM_BUTTONS
    assert not plan_service.has_feature(1006, "rich_message_media", now=NOW)


def test_owner_has_permanent_full_entitlement_and_unlimited_limits(entitlement_context):
    _tiers, _quota = entitlement_context

    assert plan_service.get_user_tier(OWNER_ID, now=NOW) == "diamond_3"
    assert plan_service.has_feature(OWNER_ID, "not_yet_shipped_feature", now=NOW)
    assert plan_service.get_feature_limit(OWNER_ID, "templates", now=NOW) is None
    assert plan_service.get_max_buttons(OWNER_ID) == plan_service.OWNER_MAX_BUTTONS


def test_legacy_qdiamond_handler_wrapper_uses_central_feature_gate(entitlement_context):
    tiers, _quota = entitlement_context
    activate(tiers, 1007, "diamond_1")

    assert plan_service.is_qdiamond_active(1007, now=NOW)


def test_empty_feature_and_limit_names_are_rejected(entitlement_context):
    _tiers, _quota = entitlement_context

    with pytest.raises(ValueError):
        plan_service.has_feature(1008, " ", now=NOW)
    with pytest.raises(ValueError):
        plan_service.get_feature_limit(1008, "", now=NOW)
