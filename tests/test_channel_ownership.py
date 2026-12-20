from types import SimpleNamespace

import pytest

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)


class FakeBot:
    def __init__(self, *, statuses, bot_status="administrator", bot_can_edit=True):
        self.statuses = statuses
        self.bot_member = SimpleNamespace(
            status=bot_status,
            can_edit_messages=bot_can_edit,
        )
        self.bot_id = 9000

    async def get_chat(self, chat_id):
        return SimpleNamespace(id=chat_id, type="channel", title="Test channel", username="test")

    async def get_me(self):
        return SimpleNamespace(id=self.bot_id)

    async def get_chat_member(self, chat_id, user_id):
        if user_id == self.bot_id:
            return self.bot_member
        value = self.statuses.get(user_id)
        if value is None:
            raise LookupError(user_id)
        return SimpleNamespace(status=value[0], can_edit_messages=value[1])


@pytest.mark.asyncio
async def test_only_creator_can_register_channel(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    service = ChannelAccessService(store)
    bot = FakeBot(statuses={100: ("member", False), 101: ("creator", False)})

    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 100)

    record = await service.verify_and_authorize(bot, -100123, 101, allow_registration=True)
    assert record["owner_user_id"] == 101
    assert record["manager_user_ids"] == []


@pytest.mark.asyncio
async def test_approved_manager_must_keep_telegram_edit_permission(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="Test channel")
    store.add_manager(-100123, 101, 202)
    service = ChannelAccessService(store)
    bot = FakeBot(statuses={101: ("creator", False), 202: ("administrator", True)})

    record = await service.verify_and_authorize(bot, -100123, 202)
    assert 202 in record["manager_user_ids"]

    bot.statuses[202] = ("administrator", False)
    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 202)
    assert 202 not in store.get(-100123)["manager_user_ids"]


@pytest.mark.asyncio
async def test_creator_transfer_revokes_all_previous_managers(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="Test channel")
    store.add_manager(-100123, 101, 202)
    service = ChannelAccessService(store)
    bot = FakeBot(
        statuses={
            101: ("administrator", True),
            202: ("administrator", True),
            303: ("creator", False),
        }
    )

    new_record = await service.verify_and_authorize(bot, -100123, 303, allow_registration=True)
    assert new_record["owner_user_id"] == 303
    assert new_record["manager_user_ids"] == []

    with pytest.raises(ChannelAccessDenied):
        await service.verify_and_authorize(bot, -100123, 202)


def test_removing_user_deletes_only_their_channel_grants(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="A")
    store.register_creator(chat_id=-100456, owner_user_id=202, title="B")
    store.add_manager(-100456, 202, 101)

    owned = store.remove_user(101)

    assert owned == [-100123]
    assert store.get(-100456)["manager_user_ids"] == []
    assert store.get(-100123) is None


@pytest.mark.asyncio
async def test_channel_creator_registration_is_explicitly_started_from_qdiamond(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    service = ChannelAccessService(store)
    bot = FakeBot(statuses={101: ("creator", False)})

    with pytest.raises(ChannelAccessDenied, match="Q Diamond"):
        await service.verify_and_authorize(bot, -100123, 101)

    record = await service.verify_and_authorize(
        bot, -100123, 101, allow_registration=True
    )
    assert record["owner_user_id"] == 101
