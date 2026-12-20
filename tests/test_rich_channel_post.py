from __future__ import annotations

from types import SimpleNamespace

import pytest

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.rich_html_validation import validate_rich_html


class PostingBot:
    def __init__(self, members: dict[int, tuple[str, bool]], *, bot_can_post: bool = True):
        self.members = members
        self.bot_can_post = bot_can_post
        self.bot_id = 9000

    async def get_chat(self, chat_id: int):
        return SimpleNamespace(
            id=chat_id,
            type="channel",
            title="HTML channel",
            username="html_channel",
        )

    async def get_me(self):
        return SimpleNamespace(id=self.bot_id)

    async def get_chat_member(self, chat_id: int, user_id: int):
        if user_id == self.bot_id:
            return SimpleNamespace(
                status="administrator",
                can_post_messages=self.bot_can_post,
            )
        details = self.members.get(user_id)
        if details is None:
            raise LookupError(user_id)
        return SimpleNamespace(status=details[0], can_post_messages=details[1])


def test_validator_accepts_supported_rich_html_features() -> None:
    html = (
        "<h2>Title</h2><p><b>Bold</b> <i>Italic</i> "
        "<tg-spoiler>Hidden</tg-spoiler></p>"
        "<blockquote expandable>Quote</blockquote>"
        '<pre><code class="language-python">print(1)</code></pre>'
        "<details><summary>More</summary><p>Details</p></details>"
        '<a href="https://example.com">Open</a><hr/>'
    )
    assert validate_rich_html(html) == html


def test_validator_rejects_unsafe_link_schemes() -> None:
    with pytest.raises(ValueError, match="Link URLs"):
        validate_rich_html('<a href="javascript:alert(1)">click</a>')


def test_validator_rejects_unsupported_attributes() -> None:
    with pytest.raises(ValueError, match="Unsupported attribute"):
        validate_rich_html('<p onclick="alert(1)">text</p>')


def test_validator_rejects_unbalanced_tags() -> None:
    with pytest.raises(ValueError, match="closing tag|Unclosed"):
        validate_rich_html("<b><i>text</b></i>")


def test_validator_rejects_oversized_content() -> None:
    with pytest.raises(ValueError, match="32768"):
        validate_rich_html("x" * 32769)


@pytest.mark.asyncio
async def test_channel_creator_can_publish_html_when_bot_can_post(tmp_path) -> None:
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False)})

    record = await service.verify_can_post(bot, -100123, 101)

    assert record["owner_user_id"] == 101
    assert record["manager_user_ids"] == []


@pytest.mark.asyncio
async def test_approved_manager_can_publish_only_with_live_post_permission(tmp_path) -> None:
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    store.add_manager(-100123, 101, 202)
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False), 202: ("administrator", True)})

    record = await service.verify_can_post(bot, -100123, 202)
    assert 202 in record["manager_user_ids"]

    denied_bot = PostingBot({101: ("creator", False), 202: ("administrator", False)})
    with pytest.raises(ChannelAccessDenied, match="can_post_messages"):
        await service.verify_can_post(denied_bot, -100123, 202)


@pytest.mark.asyncio
async def test_bot_must_have_can_post_messages_permission(tmp_path) -> None:
    service = ChannelAccessService(ChannelOwnershipStore(tmp_path / "channels.json"))
    bot = PostingBot({101: ("creator", False)}, bot_can_post=False)

    with pytest.raises(ChannelAccessDenied, match="can_post_messages"):
        await service.verify_can_post(bot, -100123, 101)


@pytest.mark.asyncio
async def test_unapproved_channel_admin_cannot_publish_html(tmp_path) -> None:
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False), 303: ("administrator", True)})

    with pytest.raises(ChannelAccessDenied, match="approved"):
        await service.verify_can_post(bot, -100123, 303)


@pytest.mark.asyncio
async def test_html_posting_does_not_automatically_register_unlisted_channel(tmp_path):
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False)})

    with pytest.raises(ChannelAccessDenied, match="Q Diamond"):
        await service.verify_can_post(bot, -100123, 101)

    assert store.get(-100123) is None


@pytest.mark.asyncio
async def test_qbutton_owner_can_publish_when_telegram_confirms_channel_admin_rights(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("QBUTTON_OWNER_ID", "999")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False), 999: ("administrator", True)})

    record = await service.verify_can_post(bot, -100123, 999)

    assert record["owner_user_id"] == 101
    assert 999 not in record["manager_user_ids"]


@pytest.mark.asyncio
async def test_qbutton_owner_can_manage_when_telegram_confirms_edit_rights(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("QBUTTON_OWNER_ID", "999")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    service = ChannelAccessService(store)

    class EditBot(PostingBot):
        async def get_chat_member(self, chat_id: int, user_id: int):
            if user_id == self.bot_id:
                return SimpleNamespace(
                    status="administrator",
                    can_edit_messages=True,
                    can_post_messages=True,
                )
            details = self.members.get(user_id)
            if details is None:
                raise LookupError(user_id)
            return SimpleNamespace(
                status=details[0],
                can_edit_messages=details[1],
                can_post_messages=details[1],
            )

    bot = EditBot({101: ("creator", False), 999: ("administrator", True)})

    record = await service.verify_and_authorize(bot, -100123, 999)

    assert record["owner_user_id"] == 101


@pytest.mark.asyncio
async def test_qbutton_owner_without_live_telegram_admin_permission_is_denied(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("QBUTTON_OWNER_ID", "999")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")
    service = ChannelAccessService(store)
    bot = PostingBot({101: ("creator", False), 999: ("member", False)})

    with pytest.raises(ChannelAccessDenied, match="Q BUTTON owner"):
        await service.verify_can_post(bot, -100123, 999)


def test_qbutton_owner_can_see_registered_channels_for_admin_management(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("QBUTTON_OWNER_ID", "999")
    store = ChannelOwnershipStore(tmp_path / "channels.json")
    store.register_creator(chat_id=-100123, owner_user_id=101, title="HTML channel")

    channels = store.list_for_user(999)

    assert [item["chat_id"] for item in channels] == [-100123]
