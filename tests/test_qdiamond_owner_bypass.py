from types import SimpleNamespace

import pytest

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.plan_service import PREMIUM_PLAN, get_max_buttons, get_user_plan
from bot.services.post_quota_service import PostQuotaService
from bot.services.qdiamond_tiers import QDiamondTierService


class FakeBot:
    def __init__(self, *, statuses, bot_can_edit=True):
        self.statuses = statuses
        self.bot_member = SimpleNamespace(
            status="administrator",
            can_edit_messages=bot_can_edit,
        )
        self.bot_id = 9000

    async def get_chat(self, chat_id):
        return SimpleNamespace(
            id=chat_id,
            type="channel",
            title="Owner security test",
            username="owner_security_test",
        )

    async def get_me(self):
        return SimpleNamespace(id=self.bot_id)

    async def get_chat_member(self, chat_id, user_id):
        if user_id == self.bot_id:
            return self.bot_member
        value = self.statuses.get(user_id)
        if value is None:
            raise LookupError(user_id)
        return SimpleNamespace(status=value[0], can_edit_messages=value[1])


def test_owner_gets_practical_max_button_count_and_premium_plan(monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")

    class NoLegacyVIP:
        @staticmethod
        def is_vip_active(user_id):
            return False

    monkeypatch.setattr(
        "bot.services.plan_service.PostQuotaService",
        lambda: NoLegacyVIP(),
    )

    assert get_user_plan(9001) == PREMIUM_PLAN
    assert get_max_buttons(9001) == 100
    assert get_max_buttons(9002) == 5


def test_owner_has_unlimited_daily_post_quota_without_storage_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    quota_path = tmp_path / "post_quota.json"
    service = PostQuotaService(quota_path)

    status = service.get_daily_status(9001)
    reservation = service.reserve_post(
        user_id=9001,
        post_key="-100123:456",
    )

    assert status["is_vip"] is True
    assert status["limit"] is None
    assert status["remaining"] is None
    assert reservation.bypassed is True
    assert reservation.token is None
    assert not quota_path.exists()


def test_owner_is_vip_and_qdiamond_without_payment_records(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    service = PostQuotaService(tmp_path / "post_quota.json")

    assert service.is_vip_active(9001)
    assert service.is_qdiamond_active(9001)


def test_owner_has_all_features_and_unlimited_tier_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    service = QDiamondTierService(
        tmp_path / "plans.json",
        tmp_path / "subscriptions.json",
    )

    assert service.get_tier(9001) == "diamond_3"
    assert service.has_feature(9001, "not_yet_configured")
    assert service.get_limit(9001, "drafts") is None


@pytest.mark.asyncio
async def test_global_owner_does_not_bypass_channel_creator_or_manager_access(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(
        chat_id=-100123,
        owner_user_id=101,
        title="Owner security test",
    )
    service = ChannelAccessService(store)
    bot = FakeBot(
        statuses={
            101: ("creator", False),
            9001: ("administrator", True),
        }
    )

    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 9001)


@pytest.mark.asyncio
async def test_global_owner_cannot_bypass_bots_telegram_edit_permission(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "9001")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    service = ChannelAccessService(store)
    bot = FakeBot(
        statuses={9001: ("creator", False)},
        bot_can_edit=False,
    )

    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 9001)


def test_regular_user_keeps_free_daily_quota(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = PostQuotaService(tmp_path / "post_quota.json")

    status = service.get_daily_status(9002)

    assert status["is_vip"] is False
    assert status["limit"] == 3
    assert status["remaining"] == 3
