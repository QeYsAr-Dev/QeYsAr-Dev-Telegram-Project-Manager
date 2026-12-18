from __future__ import annotations

import json

import pytest
from aiogram.types import InlineKeyboardMarkup, InputRichMessage

from bot.services.rich_message_studio import (
    MAX_STUDIO_BLOCKS,
    RichMessageDraftNotFound,
    RichMessageStudioError,
    RichMessageStudioLimitError,
    RichMessageStudioStore,
    build_studio_message,
    build_studio_reply_markup,
    validate_studio_block,
    validate_studio_url,
)


def create_draft(
    store: RichMessageStudioStore,
    *,
    owner_id: int = 1001,
    title: str = "Launch announcement",
    max_drafts: int | None = 10,
) -> dict:
    return store.create_draft(owner_id, title, "en-US", max_drafts=max_drafts)


def test_create_draft_persists_and_lists_only_owner_records(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)

    assert draft["title"] == "Launch announcement"
    assert draft["language"] == "en-US"
    assert draft["blocks"] == []
    assert store.get_draft(1001, draft["id"])["id"] == draft["id"]
    assert store.get_draft(2002, draft["id"]) is None
    assert len(store.list_drafts(1001)) == 1
    assert store.list_drafts(2002) == []


def test_draft_limit_is_enforced_per_user(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    create_draft(store, max_drafts=1)

    with pytest.raises(RichMessageStudioLimitError):
        create_draft(store, title="Second draft", max_drafts=1)

    other = store.create_draft(2002, "Independent draft", "fa", max_drafts=1)
    assert other["owner_id"] == 2002


def test_zero_draft_limit_disallows_creation(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    with pytest.raises(RichMessageStudioLimitError):
        create_draft(store, max_drafts=0)


def test_invalid_user_and_title_are_rejected(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    with pytest.raises(ValueError):
        store.create_draft(0, "Valid title", "fa", max_drafts=5)
    with pytest.raises(ValueError):
        store.create_draft(1001, "x", "fa", max_drafts=5)


def test_owner_cannot_read_or_mutate_another_users_draft(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)

    with pytest.raises(RichMessageDraftNotFound):
        store.add_block(2002, draft["id"], {"type": "paragraph", "text": "Private"})
    assert store.delete_draft(2002, draft["id"]) is False
    assert store.get_draft(1001, draft["id"]) is not None


def test_block_types_are_validated_and_text_is_bounded(tmp_path):
    assert validate_studio_block({"type": "divider"}) == {"type": "divider"}
    assert validate_studio_block({"type": "paragraph", "text": "Hello"}) == {
        "type": "paragraph",
        "text": "Hello",
    }
    with pytest.raises(ValueError):
        validate_studio_block({"type": "unsupported", "text": "Hello"})
    with pytest.raises(ValueError):
        validate_studio_block({"type": "paragraph", "text": "  "})
    with pytest.raises(ValueError):
        validate_studio_block({"type": "heading", "text": "x" * 161})


def test_only_safe_absolute_urls_are_accepted():
    assert validate_studio_url("https://example.com/path") == "https://example.com/path"
    assert validate_studio_url("tg://resolve?domain=qeysar") == "tg://resolve?domain=qeysar"
    for value in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https:///missing-host",
        "https://[broken-ipv6",
        "relative/path",
    ):
        with pytest.raises(ValueError):
            validate_studio_url(value)


def test_add_block_and_button_persist_and_enforce_caps(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Hello <world>"})
    draft = store.add_button(1001, draft["id"], "Read more", "https://example.com")

    assert draft["blocks"][0]["text"] == "Hello <world>"
    assert draft["buttons"][0]["text"] == "Read more"
    with pytest.raises(RichMessageStudioLimitError):
        store.add_button(
            1001,
            draft["id"],
            "Second",
            "https://example.org",
            max_buttons=1,
        )


def test_block_count_is_bounded(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    for index in range(MAX_STUDIO_BLOCKS):
        draft = store.add_block(
            1001,
            draft["id"],
            {"type": "paragraph", "text": f"Paragraph {index}"},
        )
    with pytest.raises(RichMessageStudioLimitError):
        store.add_block(1001, draft["id"], {"type": "divider"})


def test_templates_copy_content_but_not_publication_history(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Template body"})
    draft = store.add_button(1001, draft["id"], "Visit", "https://example.com")
    template = store.save_template(1001, draft["id"], "Reusable launch", max_templates=2)

    copied = store.create_draft_from_template(1001, template["id"], max_drafts=5)
    assert copied["title"] == "Reusable launch"
    assert copied["blocks"] == draft["blocks"]
    assert copied["buttons"] == draft["buttons"]
    assert copied["published"] == []
    assert copied["previewed_updated_at"] is None
    assert copied["revision"] == 1
    assert copied["previewed_revision"] == 0
    assert copied["id"] != draft["id"]


def test_template_limits_and_cross_user_protection(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    template = store.save_template(1001, draft["id"], "First template", max_templates=1)

    with pytest.raises(RichMessageStudioLimitError):
        store.save_template(1001, draft["id"], "Second template", max_templates=1)
    assert store.get_template(2002, template["id"]) is None
    with pytest.raises(RichMessageDraftNotFound):
        store.create_draft_from_template(2002, template["id"], max_drafts=5)


def test_preview_compiles_safe_rtl_or_ltr_rich_message(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = store.create_draft(1001, "Update <Q>", "fa", max_drafts=5)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Hello <script>"})
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "link", "text": "Website", "url": "https://example.com"},
    )

    message = build_studio_message(draft)
    assert isinstance(message, InputRichMessage)
    assert message.is_rtl is True
    assert "&lt;Q&gt;" in message.html
    assert "&lt;script&gt;" in message.html
    assert 'href="https://example.com"' in message.html


def test_preview_rejects_empty_draft(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    with pytest.raises(ValueError, match="at least one"):
        build_studio_message(draft)


def test_reply_markup_is_created_from_validated_buttons(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Hello"})
    draft = store.add_button(1001, draft["id"], "Open site", "https://example.com", style="success")

    markup = build_studio_reply_markup(draft)
    assert isinstance(markup, InlineKeyboardMarkup)
    assert markup.inline_keyboard[0][0].text == "Open site"
    assert markup.inline_keyboard[0][0].url == "https://example.com"
    assert markup.inline_keyboard[0][0].style == "success"


def test_publish_history_and_retention_are_recorded(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    updated = store.mark_published(1001, draft["id"], chat_id=-100123456789, message_id=42)

    assert len(updated["published"]) == 1
    assert updated["published"][0]["chat_id"] == -100123456789
    assert updated["published"][0]["message_id"] == 42
    with pytest.raises(ValueError):
        store.mark_published(1001, draft["id"], chat_id=123, message_id=42)


def test_delete_user_data_only_removes_target_owner(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    first = create_draft(store, owner_id=1001)
    second = create_draft(store, owner_id=2002, title="Other user")
    template = store.save_template(1001, first["id"], "Private template", max_templates=5)

    assert store.delete_user_data(1001) == (1, 1)
    assert store.list_drafts(1001) == []
    assert store.list_templates(1001) == []
    assert store.get_draft(2002, second["id"]) is not None
    assert store.get_template(1001, template["id"]) is None


def test_storage_file_is_versioned_json(tmp_path):
    path = tmp_path / "studio.json"
    store = RichMessageStudioStore(path)
    create_draft(store)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert len(payload["drafts"]) == 1
    assert payload["templates"] == []


def test_update_title_and_block_preserve_link_destination(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "link", "text": "Old label", "url": "https://example.com"},
    )
    draft = store.update_draft_title(1001, draft["id"], "New title")
    draft = store.update_block(
        1001,
        draft["id"],
        0,
        {"type": "link", "text": "New label", "url": "https://example.com"},
    )

    assert draft["title"] == "New title"
    assert draft["blocks"][0] == {
        "type": "link",
        "text": "New label",
        "url": "https://example.com",
    }


def test_block_and_button_can_be_deleted_individually(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Keep"})
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Remove"})
    draft = store.add_button(1001, draft["id"], "Keep button", "https://example.com")
    draft = store.add_button(1001, draft["id"], "Remove button", "https://example.org")

    draft = store.delete_block(1001, draft["id"], 1)
    draft = store.delete_button(1001, draft["id"], 1)

    assert [block["text"] for block in draft["blocks"]] == ["Keep"]
    assert [button["text"] for button in draft["buttons"]] == ["Keep button"]


def test_saved_draft_features_are_rechecked_before_use(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    enabled = {
        "rich_message_basic": True,
        "rich_message_text": True,
        "rich_message_buttons": True,
        "rich_message_advanced_blocks": False,
    }
    monkeypatch.setattr(handler, "_feature", lambda _user_id, name: enabled.get(name, False))

    simple = {"blocks": [{"type": "paragraph", "text": "Hello"}], "buttons": []}
    advanced = {"blocks": [{"type": "heading", "text": "Hello"}], "buttons": []}
    with_buttons = {"blocks": [{"type": "paragraph", "text": "Hello"}], "buttons": [{"text": "Go"}]}

    assert handler._draft_entitlements_allow(5001, simple) is True
    assert handler._draft_entitlements_allow(5001, advanced) is False
    assert handler._draft_entitlements_allow(5001, with_buttons) is True

    enabled["rich_message_buttons"] = False
    assert handler._draft_entitlements_allow(5001, with_buttons) is False


def test_preview_is_required_for_the_latest_revision(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "First revision"})

    assert store.has_current_preview(1001, draft["id"]) is False
    previewed = store.mark_previewed(1001, draft["id"])
    assert previewed["previewed_updated_at"] == previewed["updated_at"]
    assert previewed["previewed_revision"] == previewed["revision"]
    assert store.has_current_preview(1001, draft["id"]) is True

    changed = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Second revision"})
    assert store.has_current_preview(1001, draft["id"]) is False
    assert changed["previewed_updated_at"] == previewed["previewed_updated_at"]
    assert changed["revision"] == previewed["revision"] + 1


def test_preview_marker_is_owner_scoped(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    assert store.has_current_preview(2002, draft["id"]) is False
    with pytest.raises(RichMessageDraftNotFound):
        store.mark_previewed(2002, draft["id"])


def test_preview_marker_rejects_a_revision_changed_during_rendering(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Rendered"})
    rendered_revision = draft["revision"]
    store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Concurrent edit"})

    with pytest.raises(RichMessageStudioError, match="changed"):
        store.mark_previewed(1001, draft["id"], expected_revision=rendered_revision)

    assert store.has_current_preview(1001, draft["id"]) is False


def test_button_fields_and_color_can_be_updated_independently(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Hello"})
    draft = store.add_button(1001, draft["id"], "Open", "https://example.com", style="primary")

    updated = store.update_button(1001, draft["id"], 0, title="Visit")
    assert updated["buttons"][0] == {
        "text": "Visit",
        "url": "https://example.com",
        "style": "primary",
    }
    updated = store.update_button(1001, draft["id"], 0, url="https://example.org")
    assert updated["buttons"][0]["url"] == "https://example.org"
    updated = store.update_button(
        1001, draft["id"], 0, style=None, update_style=True
    )
    assert updated["buttons"][0]["style"] is None

    with pytest.raises(ValueError):
        store.update_button(1001, draft["id"], 0, url="javascript:alert(1)")
    with pytest.raises(ValueError):
        store.update_button(1001, draft["id"], 0, title="")


def test_message_blocks_and_buttons_can_be_reordered(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "First"})
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Second"})
    draft = store.add_button(1001, draft["id"], "First button", "https://example.com")
    draft = store.add_button(1001, draft["id"], "Second button", "https://example.org")

    draft = store.move_block(1001, draft["id"], 1, "up")
    draft = store.move_button(1001, draft["id"], 0, "down")

    assert [item["text"] for item in draft["blocks"]] == ["Second", "First"]
    assert [item["text"] for item in draft["buttons"]] == ["Second button", "First button"]
    assert store.has_current_preview(1001, draft["id"]) is False


def test_rich_message_character_limit_handles_persian_utf8_text(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    for _ in range(6):
        draft = store.add_block(
            1001,
            draft["id"],
            {"type": "paragraph", "text": "آ" * 4500},
        )

    compiled = build_studio_message(draft)
    assert len(compiled.html) <= 32768
