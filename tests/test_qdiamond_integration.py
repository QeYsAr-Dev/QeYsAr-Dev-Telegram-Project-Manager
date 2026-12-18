from datetime import UTC, datetime, timedelta

from bot.services import plan_service
from bot.services.inactivity_cleanup import InactivityCleanupService
from bot.services.qdiamond_tiers import QDiamondTierService


def test_owner_has_all_features_and_unlimited_tier_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    service = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )

    assert service.get_tier(9001) == "diamond_3"
    assert service.has_feature(9001, "feature_not_configured")
    assert service.get_limit(9001, "drafts") is None


def test_default_diamond_one_includes_existing_q_reactions(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )
    service.set_subscription(
        1001,
        "diamond_1",
        datetime.now(UTC) + timedelta(days=10),
    )

    assert service.has_feature(1001, "q_reactions")


def test_plan_service_uses_tier_entitlements(monkeypatch, tmp_path):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )
    tiers.set_subscription(
        1002,
        "diamond_2",
        datetime.now(UTC) + timedelta(days=10),
    )
    monkeypatch.setattr(plan_service, "QDiamondTierService", lambda: tiers)

    class NoLegacyDiamond:
        @staticmethod
        def is_qdiamond_active(user_id):
            return False

    monkeypatch.setattr(plan_service, "PostQuotaService", NoLegacyDiamond)

    assert plan_service.has_feature(1002, "rich_message_forms")
    assert plan_service.is_qdiamond_active(1002)


def test_plan_service_keeps_legacy_qdiamond_access(monkeypatch, tmp_path):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    tiers = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )
    monkeypatch.setattr(plan_service, "QDiamondTierService", lambda: tiers)

    class LegacyDiamond:
        @staticmethod
        def is_qdiamond_active(user_id):
            return user_id == 1003

    monkeypatch.setattr(plan_service, "PostQuotaService", LegacyDiamond)

    assert plan_service.is_qdiamond_active(1003)
    assert not plan_service.is_qdiamond_active(1004)


def test_owner_is_never_an_inactivity_candidate(monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9002")
    service = InactivityCleanupService.__new__(InactivityCleanupService)
    now = datetime.now(UTC)

    class Activity:
        @staticmethod
        def list_last_activity():
            return {
                9002: now - timedelta(days=100),
                1005: now - timedelta(days=100),
            }

    class Quota:
        @staticmethod
        def is_vip_active(user_id, *, now):
            return False

        @staticmethod
        def is_qdiamond_active(user_id, *, now):
            return False

    class Tiers:
        @staticmethod
        def get_subscription(user_id, *, now):
            return None

    service.activity = Activity()
    service.quota = Quota()
    service.tiers = Tiers()

    candidates = service.candidates(now=now)

    assert [candidate.user_id for candidate in candidates] == [1005]


def test_active_tier_gets_extended_inactivity_retention(monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = InactivityCleanupService.__new__(InactivityCleanupService)
    now = datetime.now(UTC)

    class Activity:
        @staticmethod
        def list_last_activity():
            return {1006: now - timedelta(days=20)}

    class Quota:
        @staticmethod
        def is_vip_active(user_id, *, now):
            return False

        @staticmethod
        def is_qdiamond_active(user_id, *, now):
            return False

    class Tiers:
        @staticmethod
        def get_subscription(user_id, *, now):
            return {"tier": "diamond_1"} if user_id == 1006 else None

    service.activity = Activity()
    service.quota = Quota()
    service.tiers = Tiers()

    assert service.candidates(now=now) == ()



def test_qdiamond_store_uses_in_message_creator_button():
    from aiogram.types import InputRichBlockButtons, InputRichMessage

    from bot.handlers.qdiamond_store import build_qdiamond_store_message
    from bot.services.qdiamond_tiers import DEFAULT_PLANS

    rendered = build_qdiamond_store_message(
        "fa",
        owner_access=True,
        subscription=None,
        plans=DEFAULT_PLANS["plans"],
    )

    assert isinstance(rendered, InputRichMessage)
    assert rendered.is_rtl is True
    button_blocks = [
        block for block in rendered.blocks if isinstance(block, InputRichBlockButtons)
    ]
    assert len(button_blocks) == 1
    assert button_blocks[0].buttons[0].text == "📢 کانال سازنده"
    assert button_blocks[0].buttons[0].url == "https://t.me/QeYsAr_Dev"
