from __future__ import annotations

from pathlib import Path

import pytest

from bot.features.discussion_service import (
    DiscussionError,
    DiscussionStore,
    append_comments_button,
)
from bot.features.feature_settings_store import FeatureSettingsStore


def _register(
    store: DiscussionStore,
    *,
    group_id: int = -1002222222222,
    group_username: str | None = "project_chat",
) -> None:
    store.register_channel(
        channel_id=-1001111111111,
        discussion_group_id=group_id,
        owner_id=1234,
        registered_by_user_id=1234,
        channel_title="QeYsAr channel",
        channel_username="qeysar_channel",
        discussion_group_title="QeYsAr discussion",
        discussion_group_username=group_username,
    )


def test_discussion_defaults_are_available_in_the_existing_channel_access_section(
    tmp_path: Path,
) -> None:
    settings = FeatureSettingsStore(tmp_path).get("channel_access")

    assert settings["discussion_comments_enabled"] is True
    assert settings["auto_attach_comments_button"] is True


def test_discussion_settings_can_be_disabled_without_adding_a_new_section(
    tmp_path: Path,
) -> None:
    store = FeatureSettingsStore(tmp_path)
    store.set("channel_access", "auto_attach_comments_button", False)

    assert store.get("channel_access")["auto_attach_comments_button"] is False
    assert len(store.feature_ids()) == 14


def test_registration_and_list_are_scoped_to_owner_and_registering_user(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)

    assert len(store.list_for_user(1234)) == 1
    assert store.list_for_user(9999) == []
    assert store.get_channel(-1001111111111)["discussion_group_id"] == -1002222222222


def test_automatic_forward_must_match_registered_discussion_group(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)

    assert not store.record_automatic_forward(
        channel_id=-1001111111111,
        channel_message_id=55,
        discussion_group_id=-1003333333333,
        discussion_message_id=77,
    )
    assert store.get_comments_link(-1001111111111, 55) is None


def test_public_discussion_link_uses_forwarded_message_permalink(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)
    assert store.record_automatic_forward(
        channel_id=-1001111111111,
        channel_message_id=55,
        discussion_group_id=-1002222222222,
        discussion_message_id=77,
    )

    assert store.get_comments_link(-1001111111111, 55) == "https://t.me/project_chat/77"


def test_private_discussion_link_uses_private_supergroup_permalink(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store, group_username=None)
    store.record_automatic_forward(
        channel_id=-1001111111111,
        channel_message_id=55,
        discussion_group_id=-1002222222222,
        discussion_message_id=77,
    )

    assert store.get_comments_link(-1001111111111, 55) == "https://t.me/c/2222222222/77"


def test_managed_post_buttons_are_validated_and_persisted(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)
    store.register_managed_post(
        channel_id=-1001111111111,
        post_message_id=55,
        owner_id=1234,
        buttons=[
            {"title": "GitHub", "url": "https://github.com/example/repo", "style": "primary"},
            {
                "text": "📝 تکمیل فرم",
                "url": "https://t.me/QeYsAr_bot?start=form_abcdef1234",
                "style": "success",
            },
        ],
    )

    saved = store.get_managed_post(-1001111111111, 55)["buttons"]
    assert saved[0]["text"] == "GitHub"
    assert saved[1]["text"] == "📝 تکمیل فرم"

    with pytest.raises(DiscussionError):
        store.register_managed_post(
            channel_id=-1001111111111,
            post_message_id=56,
            owner_id=1234,
            buttons=[{"title": "Bad", "url": "javascript:alert(1)"}],
        )


def test_remove_channel_cleans_only_that_channels_metadata(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)
    store.record_automatic_forward(
        channel_id=-1001111111111,
        channel_message_id=55,
        discussion_group_id=-1002222222222,
        discussion_message_id=77,
    )
    assert store.remove_channel(-1001111111111, 1234)
    assert store.get_channel(-1001111111111) is None
    assert store.get_comments_link(-1001111111111, 55) is None


def test_unrelated_user_cannot_remove_discussion_registration(tmp_path: Path) -> None:
    store = DiscussionStore(tmp_path / "discussion.json")
    _register(store)

    assert not store.remove_channel(-1001111111111, 9999)
    assert store.get_channel(-1001111111111) is not None


def test_comments_button_preserves_existing_inline_rows() -> None:
    pytest.importorskip("aiogram.types")
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    original = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="GitHub", url="https://github.com/example/repo")]
        ]
    )
    updated = append_comments_button(original, "https://t.me/project_chat/77", "en-US")

    assert len(updated.inline_keyboard) == 2
    assert updated.inline_keyboard[0][0].url == "https://github.com/example/repo"
    assert updated.inline_keyboard[1][0].text == "💬 Comments"
    assert updated.inline_keyboard[1][0].url == "https://t.me/project_chat/77"


def test_comments_button_rejects_non_telegram_urls() -> None:
    pytest.importorskip("aiogram.types")
    with pytest.raises(DiscussionError):
        append_comments_button(None, "https://evil.example/comment")
