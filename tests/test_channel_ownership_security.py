from __future__ import annotations

from types import SimpleNamespace

import pytest

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)


class FakeBot:
    def __init__(self, statuses, *, bot_id=9000):
        self.statuses = statuses
        self.bot_id = bot_id
        self.bot_member = SimpleNamespace(status="administrator", can_edit_messages=True)

    async def get_chat(self, chat_id):
        return SimpleNamespace(
            id=chat_id,
            type="channel",
            title="Test channel",
            username="test_channel",
        )

    async def get_me(self):
        return SimpleNamespace(id=self.bot_id)

    async def get_chat_member(self, chat_id, user_id):
        if user_id == self.bot_id:
            return self.bot_member
        status = self.statuses.get(user_id)
        if status is None:
            raise LookupError(user_id)
        return SimpleNamespace(status=status[0], can_edit_messages=status[1])


@pytest.mark.asyncio
async def test_qbutton_owner_bypass_does_not_grant_channel_permissions(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("QBUTTON_OWNER_ID", "100")
    service = ChannelAccessService(ChannelOwnershipStore(tmp_path / "channels.json"))
    bot = FakeBot({100: ("member", False)})

    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 100)


@pytest.mark.asyncio
async def test_bot_account_cannot_be_added_as_channel_manager(tmp_path):
    service = ChannelAccessService(ChannelOwnershipStore(tmp_path / "channels.json"))
    bot = FakeBot(
        {
            101: ("creator", False),
            9000: ("administrator", True),
        }
    )

    with pytest.raises(ChannelAccessDenied, match="bot account"):
        await service.verify_manager_candidate(bot, -100123, 101, 9000)


@pytest.mark.asyncio
async def test_manager_candidate_requires_edit_permission(tmp_path):
    service = ChannelAccessService(ChannelOwnershipStore(tmp_path / "channels.json"))
    bot = FakeBot(
        {
            101: ("creator", False),
            202: ("administrator", False),
        }
    )

    with pytest.raises(ChannelAccessDenied, match="message-edit permission"):
        await service.verify_manager_candidate(bot, -100123, 101, 202)


def test_manager_store_rejects_boolean_and_non_positive_ids(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="Test")

    with pytest.raises(ValueError):
        store.add_manager(-100123, 101, True)
    with pytest.raises(ValueError):
        store.add_manager(-100123, 101, 0)
    with pytest.raises(ValueError):
        store.remove_manager(-100123, 101, False)


@pytest.mark.asyncio
async def test_bot_must_keep_edit_message_permission(tmp_path):
    service = ChannelAccessService(ChannelOwnershipStore(tmp_path / "channels.json"))
    bot = FakeBot({101: ("creator", False)})
    bot.bot_member.can_edit_messages = False

    with pytest.raises(ChannelAccessDenied, match="bot must be an administrator"):
        await service.verify_and_authorize(bot, -100123, 101)
