from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelLimitReached,
    ChannelOwnershipStore,
)
from bot.services.qdiamond_tiers import QDiamondTierService


class FakeChannelBot:
    def __init__(self, user_statuses):
        self.user_statuses = user_statuses
        self.bot_id = 9000

    async def get_chat(self, chat_id):
        return SimpleNamespace(
            id=chat_id,
            type="channel",
            title=f"Channel {chat_id}",
            username=None,
        )

    async def get_me(self):
        return SimpleNamespace(id=self.bot_id)

    async def get_chat_member(self, chat_id, user_id):
        if user_id == self.bot_id:
            return SimpleNamespace(
                status="administrator",
                can_edit_messages=True,
            )
        status = self.user_statuses.get((chat_id, user_id))
        if status is None:
            raise LookupError(user_id)
        return SimpleNamespace(
            status=status,
            can_edit_messages=status == "administrator",
        )


@pytest.mark.asyncio
async def test_channel_registration_requires_qdiamond_flow_and_obeys_tier_limit(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    tiers = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    tiers.set_subscription(101, "diamond_1", datetime.now(UTC) + timedelta(days=30))
    tiers.update_channel_limit("diamond_1", 1)
    service = ChannelAccessService(store, tiers)
    bot = FakeChannelBot(
        {
            (-100111, 101): "creator",
            (-100222, 101): "creator",
        }
    )

    with pytest.raises(ChannelAccessDenied, match="Q Diamond"):
        await service.verify_and_authorize(bot, -100111, 101)

    first = await service.verify_and_authorize(
        bot, -100111, 101, allow_registration=True
    )
    assert first["owner_user_id"] == 101

    with pytest.raises(ChannelLimitReached, match="allows 1"):
        await service.verify_and_authorize(
            bot, -100222, 101, allow_registration=True
        )

    # Existing channels remain usable after the user reaches the cap.
    existing = await service.verify_and_authorize(bot, -100111, 101)
    assert existing["chat_id"] == -100111
    assert store.list_for_owner(101) == [first]


@pytest.mark.asyncio
async def test_channel_transfer_obeys_new_owner_limit(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100111, owner_user_id=101, title="Old")
    tiers = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    tiers.set_subscription(202, "diamond_1", datetime.now(UTC) + timedelta(days=30))
    tiers.update_channel_limit("diamond_1", 0)
    service = ChannelAccessService(store, tiers)
    bot = FakeChannelBot({(-100111, 202): "creator"})

    with pytest.raises(ChannelLimitReached):
        await service.verify_and_authorize(
            bot, -100111, 202, allow_registration=True
        )
    assert store.get(-100111)["owner_user_id"] == 101


@pytest.mark.asyncio
async def test_exact_channel_removal_revokes_only_that_channel(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100111, owner_user_id=101, title="First")
    store.register_creator(chat_id=-100222, owner_user_id=101, title="Second")
    store.add_manager(-100111, 101, 202)

    with pytest.raises(ChannelAccessDenied):
        store.remove_channel(-100111, 303)

    store.remove_channel(-100111, 101)
    assert store.get(-100111) is None
    assert store.get(-100222)["title"] == "Second"


def test_free_channel_limit_is_one_and_owner_remains_unlimited(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    service = QDiamondTierService(tmp_path / "plans.json", tmp_path / "subs.json")
    assert service.get_limit(404, "channels") == 1

    monkeypatch.setenv("QBUTTON_OWNER_ID", "777")
    assert service.get_limit(777, "channels") is None
