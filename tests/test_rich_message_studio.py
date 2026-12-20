from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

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
    parse_studio_list_text,
    parse_studio_table_text,
    validate_studio_block,
    validate_studio_button,
    validate_studio_math_expression,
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


def test_template_can_be_renamed_without_changing_existing_drafts(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Original"})
    template = store.save_template(1001, draft["id"], "Old title", max_templates=5)
    copied_draft = store.create_draft_from_template(1001, template["id"], max_drafts=5)

    renamed = store.update_template_title(1001, template["id"], "New title")

    assert renamed["title"] == "New title"
    assert store.get_template(1001, template["id"])["title"] == "New title"
    assert copied_draft["title"] == "Old title"
    assert store.get_draft(1001, draft["id"])["title"] == draft["title"]


def test_template_rename_rejects_non_owner_and_invalid_titles(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    template = store.save_template(1001, draft["id"], "Private template", max_templates=5)

    with pytest.raises(RichMessageDraftNotFound):
        store.update_template_title(2002, template["id"], "Stolen title")
    with pytest.raises(ValueError):
        store.update_template_title(1001, template["id"], "x")
    assert store.get_template(1001, template["id"])["title"] == "Private template"


def test_template_duplicate_is_independent_and_enforces_plan_limit(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Original"})
    draft = store.add_button(1001, draft["id"], "Open", "https://example.com")
    source = store.save_template(1001, draft["id"], "Source template", max_templates=3)

    duplicate = store.duplicate_template(
        1001, source["id"], "Copied template", max_templates=3
    )

    assert duplicate["id"] != source["id"]
    assert duplicate["source_template_id"] == source["id"]
    assert duplicate["blocks"] == source["blocks"]
    assert duplicate["buttons"] == source["buttons"]
    assert len(store.list_templates(1001)) == 2

    updated_draft = store.create_draft_from_template(1001, duplicate["id"], max_drafts=5)
    updated_draft = store.add_block(
        1001, updated_draft["id"], {"type": "paragraph", "text": "Only in copy"}
    )
    assert len(store.get_template(1001, duplicate["id"])["blocks"]) == 1
    assert len(store.get_template(1001, source["id"])["blocks"]) == 1

    with pytest.raises(RichMessageStudioLimitError):
        store.duplicate_template(1001, source["id"], "Third template", max_templates=2)
    with pytest.raises(RichMessageDraftNotFound):
        store.duplicate_template(2002, source["id"], "Foreign copy", max_templates=5)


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
    monkeypatch.setattr(handler, "_limit", lambda _user_id, _name: 10)

    simple = {"blocks": [{"type": "paragraph", "text": "Hello"}], "buttons": []}
    advanced = {"blocks": [{"type": "heading", "text": "Hello"}], "buttons": []}
    footer = {"blocks": [{"type": "footer", "text": "More info"}], "buttons": []}
    inline_link = {
        "blocks": [
            {
                "type": "paragraph",
                "runs": [{"text": "Open", "styles": [], "url": "https://example.com"}],
            }
        ],
        "buttons": [],
    }
    with_buttons = {"blocks": [{"type": "paragraph", "text": "Hello"}], "buttons": [{"text": "Go"}]}

    assert handler._draft_entitlements_allow(5001, simple) is True
    assert handler._draft_entitlements_allow(5001, advanced) is False
    assert handler._draft_entitlements_allow(5001, footer) is False
    assert handler._draft_entitlements_allow(5001, inline_link) is False
    assert handler._draft_entitlements_allow(5001, with_buttons) is True

    enabled["rich_message_advanced_blocks"] = True
    assert handler._draft_entitlements_allow(5001, inline_link) is True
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
        "type": "url",
        "url": "https://example.com",
        "style": "primary",
        "disabled": False,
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

@pytest.mark.parametrize(
    ("style", "tag"),
    [
        ("bold", "b"),
        ("italic", "i"),
        ("underline", "u"),
        ("strikethrough", "s"),
        ("mark", "mark"),
        ("subscript", "sub"),
        ("superscript", "sup"),
        ("spoiler", "tg-spoiler"),
    ],
)
def test_text_formatting_styles_compile_to_telegram_html(tmp_path, style, tag):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "runs": [{"text": "Styled text", "styles": [style]}]},
    )

    compiled = build_studio_message(draft)
    assert f"<{tag}>Styled text</{tag}>" in compiled.html


def test_multiple_formatted_segments_can_be_appended_without_losing_previous_runs(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "runs": [{"text": "Hello ", "styles": ["bold"]}]},
    )
    draft = store.append_text_run(
        1001,
        draft["id"],
        0,
        "important",
        ["italic", "underline"],
    )
    draft = store.append_text_run(
        1001,
        draft["id"],
        0,
        " and hidden",
        ["spoiler"],
    )

    runs = draft["blocks"][0]["runs"]
    assert len(runs) == 3
    assert runs[0] == {"text": "Hello ", "styles": ["bold"]}
    assert runs[1] == {"text": "important", "styles": ["italic", "underline"]}
    assert runs[2] == {"text": " and hidden", "styles": ["spoiler"]}

    compiled = build_studio_message(draft)
    expected = (
        "<p><b>Hello </b><i><u>important</u></i>"
        "<tg-spoiler> and hidden</tg-spoiler></p>"
    )
    assert expected in compiled.html


def test_legacy_plain_text_blocks_remain_compatible_with_formatted_segments(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "text": "Legacy paragraph"},
    )
    draft = store.append_text_run(
        1001,
        draft["id"],
        0,
        " plus bold",
        ["bold"],
    )

    assert draft["blocks"][0]["runs"] == [
        {"text": "Legacy paragraph", "styles": []},
        {"text": " plus bold", "styles": ["bold"]},
    ]
    assert "<p>Legacy paragraph<b> plus bold</b></p>" in build_studio_message(draft).html


@pytest.mark.parametrize("level", [1, 2, 3, 4, 5, 6])
def test_heading_levels_h1_through_h6_are_preserved(level, tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "heading",
            "level": level,
            "runs": [{"text": f"Heading {level}", "styles": ["bold"]}],
        },
    )

    assert f"<h{level}><b>Heading {level}</b></h{level}>" in build_studio_message(draft).html


def test_footer_and_divider_are_rendered_as_native_rich_html_blocks(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "footer", "runs": [{"text": "Additional details", "styles": ["italic"]}]},
    )
    draft = store.add_block(1001, draft["id"], {"type": "divider"})

    compiled = build_studio_message(draft)
    assert "<footer><i>Additional details</i></footer>" in compiled.html
    assert "<hr/>" in compiled.html


def test_inline_links_are_validated_and_rendered_inside_formatted_segments(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "paragraph",
            "runs": [
                {
                    "text": "Official site",
                    "styles": ["bold", "underline"],
                    "url": "https://example.com/?a=1&b=2",
                },
                {
                    "text": " Telegram",
                    "styles": ["italic"],
                    "url": "tg://resolve?domain=qeysar",
                },
                {"text": " plain text", "styles": []},
            ],
        },
    )

    compiled = build_studio_message(draft)
    assert (
        '<a href="https://example.com/?a=1&amp;b=2"><b><u>Official site</u></b></a>'
        in compiled.html
    )
    assert '<a href="tg://resolve?domain=qeysar"><i> Telegram</i></a>' in compiled.html
    assert "plain text</p>" in compiled.html


def test_inline_links_reject_styles_that_cannot_nest_with_link_entities():
    for style in ("mark", "subscript", "superscript"):
        with pytest.raises(ValueError, match="Inline links can be combined"):
            validate_studio_block(
                {
                    "type": "paragraph",
                    "runs": [
                        {"text": "linked", "styles": [style], "url": "https://example.com"}
                    ],
                }
            )


def test_append_text_run_can_add_multiple_independent_inline_links(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "text": "Read: "},
    )
    draft = store.append_text_run(
        1001,
        draft["id"],
        0,
        "docs",
        ["bold"],
        url="https://docs.example.com",
    )
    draft = store.append_text_run(
        1001,
        draft["id"],
        0,
        "support",
        ["italic"],
        url="https://support.example.com",
    )

    assert draft["blocks"][0]["runs"][1]["url"] == "https://docs.example.com"
    assert draft["blocks"][0]["runs"][2]["url"] == "https://support.example.com"
    html = build_studio_message(draft).html
    assert '<a href="https://docs.example.com"><b>docs</b></a>' in html
    assert '<a href="https://support.example.com"><i>support</i></a>' in html


def test_inline_link_run_rejects_unsafe_urls_and_escapes_link_attributes(tmp_path):
    with pytest.raises(ValueError):
        validate_studio_block(
            {
                "type": "paragraph",
                "runs": [{"text": "bad", "styles": [], "url": "javascript:alert(1)"}],
            }
        )

    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    with pytest.raises(ValueError):
        store.append_text_run(
            1001,
            draft["id"],
            0,
            "unsafe",
            [],
            url="javascript:alert(1)",
        )


def test_inline_links_are_individually_preserved_when_copying_templates(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "paragraph",
            "runs": [
                {"text": "A", "styles": [], "url": "https://a.example"},
                {"text": "B", "styles": [], "url": "https://b.example"},
            ],
        },
    )
    template = store.save_template(1001, draft["id"], "Linked template", max_templates=2)
    copied = store.create_draft_from_template(1001, template["id"], max_drafts=5)

    assert [run["url"] for run in copied["blocks"][0]["runs"]] == [
        "https://a.example",
        "https://b.example",
    ]


def test_formatted_run_validation_rejects_unsupported_and_conflicting_styles():
    with pytest.raises(ValueError, match="Unsupported text formatting style"):
        validate_studio_block(
            {"type": "paragraph", "runs": [{"text": "Hello", "styles": ["blink"]}]}
        )
    with pytest.raises(ValueError, match="cannot be applied together"):
        validate_studio_block(
            {
                "type": "paragraph",
                "runs": [{"text": "Hello", "styles": ["subscript", "superscript"]}],
            }
        )


@pytest.mark.parametrize("level", [0, 7, True, "2"])
def test_heading_levels_outside_h1_through_h6_are_rejected(level):
    with pytest.raises(ValueError, match="Heading level"):
        validate_studio_block({"type": "heading", "text": "Title", "level": level})


def test_formatted_segments_are_owner_scoped_and_revisioned(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "runs": [{"text": "First", "styles": []}]},
    )
    original_revision = draft["revision"]

    with pytest.raises(RichMessageDraftNotFound):
        store.append_text_run(2002, draft["id"], 0, "unauthorized", ["bold"])

    updated = store.append_text_run(1001, draft["id"], 0, "Second", ["bold"])
    assert updated["revision"] == original_revision + 1
    assert store.has_current_preview(1001, draft["id"]) is False


def test_update_text_run_replaces_only_the_selected_segment_and_preserves_neighbors(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "paragraph",
            "runs": [
                {"text": "First", "styles": ["bold"]},
                {"text": "Second", "styles": ["italic"], "url": "https://example.com"},
                {"text": "Third", "styles": []},
            ],
        },
    )
    revision = draft["revision"]

    updated = store.update_text_run(
        1001,
        draft["id"],
        0,
        1,
        {"text": "Updated link", "styles": ["underline"], "url": "https://openai.com"},
    )

    assert updated["blocks"][0]["runs"] == [
        {"text": "First", "styles": ["bold"]},
        {"text": "Updated link", "styles": ["underline"], "url": "https://openai.com"},
        {"text": "Third", "styles": []},
    ]
    assert updated["revision"] == revision + 1
    compiled = build_studio_message(updated).html
    assert "<b>First</b>" in compiled
    assert '<a href="https://openai.com"><u>Updated link</u></a>' in compiled
    assert "Third" in compiled


def test_move_text_run_changes_only_order_inside_selected_block(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "heading",
            "level": 4,
            "runs": [
                {"text": "First", "styles": ["bold"]},
                {"text": "Second", "styles": ["italic"]},
                {"text": "Third", "styles": ["underline"]},
            ],
        },
    )
    revision = draft["revision"]

    updated = store.move_text_run(1001, draft["id"], 0, 2, "up")

    assert [run["text"] for run in updated["blocks"][0]["runs"]] == [
        "First", "Third", "Second"
    ]
    assert updated["blocks"][0]["level"] == 4
    assert updated["revision"] == revision + 1


def test_delete_text_run_removes_only_selected_segment_and_keeps_one_required(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "footer",
            "runs": [
                {"text": "Keep", "styles": []},
                {"text": "Remove", "styles": ["spoiler"]},
            ],
        },
    )

    updated = store.delete_text_run(1001, draft["id"], 0, 1)
    assert updated["blocks"][0]["runs"] == [{"text": "Keep", "styles": []}]
    with pytest.raises(ValueError, match="at least one segment"):
        store.delete_text_run(1001, draft["id"], 0, 0)


def test_text_run_mutations_are_owner_scoped_and_validate_indices(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "paragraph",
            "runs": [
                {"text": "Only", "styles": []},
                {"text": "Two", "styles": []},
            ],
        },
    )
    with pytest.raises(RichMessageDraftNotFound):
        store.update_text_run(2002, draft["id"], 0, 0, {"text": "No", "styles": []})
    with pytest.raises(RichMessageDraftNotFound):
        store.move_text_run(1001, draft["id"], 0, 9, "up")
    with pytest.raises(ValueError, match="movement direction"):
        store.move_text_run(1001, draft["id"], 0, 0, "left")
    with pytest.raises(ValueError, match="index"):
        store.delete_text_run(1001, draft["id"], -1, 0)


def test_text_run_edit_flow_preloads_existing_formatting_and_link_state(monkeypatch, tmp_path):
    import asyncio

    from bot.handlers import rich_message_studio as handler

    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "paragraph",
            "runs": [
                {"text": "First", "styles": []},
                {"text": "Link", "styles": ["bold", "italic"], "url": "https://example.com"},
            ],
        },
    )
    monkeypatch.setattr(handler, "_store", lambda: store)
    monkeypatch.setattr(handler, "_text_run_feature_allowed", lambda *_args: True)

    class FakeState:
        def __init__(self):
            self.data = {}
            self.current_state = None

        async def clear(self):
            self.data = {}
            self.current_state = None

        async def update_data(self, **kwargs):
            self.data.update(kwargs)

        async def set_state(self, value):
            self.current_state = value

        async def get_data(self):
            return dict(self.data)

    class FakeMessage:
        async def edit_text(self, text, **kwargs):
            self.text = text
            self.reply_markup = kwargs.get("reply_markup")

    state = FakeState()
    message = FakeMessage()
    asyncio.run(
        handler._begin_edit_formatted_run(
            message, state, draft["id"], "en-US", 1001, 0, 1
        )
    )

    assert state.data["studio_pending_mode"] == "update"
    assert state.data["studio_pending_block_index"] == 0
    assert state.data["studio_pending_run_index"] == 1
    assert state.data["studio_pending_styles"] == ["bold", "italic"]
    assert state.data["studio_pending_link"] is True
    callbacks = {
        button.callback_data
        for row in message.reply_markup.inline_keyboard
        for button in row
    }
    assert f"studio:fmt-link:{draft['id']}" in callbacks


def test_formatted_segment_persistence_updates_existing_run(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    class FakeStore:
        def __init__(self):
            self.args = None

        def update_text_run(self, *args):
            self.args = args
            return {"updated": True}

    store = FakeStore()
    monkeypatch.setattr(handler, "_store", lambda: store)
    result = handler._persist_formatted_segment(
        1001,
        {
            "studio_draft_id": "draft-id",
            "studio_pending_type": "paragraph",
            "studio_pending_mode": "update",
            "studio_pending_block_index": 2,
            "studio_pending_run_index": 4,
            "studio_pending_styles": ["underline"],
        },
        "Updated segment",
        url="https://example.com/new",
    )

    assert result == {"updated": True}
    assert store.args == (
        1001,
        "draft-id",
        2,
        4,
        {
            "text": "Updated segment",
            "styles": ["underline"],
            "url": "https://example.com/new",
        },
    )


def test_text_run_feature_gate_requires_advanced_plan_for_inline_links(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    enabled = {"rich_message_text"}
    monkeypatch.setattr(handler, "_feature", lambda _uid, name: name in enabled)
    paragraph = {
        "type": "paragraph",
        "runs": [{"text": "Plain", "styles": []}],
    }
    linked_run = {
        "text": "Link",
        "styles": ["bold"],
        "url": "https://example.com",
    }

    assert handler._text_run_feature_allowed(1001, paragraph) is True
    assert handler._text_run_feature_allowed(1001, paragraph, linked_run) is False
    enabled.add("rich_message_advanced_blocks")
    assert handler._text_run_feature_allowed(1001, paragraph, linked_run) is True


def test_text_run_manager_keyboards_offer_individual_actions_and_pagination():
    from bot.handlers import rich_message_studio as handler

    runs = [{"text": f"Segment {index}", "styles": []} for index in range(12)]
    runs[1]["url"] = "https://example.com"
    keyboard = handler._text_run_list_keyboard("a" * 32, 2, runs, "en-US", page=0)
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = {button.callback_data for button in buttons}
    run_buttons = [
        button
        for button in buttons
        if button.callback_data.startswith("studio:run-manage:")
    ]
    assert len(run_buttons) == 10
    assert f"studio:run-manage:{'a' * 32}:2:0" in callbacks
    assert f"studio:run-list:{'a' * 32}:2:1" in callbacks

    manage = handler._text_run_manage_keyboard("a" * 32, 2, 1, "en-US")
    manage_callbacks = {
        button.callback_data for row in manage.inline_keyboard for button in row
    }
    assert f"studio:run-edit:{'a' * 32}:2:1" in manage_callbacks
    assert f"studio:run-move:{'a' * 32}:2:1:up" in manage_callbacks
    assert f"studio:run-delete:{'a' * 32}:2:1" in manage_callbacks


def test_formatting_keyboard_exposes_all_eight_styles_and_apply_action():
    from bot.handlers import rich_message_studio as handler

    keyboard = handler._text_style_keyboard(
        "a" * 32,
        "en-US",
        ["bold", "spoiler"],
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = {button.callback_data for button in buttons}

    assert len(buttons) == 11
    assert "studio:fmt:" + ("a" * 32) + ":b" in callbacks
    assert "studio:fmt:" + ("a" * 32) + ":sp" in callbacks
    assert "studio:fmt-link:" + ("a" * 32) in callbacks
    assert "studio:fmt-apply:" + ("a" * 32) in callbacks
    assert any("inline text link" in button.text.lower() for button in buttons)
    assert any(button.text.endswith("Bold") for button in buttons)


def test_heading_size_keyboard_offers_every_level_h1_through_h6():
    from bot.handlers import rich_message_studio as handler

    keyboard = handler._heading_size_keyboard("b" * 32, "en-US")
    callbacks = {
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    }

    assert {
        f"studio:heading-size:{'b' * 32}:{level}"
        for level in range(1, 7)
    } <= callbacks



def test_block_list_keyboard_paginates_in_order_and_keeps_absolute_indexes():
    from bot.handlers import rich_message_studio as handler

    draft = {
        "id": "c" * 32,
        "blocks": [
            {"type": "paragraph", "text": f"Paragraph {index}"}
            for index in range(23)
        ],
    }

    first_page = handler._block_list_keyboard(draft, "en-US", page=0)
    first_buttons = [button for row in first_page.inline_keyboard for button in row]
    first_block_buttons = [
        button for button in first_buttons
        if button.callback_data.startswith("studio:block-manage:")
    ]
    assert len(first_block_buttons) == 10
    assert first_block_buttons[0].callback_data == f"studio:block-manage:{'c' * 32}:0:0"
    assert first_block_buttons[-1].callback_data == f"studio:block-manage:{'c' * 32}:9:0"
    assert f"studio:block-list:{'c' * 32}:1" in {
        button.callback_data for button in first_buttons
    }

    last_page = handler._block_list_keyboard(draft, "en-US", page=99)
    last_buttons = [button for row in last_page.inline_keyboard for button in row]
    last_block_buttons = [
        button for button in last_buttons
        if button.callback_data.startswith("studio:block-manage:")
    ]
    assert len(last_block_buttons) == 3
    assert last_block_buttons[0].callback_data == f"studio:block-manage:{'c' * 32}:20:2"
    assert last_block_buttons[-1].callback_data == f"studio:block-manage:{'c' * 32}:22:2"


def test_template_manager_keyboard_offers_use_rename_duplicate_and_delete():
    from bot.handlers import rich_message_studio as handler

    template_id = "e" * 32
    keyboard = handler._template_list_keyboard(
        [{"id": template_id, "title": "Reusable template"}], "en-US", page=0
    )
    callbacks = {
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    }

    assert f"studio:template-use:{template_id}" in callbacks
    assert f"studio:template-rename:{template_id}:0" in callbacks
    assert f"studio:template-duplicate:{template_id}:0" in callbacks
    assert f"studio:template-delete:{template_id}:0" in callbacks


def test_template_delete_requires_an_explicit_confirmation():
    from bot.handlers import rich_message_studio as handler

    template_id = "f" * 32
    keyboard = handler._template_delete_confirmation_keyboard(template_id, 3, "en-US")
    callbacks = [
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    ]

    assert callbacks == [
        f"studio:template-delete-yes:{template_id}:3",
        "studio:templates-page:3",
    ]


def test_draft_keyboard_uses_a_single_paginated_block_manager(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    monkeypatch.setattr(handler, "_feature", lambda _uid, _name: False)
    draft = {
        "id": "d" * 32,
        "title": "Composition",
        "blocks": [
            {"type": "paragraph", "text": f"Block {index}"}
            for index in range(18)
        ],
        "buttons": [],
    }

    keyboard = handler._draft_keyboard(draft, "en-US", 1001)
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    block_manager_buttons = [
        button for button in buttons
        if button.callback_data == f"studio:block-list:{'d' * 32}:0"
    ]
    direct_block_buttons = [
        button for button in buttons
        if button.callback_data.startswith("studio:block-manage:")
    ]
    assert len(block_manager_buttons) == 1
    assert "18" in block_manager_buttons[0].text
    assert direct_block_buttons == []


def test_block_summary_handles_formatted_runs_and_heading_levels():
    from bot.handlers import rich_message_studio as handler

    heading = {
        "type": "heading",
        "level": 2,
        "runs": [
            {"text": "  Release", "styles": ["bold"]},
            {"text": " notes\nfor users", "styles": []},
        ],
    }
    assert handler._block_summary(heading, "en-US") == "Heading H2 · Release notes for users"
    assert handler._block_summary({"type": "divider"}, "fa") == "جداکننده"


def test_preview_review_report_counts_content_and_escapes_user_text():
    from bot.handlers import rich_message_studio as handler

    draft = {
        "id": "e" * 32,
        "title": "<Launch & Learn>",
        "revision": 7,
        "blocks": [
            {
                "type": "paragraph",
                "runs": [
                    {"text": "Visit", "styles": ["bold"], "url": "https://example.com"},
                    {"text": " the site", "styles": []},
                ],
            },
            {"type": "heading", "level": 2, "text": "Agenda"},
            {"type": "link", "text": "Documentation", "url": "https://docs.example.com"},
            {"type": "divider"},
        ],
        "buttons": [{"text": "Open", "url": "https://example.com"}],
    }

    report = handler._preview_review_report(draft, "en-US")

    assert "&lt;Launch &amp; Learn&gt;" in report
    assert "Blocks: 4" in report
    assert "Inline links: 2" in report
    assert "Buttons: 1" in report
    assert "Revision: 7" in report
    assert "<b>01.</b> Paragraph · Visit the site" in report
    assert "<b>02.</b> Heading H2 · Agenda" in report
    assert "<b>03.</b> Link · Documentation" in report
    assert "<Launch & Learn>" not in report


def test_preview_review_report_limits_outline_and_reports_remaining_blocks():
    from bot.handlers import rich_message_studio as handler

    draft = {
        "title": "Long composition",
        "revision": 1,
        "blocks": [
            {"type": "paragraph", "text": f"Block {index}"}
            for index in range(15)
        ],
        "buttons": [],
    }

    report = handler._preview_review_report(draft, "en-US")

    assert "<b>12.</b> Paragraph · Block 11" in report
    assert "… 3 more block(s)" in report
    assert "13. Paragraph" not in report


def test_preview_review_keyboard_links_back_to_edit_publish_and_block_manager():
    from bot.handlers import rich_message_studio as handler

    draft_id = "f" * 32
    keyboard = handler._preview_review_keyboard(draft_id, "en-US")
    callbacks = {
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    }

    assert f"studio:open:{draft_id}" in callbacks
    assert f"studio:publish:{draft_id}" in callbacks
    assert f"studio:block-list:{draft_id}:0" in callbacks



def test_studio_button_quota_is_derived_from_qdiamond_limit(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 5)
    assert handler._studio_button_limit(1001) == 5

    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 10)
    assert handler._studio_button_limit(1001) == 10

    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 500)
    assert handler._studio_button_limit(1001) == handler.MAX_OWNER_STUDIO_BUTTONS

    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: None)
    assert handler._studio_button_limit(1001) == handler.MAX_OWNER_STUDIO_BUTTONS


def test_draft_entitlements_reject_buttons_above_current_plan_limit(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    monkeypatch.setattr(handler, "_feature", lambda _uid, _feature: True)
    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 2)
    draft = {
        "blocks": [{"type": "paragraph", "text": "Message"}],
        "buttons": [
            {"text": "One", "url": "https://example.com"},
            {"text": "Two", "url": "https://example.org"},
        ],
    }
    assert handler._draft_entitlements_allow(1001, draft)
    draft["buttons"].append({"text": "Three", "url": "https://example.net"})
    assert not handler._draft_entitlements_allow(1001, draft)


def test_draft_without_buttons_is_not_rejected_by_zero_button_quota(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    monkeypatch.setattr(handler, "_feature", lambda _uid, _feature: True)
    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 0)
    draft = {"blocks": [{"type": "paragraph", "text": "Message"}], "buttons": []}
    assert handler._draft_entitlements_allow(1001, draft)


def test_template_search_finds_title_block_content_and_button_url(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store, title="Spring campaign")
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "paragraph", "text": "A special welcome for new members"},
    )
    draft = store.add_button(1001, draft["id"], "Visit shop", "https://shop.example.com")
    template = store.save_template(1001, draft["id"], "Reusable launch", max_templates=5)

    assert store.list_templates(1001, query="  WELCOME ")[0]["id"] == template["id"]
    assert store.list_templates(1001, query="SHOP.EXAMPLE") [0]["id"] == template["id"]
    assert store.list_templates(1001, query="new members")[0]["id"] == template["id"]
    assert store.list_templates(2002, query="welcome") == []


def test_template_categories_are_persisted_and_owner_scoped(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    template = store.save_template(1001, draft["id"], "Product launch", max_templates=5)

    categorized = store.set_template_category(1001, template["id"], "product")

    assert categorized["category"] == "product"
    assert store.list_templates(1001, category="product")[0]["id"] == template["id"]
    assert store.list_templates(1001, category="news") == []
    with pytest.raises(RichMessageDraftNotFound):
        store.set_template_category(2002, template["id"], "news")
    with pytest.raises(ValueError):
        store.set_template_category(1001, template["id"], "unknown")


def test_template_favorites_can_be_set_and_filtered_without_cross_user_access(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    first = store.save_template(1001, draft["id"], "First template", max_templates=5)
    second = store.save_template(1001, draft["id"], "Second template", max_templates=5)

    favorite = store.set_template_favorite(1001, first["id"], True)

    assert favorite["favorite"] is True
    assert [item["id"] for item in store.list_templates(1001, favorites_only=True)] == [first["id"]]
    assert store.toggle_template_favorite(1001, first["id"])["favorite"] is False
    assert store.toggle_template_favorite(1001, first["id"])["favorite"] is True
    assert store.list_templates(2002, favorites_only=True) == []
    with pytest.raises(RichMessageDraftNotFound):
        store.set_template_favorite(2002, second["id"], True)
    with pytest.raises(TypeError):
        store.set_template_favorite(1001, second["id"], 1)


def test_template_filters_can_be_combined_and_sorted_by_name(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    zulu = store.save_template(1001, draft["id"], "Zulu product", max_templates=10)
    alpha = store.save_template(1001, draft["id"], "Alpha product", max_templates=10)
    other = store.save_template(1001, draft["id"], "Alpha news", max_templates=10)
    store.set_template_category(1001, zulu["id"], "product")
    store.set_template_category(1001, alpha["id"], "product")
    store.set_template_category(1001, other["id"], "news")
    store.set_template_favorite(1001, zulu["id"], True)
    store.set_template_favorite(1001, alpha["id"], True)

    result = store.list_templates(
        1001,
        query="product",
        category="product",
        favorites_only=True,
        sort="name",
    )

    assert [item["title"] for item in result] == ["Alpha product", "Zulu product"]


def test_template_sort_orders_newest_oldest_and_name(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    zulu = store.save_template(1001, draft["id"], "Zulu", max_templates=5)
    alpha = store.save_template(1001, draft["id"], "Alpha", max_templates=5)
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in payload["templates"]}
    by_id[zulu["id"]]["created_at"] = "2026-01-01T00:00:00+00:00"
    by_id[alpha["id"]]["created_at"] = "2026-02-01T00:00:00+00:00"
    store.path.write_text(json.dumps(payload), encoding="utf-8")

    assert [item["id"] for item in store.list_templates(1001, sort="newest")] == [
        alpha["id"], zulu["id"]
    ]
    assert [item["id"] for item in store.list_templates(1001, sort="oldest")] == [
        zulu["id"], alpha["id"]
    ]
    assert [item["title"] for item in store.list_templates(1001, sort="name")] == [
        "Alpha", "Zulu"
    ]
    with pytest.raises(ValueError):
        store.list_templates(1001, sort="random")
    with pytest.raises(ValueError):
        store.list_templates(1001, query="x" * 65)


def test_duplicate_template_keeps_category_but_not_favorite_state(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    source = store.save_template(1001, draft["id"], "Original", max_templates=5)
    store.set_template_category(1001, source["id"], "education")
    store.set_template_favorite(1001, source["id"], True)

    duplicate = store.duplicate_template(
        1001, source["id"], "Independent copy", max_templates=5
    )

    assert duplicate["category"] == "education"
    assert duplicate["favorite"] is False
    assert store.get_template(1001, source["id"])["favorite"] is True


def test_legacy_template_records_receive_default_metadata(tmp_path):
    path = tmp_path / "studio.json"
    store = RichMessageStudioStore(path)
    draft = create_draft(store)
    template = store.save_template(1001, draft["id"], "Legacy template", max_templates=5)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["templates"][0].pop("category")
    payload["templates"][0].pop("favorite")
    path.write_text(json.dumps(payload), encoding="utf-8")

    listed = store.list_templates(1001)[0]

    assert listed["id"] == template["id"]
    assert listed.get("category", "general") == "general"
    assert listed.get("favorite", False) is False
    assert store.list_templates(1001, category="general")[0]["id"] == template["id"]


def test_template_library_keyboard_exposes_search_filters_sort_favorites_and_categories():
    from bot.handlers import rich_message_studio as handler

    template_id = "a" * 32
    keyboard = handler._template_list_keyboard(
        [{"id": template_id, "title": "Launch", "category": "marketing", "favorite": True}],
        "en-US",
        page=0,
        category_filter="marketing",
        favorites_only=True,
        sort="name",
        search_active=True,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = {button.callback_data for button in buttons}

    assert "studio:tsearch" in callbacks
    assert "studio:tclear" in callbacks
    assert "studio:tfavfilter" in callbacks
    assert "studio:tsort" in callbacks
    assert "studio:tfilter:marketing" in callbacks
    assert f"studio:tfav:{template_id}" in callbacks
    assert f"studio:tcatopen:{template_id}" in callbacks
    assert f"studio:template-export:{template_id}" in callbacks
    assert "studio:template-import" in callbacks
    assert all(len(callback.encode("utf-8")) <= 64 for callback in callbacks)


def test_template_category_keyboard_offers_all_supported_categories():
    from bot.handlers import rich_message_studio as handler

    template_id = "b" * 32
    keyboard = handler._template_category_keyboard(template_id, "en-US", page=2)
    callbacks = {
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    }

    assert f"studio:tcat:{template_id}:general" in callbacks
    assert f"studio:tcat:{template_id}:announce" in callbacks
    assert "studio:templates-page:2" in callbacks
    assert all(len(callback.encode("utf-8")) <= 64 for callback in callbacks)


# Portable template import/export tests (Feature 12).
def test_template_export_import_round_trip_excludes_private_metadata(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    store.add_block(1001, draft["id"], {"type": "paragraph", "text": "Hello"})
    store.add_button(
        1001, draft["id"], "Visit", "https://example.com", style="success", max_buttons=5
    )
    template = store.save_template(1001, draft["id"], "Portable template", max_templates=5)
    store.set_template_category(1001, template["id"], "marketing")
    store.set_template_favorite(1001, template["id"], True)

    exported = store.export_template(1001, template["id"])
    portable = json.loads(exported)
    assert portable["format"] == "qbutton-template"
    assert portable["version"] == 1
    assert "owner_id" not in portable and "id" not in portable and "favorite" not in portable

    imported = store.import_template(2002, exported, max_templates=5, max_buttons=5)
    assert imported["owner_id"] == 2002
    assert imported["id"] != template["id"]
    assert imported["title"] == "Portable template"
    assert imported["category"] == "marketing"
    assert imported["favorite"] is False
    assert imported["blocks"] == template["blocks"]
    assert imported["buttons"] == template["buttons"]
    assert store.get_template(1001, imported["id"]) is None


def test_template_export_is_owner_scoped(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    template = store.save_template(1001, draft["id"], "Private template", max_templates=5)
    with pytest.raises(RichMessageDraftNotFound):
        store.export_template(2002, template["id"])


def test_template_import_enforces_template_and_button_quotas(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    store.add_button(1001, draft["id"], "Visit", "https://example.com", max_buttons=5)
    template = store.save_template(1001, draft["id"], "Quota template", max_templates=5)
    exported = store.export_template(1001, template["id"])

    with pytest.raises(RichMessageStudioLimitError):
        store.import_template(2002, exported, max_templates=0, max_buttons=5)
    with pytest.raises(RichMessageStudioLimitError):
        store.import_template(2002, exported, max_templates=5, max_buttons=0)


def test_template_import_rejects_invalid_format_version_and_url(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    base = {
        "format": "qbutton-template",
        "version": 1,
        "title": "Imported template",
        "language": "en-US",
        "category": "general",
        "blocks": [],
        "buttons": [],
    }
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps({**base, "version": True}), max_templates=5)
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps({**base, "format": "unknown"}), max_templates=5)
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps({**base, "language": []}), max_templates=5)
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps({**base, "category": []}), max_templates=5)
    invalid_style = {
        **base,
        "buttons": [{"text": "Bad", "url": "https://example.com", "style": []}],
    }
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps(invalid_style), max_templates=5)
    unsafe = {
        **base,
        "buttons": [{"text": "Bad", "url": "javascript:alert(1)", "style": "primary"}],
    }
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps(unsafe), max_templates=5)


def test_template_import_rejects_unknown_fields_and_oversized_content(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    base = {
        "format": "qbutton-template",
        "version": 1,
        "title": "Imported template",
        "language": "en-US",
        "category": "general",
        "blocks": [],
        "buttons": [],
    }
    with pytest.raises(ValueError):
        store.import_template(1001, json.dumps({**base, "owner_id": 987}), max_templates=5)
    with pytest.raises(RichMessageStudioLimitError):
        store.import_template(1001, b" " * (256 * 1024 + 1), max_templates=5)


def test_template_import_creates_independent_records_within_category(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    source = store.save_template(1001, draft["id"], "Source template", max_templates=5)
    exported = store.export_template(1001, source["id"])
    imported = store.import_template(1001, exported, max_templates=5)
    assert imported["id"] != source["id"]
    assert len(store.list_templates(1001)) == 2


@pytest.mark.parametrize(
    ("style", "expected_tag"),
    [("bullet", "ul"), ("ordered", "ol"), ("checklist", "ul")],
)
def test_list_blocks_validate_and_render_native_telegram_lists(tmp_path, style, expected_tag):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    block = {
        "type": "list",
        "list_style": style,
        "items": [
            {"text": "First", "checked": True} if style == "checklist" else {"text": "First"},
            (
                {
                    "text": "Second",
                    "checked": False,
                    "children": [{"text": "Nested", "checked": False}],
                }
                if style == "checklist"
                else {"text": "Second", "children": [{"text": "Nested"}]}
            ),
        ],
    }
    if style == "ordered":
        block.update({"ordered_type": "a", "start": 3})
    draft = store.add_block(1001, draft["id"], block)
    rendered = build_studio_message(draft).html
    assert f"<{expected_tag}" in rendered
    assert "First" in rendered and "Nested" in rendered
    if style == "ordered":
        assert '<ol type="a" start="3">' in rendered
    if style == "checklist":
        assert '<input type="checkbox" checked>' in rendered
        assert '<input type="checkbox">' in rendered


def test_list_validator_rejects_bad_types_empty_items_and_invalid_checkbox_state():
    with pytest.raises(ValueError):
        validate_studio_block({"type": "list", "list_style": "mixed", "items": [{"text": "x"}]})
    with pytest.raises(ValueError):
        validate_studio_block({"type": "list", "list_style": "bullet", "items": []})
    with pytest.raises(ValueError):
        validate_studio_block(
            {"type": "list", "list_style": "bullet", "items": [{"text": "x", "checked": True}]}
        )
    with pytest.raises(TypeError):
        validate_studio_block(
            {"type": "list", "list_style": "checklist", "items": [{"text": "x", "checked": "yes"}]}
        )
    with pytest.raises(ValueError):
        validate_studio_block(
            {"type": "list", "list_style": "ordered", "ordered_type": "z", "items": [{"text": "x"}]}
        )


def test_list_validation_bounds_total_items_and_nesting():
    too_many = [{"text": f"Item {index}"} for index in range(51)]
    with pytest.raises(RichMessageStudioLimitError):
        validate_studio_block({"type": "list", "list_style": "bullet", "items": too_many})
    deeply_nested = {"text": "level"}
    for _ in range(4):
        deeply_nested = {"text": "level", "children": [deeply_nested]}
    with pytest.raises(ValueError):
        validate_studio_block({"type": "list", "list_style": "bullet", "items": [deeply_nested]})


def test_parse_studio_list_text_supports_nested_bullets_and_numbered_items():
    parsed = parse_studio_list_text("- Parent\n  - Child\n    - Grandchild\n- Next", "bullet")
    assert parsed == [
        {"text": "Parent", "children": [{"text": "Child", "children": [{"text": "Grandchild"}]}]},
        {"text": "Next"},
    ]
    numbered = parse_studio_list_text("1. First\n2. Second", "ordered")
    assert numbered == [{"text": "First"}, {"text": "Second"}]


def test_parse_studio_list_text_reads_checklist_state_and_rejects_bad_indent():
    parsed = parse_studio_list_text("[x] Done\n[ ] Pending", "checklist")
    assert parsed == [
        {"text": "Done", "checked": True},
        {"text": "Pending", "checked": False},
    ]
    with pytest.raises(ValueError):
        parse_studio_list_text("Parent\n   Child", "bullet")
    with pytest.raises(ValueError):
        parse_studio_list_text("  Child", "bullet")


def test_import_export_round_trip_preserves_list_blocks(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001, draft["id"],
        {"type": "list", "list_style": "checklist", "items": [{"text": "Done", "checked": True}]},
    )
    template = store.save_template(1001, draft["id"], "Checklist", max_templates=5)
    payload = store.export_template(1001, template["id"])
    imported = store.import_template(2002, payload, max_templates=5)
    assert imported["blocks"][0]["list_style"] == "checklist"
    assert imported["blocks"][0]["items"][0]["checked"] is True


def test_list_type_keyboard_exposes_bullets_numbering_styles_and_checklist():
    from bot.handlers import rich_message_studio as handler

    keyboard = handler._list_type_keyboard("a" * 32, "en-US")
    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
    assert callbacks[:7] == [
        f"studio:list-type:{'a' * 32}:bullet",
        f"studio:list-type:{'a' * 32}:ordered-1",
        f"studio:list-type:{'a' * 32}:ordered-a",
        f"studio:list-type:{'a' * 32}:ordered-A",
        f"studio:list-type:{'a' * 32}:ordered-i",
        f"studio:list-type:{'a' * 32}:ordered-I",
        f"studio:list-type:{'a' * 32}:checklist",
    ]


def test_list_block_summary_shows_item_count():
    from bot.handlers import rich_message_studio as handler

    block = {
        "type": "list",
        "list_style": "bullet",
        "items": [{"text": "One"}, {"text": "Two"}],
    }
    assert handler._block_summary(block, "en-US") == "List · 2 items"


def test_list_item_text_is_html_escaped_before_rendering(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {
            "type": "list",
            "list_style": "bullet",
            "items": [{"text": "<script>alert(1)</script>"}],
        },
    )
    rendered = build_studio_message(draft).html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "<script>" not in rendered


def test_parse_studio_list_text_rejects_tab_indentation_and_oversized_items():
    with pytest.raises(ValueError):
        parse_studio_list_text("Parent\n\tChild", "bullet")
    with pytest.raises(ValueError):
        parse_studio_list_text("x" * 501, "bullet")


@pytest.mark.parametrize(
    ("quote_style", "expected"),
    [
        ("standard", "<blockquote><p>Quoted &lt;text&gt;</p></blockquote>"),
        ("expandable", "<blockquote expandable><p>Quoted &lt;text&gt;</p></blockquote>"),
        ("pullquote", "<aside>Quoted &lt;text&gt;</aside>"),
    ],
)
def test_quote_styles_render_with_native_telegram_markup(tmp_path, quote_style, expected):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "quote", "text": "Quoted <text>", "quote_style": quote_style},
    )

    message = build_studio_message(draft)

    assert expected in message.html


def test_legacy_quote_defaults_to_standard_blockquote(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(1001, draft["id"], {"type": "quote", "text": "Legacy quote"})
    assert draft["blocks"][0]["quote_style"] == "standard"
    assert "<blockquote><p>Legacy quote</p></blockquote>" in build_studio_message(draft).html


def test_quote_credit_is_escaped_and_rendered_in_standard_expandable_and_pullquote_styles(tmp_path):
    expected_fragments = {
        "standard": "<blockquote><p>Quote</p><cite>Author &amp; source</cite></blockquote>",
        "expandable": (
            "<blockquote expandable><p>Quote</p>"
            "<cite>Author &amp; source</cite></blockquote>"
        ),
        "pullquote": "<aside>Quote<cite>Author &amp; source</cite></aside>",
    }
    for quote_style, expected in expected_fragments.items():
        store = RichMessageStudioStore(tmp_path / f"{quote_style}.json")
        draft = create_draft(store)
        draft = store.add_block(
            1001,
            draft["id"],
            {
                "type": "quote",
                "text": "Quote",
                "quote_style": quote_style,
                "credit": "Author & source",
            },
        )
        assert expected in build_studio_message(draft).html


def test_quote_style_and_credit_are_validated():
    assert validate_studio_block(
        {"type": "quote", "text": "Quote", "quote_style": "pullquote", "credit": "Author"}
    ) == {
        "type": "quote",
        "text": "Quote",
        "quote_style": "pullquote",
        "credit": "Author",
    }
    with pytest.raises(ValueError, match="quotation style"):
        validate_studio_block({"type": "quote", "text": "Quote", "quote_style": "unknown"})
    with pytest.raises(TypeError, match="credit"):
        validate_studio_block({"type": "quote", "text": "Quote", "credit": 42})
    with pytest.raises(ValueError, match="1–120"):
        validate_studio_block({"type": "quote", "text": "Quote", "credit": "x" * 121})
    with pytest.raises(ValueError, match="1–120"):
        validate_studio_block({"type": "quote", "text": "Quote", "credit": "  "})



def test_quote_style_keyboard_exposes_standard_expandable_and_pullquote_options():
    from bot.handlers import rich_message_studio as handler

    keyboard = handler._quote_style_keyboard("d" * 32, "en-US")
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert callbacks == [
        f"studio:quote-style:{'d' * 32}:standard",
        f"studio:quote-style:{'d' * 32}:expandable",
        f"studio:quote-style:{'d' * 32}:pullquote",
        f"studio:open:{'d' * 32}",
    ]


def test_quote_block_summary_shows_visual_style_and_text():
    from bot.handlers import rich_message_studio as handler

    block = {
        "type": "quote",
        "text": "A useful quotation",
        "quote_style": "expandable",
        "credit": "A source",
    }
    summary = handler._block_summary(block, "en-US")
    assert "Expandable" in summary
    assert "A useful quotation" in summary


# Details / Summary block coverage.
def test_details_block_defaults_to_closed_and_normalizes_text():
    block = validate_studio_block(
        {
            "type": "details",
            "summary": "  More information  ",
            "body": "  First paragraph\n\nSecond paragraph  ",
        }
    )
    assert block == {
        "type": "details",
        "summary": "More information",
        "body": "First paragraph\n\nSecond paragraph",
        "is_open": False,
    }


def test_details_block_accepts_expanded_initial_state():
    block = validate_studio_block(
        {"type": "details", "summary": "FAQ", "body": "Answer", "is_open": True}
    )
    assert block["is_open"] is True


@pytest.mark.parametrize(
    "block",
    [
        {"type": "details", "summary": "", "body": "Content"},
        {"type": "details", "summary": "x" * 121, "body": "Content"},
        {"type": "details", "summary": "Summary", "body": "  "},
        {"type": "details", "summary": "Summary", "body": "x" * 5001},
        {"type": "details", "summary": "Summary", "body": "Content", "is_open": "yes"},
    ],
)
def test_details_block_rejects_invalid_summary_body_or_open_state(block):
    with pytest.raises((TypeError, ValueError)):
        validate_studio_block(block)


def test_details_block_compiles_safe_html_and_paragraphs(tmp_path):
    from bot.services.rich_message_studio import build_studio_message

    draft = {
        "title": "Details preview",
        "language": "en-US",
        "blocks": [
            {
                "type": "details",
                "summary": "Question <one>",
                "body": "Answer <safe>\n\nSecond paragraph & note",
                "is_open": True,
            }
        ],
    }
    rendered = build_studio_message(draft).html
    assert "<details open><summary>Question &lt;one&gt;</summary>" in rendered
    assert "<p>Answer &lt;safe&gt;</p>" in rendered
    assert "<p>Second paragraph &amp; note</p>" in rendered
    assert "</details>" in rendered
    assert "<safe>" not in rendered


def test_details_block_compiles_closed_without_open_attribute():
    rendered = build_studio_message(
        {
            "title": "Details preview",
            "language": "en-US",
            "blocks": [
                {"type": "details", "summary": "FAQ", "body": "Answer", "is_open": False}
            ],
        }
    ).html
    assert "<details><summary>FAQ</summary>" in rendered
    assert "<details open>" not in rendered


def test_details_block_is_preserved_in_store_and_update(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001,
        draft["id"],
        {"type": "details", "summary": "FAQ", "body": "Answer", "is_open": False},
    )
    updated = store.update_block(
        1001,
        draft["id"],
        0,
        {"type": "details", "summary": "Updated FAQ", "body": "Updated answer", "is_open": True},
    )
    assert updated["blocks"][0]["summary"] == "Updated FAQ"
    assert updated["blocks"][0]["is_open"] is True



def test_details_open_keyboard_offers_open_and_closed_initial_states():
    from bot.handlers import rich_message_studio as handler

    keyboard = handler._details_open_keyboard("d" * 32, "en-US")
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert callbacks == [
        f"studio:details-open:{'d' * 32}:closed",
        f"studio:details-open:{'d' * 32}:open",
        f"studio:open:{'d' * 32}",
    ]


def test_details_block_summary_uses_visible_summary_text():
    from bot.handlers import rich_message_studio as handler

    block = {
        "type": "details",
        "summary": "Frequently asked question",
        "body": "The answer",
        "is_open": False,
    }
    assert handler._block_summary(block, "en-US") == "Details · Frequently asked question"


def test_saved_draft_details_entitlement_is_rechecked(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    enabled = {
        "rich_message_basic": True,
        "rich_message_advanced_blocks": False,
    }
    monkeypatch.setattr(handler, "_feature", lambda _uid, name: enabled.get(name, False))
    monkeypatch.setattr(handler, "_limit", lambda _uid, _name: 10)
    draft = {
        "blocks": [
            {"type": "details", "summary": "FAQ", "body": "Answer", "is_open": False}
        ],
        "buttons": [],
    }
    assert not handler._draft_entitlements_allow(1001, draft)
    enabled["rich_message_advanced_blocks"] = True
    assert handler._draft_entitlements_allow(1001, draft)


# Advanced table block tests -------------------------------------------------

def _table_block(rows=None, **overrides):
    if rows is None:
        rows = [
            [
                {"text": "Name", "is_header": True},
                {"text": "Value", "is_header": True},
            ],
            [{"text": "Alpha"}, {"text": "10"}],
        ]
    result = {
        "type": "table",
        "columns": 2,
        "rows": rows,
        "is_bordered": True,
        "is_striped": False,
        "is_compact": False,
    }
    result.update(overrides)
    return result


def test_table_block_is_normalized_with_native_table_settings():
    block = validate_studio_block(_table_block(caption="  Price list  "))
    assert block["type"] == "table"
    assert block["columns"] == 2
    assert block["caption"] == "Price list"
    assert block["is_bordered"] is True
    assert block["rows"][0][0]["is_header"] is True
    assert block["rows"][1][1]["align"] == "left"
    assert block["rows"][1][1]["valign"] == "middle"


def test_table_block_rejects_non_rectangular_rows_and_invalid_column_limits():
    with pytest.raises(ValueError, match="configured column count"):
        validate_studio_block(_table_block(rows=[[{"text": "A"}], [{"text": "B"}, {"text": "C"}]]))
    with pytest.raises(RichMessageStudioLimitError):
        validate_studio_block(_table_block(columns=21, rows=[[{"text": "x"}] * 21]))


def test_table_block_rejects_invalid_cell_alignment_and_cell_text_bounds():
    rows = [[{"text": "x", "align": "justify"}, {"text": "y"}], [{"text": "a"}, {"text": "b"}]]
    with pytest.raises(ValueError, match="alignment"):
        validate_studio_block(_table_block(rows=rows))
    rows[0][0] = {"text": "x" * 1001}
    with pytest.raises(ValueError, match="1000"):
        validate_studio_block(_table_block(rows=rows))


def test_table_block_validates_cell_row_and_column_spans():
    rows = [
        [{"text": "Merged", "colspan": 2}, {"text": ""}],
        [{"text": "A"}, {"text": "B"}],
    ]
    normalized = validate_studio_block(_table_block(rows=rows))
    assert normalized["rows"][0][0]["colspan"] == 2
    with pytest.raises(ValueError, match="covered by a span"):
        invalid = [
            [{"text": "Merged", "colspan": 2}, {"text": "must not be lost"}],
            [{"text": "A"}, {"text": "B"}],
        ]
        validate_studio_block(_table_block(rows=invalid))
    with pytest.raises(ValueError, match="beyond the table grid"):
        invalid = [[{"text": "A"}, {"text": "B"}], [{"text": "C", "rowspan": 2}, {"text": "D"}]]
        validate_studio_block(_table_block(rows=invalid))


def test_table_rendering_escapes_text_and_emits_native_attributes():
    draft = {
        "title": "Table preview",
        "language": "en",
        "blocks": [
            _table_block(
                rows=[
                    [
                        {"text": "<Name>", "is_header": True},
                        {"text": "Price & tax", "is_header": True},
                    ],
                    [{"text": "A & B", "align": "center", "valign": "bottom"}, {"text": "10"}],
                ],
                caption='Products "2026"',
                is_striped=True,
                is_compact=True,
            )
        ],
    }
    rendered = build_studio_message(draft).html
    expected_table_prefix = (
        '<table bordered striped compact><caption>Products &quot;2026&quot;</caption>'
    )
    assert expected_table_prefix in rendered
    assert '<th align="left" valign="middle">&lt;Name&gt;</th>' in rendered
    assert '<td align="center" valign="bottom">A &amp; B</td>' in rendered
    assert 'Price &amp; tax' in rendered


def test_table_rendering_respects_rowspan_and_colspan_placeholders():
    rows = [
        [{"text": "Merged", "colspan": 2}, {"text": ""}],
        [{"text": "A"}, {"text": "B"}],
    ]
    draft = {"title": "Spans", "language": "en", "blocks": [_table_block(rows=rows)]}
    rendered = build_studio_message(draft).html
    assert '<td align="left" valign="middle" colspan="2">Merged</td>' in rendered
    assert rendered.count("<td") == 3


def test_table_rendering_respects_rowspan_and_empty_placeholder():
    rows = [
        [{"text": "Tall cell", "rowspan": 2}, {"text": "Top"}],
        [{"text": ""}, {"text": "Bottom"}],
    ]
    draft = {"title": "Row span", "language": "en", "blocks": [_table_block(rows=rows)]}
    rendered = build_studio_message(draft).html
    assert 'rowspan="2"' in rendered
    assert "Tall cell" in rendered
    assert rendered.count("<td") == 3


def test_parse_studio_table_text_builds_header_and_plain_cells():
    block = parse_studio_table_text("Name | Price | State\nBasic | 9 | Active")
    assert block["type"] == "table"
    assert block["columns"] == 3
    assert [cell["text"] for cell in block["rows"][0]] == ["Name", "Price", "State"]
    assert all(cell["is_header"] for cell in block["rows"][0])
    assert not any(cell["is_header"] for cell in block["rows"][1])


def test_parse_studio_table_text_rejects_ragged_rows():
    with pytest.raises(ValueError, match="same number of cells"):
        parse_studio_table_text("A | B\nC")


def test_table_round_trips_through_store_and_template_export(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    block = parse_studio_table_text("Name | Price\nBasic | 9")
    draft = store.add_block(1001, draft["id"], block)
    saved = store.save_template(1001, draft["id"], "Pricing table", max_templates=5)
    exported = store.export_template(1001, saved["id"])
    imported = store.import_template(1001, exported, max_templates=5)
    imported_block = imported["blocks"][0]
    assert imported_block["type"] == "table"
    assert imported_block["rows"][0][0]["is_header"] is True
    assert imported_block["rows"][1][1]["text"] == "9"



def test_table_validation_rejects_non_empty_rowspan_placeholder():
    rows = [
        [{"text": "Merged", "rowspan": 2}, {"text": "Top"}],
        [{"text": "must stay empty"}, {"text": "Bottom"}],
    ]
    with pytest.raises(ValueError, match="covered by a span"):
        validate_studio_block(_table_block(rows=rows))


def test_table_rendering_preserves_table_in_template_import_export(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    store.add_block(1001, draft["id"], parse_studio_table_text("A | B\n1 | 2"))
    saved = store.save_template(1001, draft["id"], "Grid", max_templates=5)
    portable = store.export_template(1001, saved["id"])
    imported = store.import_template(1001, portable, max_templates=5)
    assert "<table" in build_studio_message(imported).html



def test_table_cell_coverage_detects_rowspan_and_colspan_placeholders():
    from bot.handlers import rich_message_studio as handler

    table = validate_studio_block(
        _table_block(
            rows=[
                [
                    {"text": "Merged", "colspan": 2},
                    {"text": ""},
                ],
                [
                    {"text": "A"},
                    {"text": "B"},
                ],
            ]
        )
    )
    assert handler._table_cell_is_covered(table, 0, 1)
    assert not handler._table_cell_is_covered(table, 0, 0)
    assert not handler._table_cell_is_covered(table, 1, 0)


def test_table_summary_uses_language_correct_border_labels():
    from bot.handlers import rich_message_studio as handler

    table = validate_studio_block(_table_block(is_bordered=True))
    assert "Border: on" in handler._table_summary_text(table, "en")
    assert "کادر: روشن" in handler._table_summary_text(table, "fa")



def test_table_manager_and_cell_keyboards_keep_callback_data_within_telegram_limit():
    from bot.handlers import rich_message_studio as handler

    draft_id = "d" * 32
    table = validate_studio_block(_table_block())
    keyboards = [
        handler._table_manager_keyboard(draft_id, 0, table, "en"),
        handler._table_rows_keyboard(draft_id, 0, table, "en"),
        handler._table_cells_keyboard(draft_id, 0, 0, table, "en"),
        handler._table_cell_keyboard(draft_id, 0, 0, 0, table["rows"][0][0], "en"),
    ]
    callbacks = [
        button.callback_data
        for keyboard in keyboards
        for row in keyboard.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert callbacks
    assert all(len(value.encode("utf-8")) <= 64 for value in callbacks)
    assert any("trowadd" in value for value in callbacks)
    assert any("tcoladd" in value for value in callbacks)
    assert any("tsp" in value for value in callbacks)


def test_table_manager_looks_up_the_callback_requesting_user(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    draft_id = "d" * 32
    table = validate_studio_block(_table_block())
    seen_users = []

    def owned_table(user_id, selected_draft_id, block_index):
        seen_users.append(user_id)
        assert selected_draft_id == draft_id
        assert block_index == 0
        return {"id": draft_id}, table

    class FakeMessage:
        from_user = SimpleNamespace(id=999999)

        async def edit_text(self, **_kwargs):
            return None

        async def answer_rich(self, **_kwargs):
            return None

    monkeypatch.setattr(handler, "_owned_table", owned_table)
    asyncio.run(
        handler._show_table_manager(
            FakeMessage(), 1001, draft_id, 0, "en", edit=True
        )
    )
    assert seen_users == [1001]


def test_table_limits_reject_too_many_rows_cells_and_oversized_caption():
    rows = [[{"text": f"{row}-{column}"} for column in range(10)] for row in range(31)]
    with pytest.raises(RichMessageStudioLimitError, match="300 cells"):
        validate_studio_block(_table_block(columns=10, rows=rows))
    too_many_rows = [[{"text": "x"}] for _ in range(51)]
    with pytest.raises(RichMessageStudioLimitError, match="1–50 rows"):
        validate_studio_block(_table_block(columns=1, rows=too_many_rows))
    with pytest.raises(ValueError, match="200 characters"):
        validate_studio_block(_table_block(caption="x" * 201))


# LaTeX mathematical-expression coverage.
def test_validate_inline_and_block_math_expressions():
    assert validate_studio_math_expression(r"x^2 + y^2", "inline") == "x^2 + y^2"
    assert validate_studio_math_expression(r"\frac{a}{b}", "block") == r"\frac{a}{b}"
    with pytest.raises(ValueError, match="single line"):
        validate_studio_math_expression("x +\ny", "inline")
    with pytest.raises(ValueError, match="unclosed brace"):
        validate_studio_math_expression(r"\frac{a}{b", "block")
    with pytest.raises(ValueError, match="unmatched closing"):
        validate_studio_math_expression("x} + y", "block")
    with pytest.raises(ValueError, match="mode"):
        validate_studio_math_expression("x", "display")


def test_math_block_normalization_and_rendering_support_inline_and_block():
    draft = {
        "title": "Math examples",
        "language": "en-US",
        "blocks": [
            {"type": "math", "math_mode": "inline", "expression": r"x^2 + y^2"},
            {"type": "math", "math_mode": "block", "expression": r"\frac{a}{b}"},
        ],
    }
    message = build_studio_message(draft)
    assert '<tg-math>x^2 + y^2</tg-math>' in message.html
    assert r'<tg-math-block>\frac{a}{b}</tg-math-block>' in message.html


def test_math_expression_is_html_escaped_before_rich_message_rendering():
    draft = {
        "title": "Math safety",
        "language": "en-US",
        "blocks": [{"type": "math", "math_mode": "block", "expression": r"x < y & y > 0"}],
    }
    message = build_studio_message(draft)
    assert "&lt;" in message.html
    assert "&amp;" in message.html
    assert "&gt;" in message.html
    assert "< y" not in message.html


def test_math_expression_length_and_control_characters_are_bounded():
    with pytest.raises(ValueError, match="2048"):
        validate_studio_math_expression("x" * 2049, "block")
    with pytest.raises(ValueError, match="control characters"):
        validate_studio_math_expression("x\x00y", "block")


def test_store_persists_math_block_and_preserves_mode_on_update(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_block(
        1001, draft["id"],
        {"type": "math", "math_mode": "inline", "expression": r"x_1 + x_2"},
    )
    updated = store.update_block(
        1001, draft["id"], 0,
        {"type": "math", "math_mode": "block", "expression": r"\sum_{i=1}^{n} i"},
    )
    assert updated["blocks"][0]["math_mode"] == "block"
    assert updated["blocks"][0]["expression"] == r"\sum_{i=1}^{n} i"


def test_math_blocks_survive_portable_template_export_and_import(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    store.add_block(
        1001,
        draft["id"],
        {"type": "math", "math_mode": "inline", "expression": r"x_1 + x_2"},
    )
    template = store.save_template(
        1001, draft["id"], "Portable math", max_templates=5
    )

    exported = store.export_template(1001, template["id"])
    imported = store.import_template(2002, exported, max_templates=5, max_buttons=5)

    assert imported["owner_id"] == 2002
    assert imported["blocks"] == template["blocks"]
    assert imported["blocks"][0]["type"] == "math"
    assert imported["blocks"][0]["math_mode"] == "inline"
    assert imported["blocks"][0]["expression"] == r"x_1 + x_2"



def test_math_mode_keyboard_exposes_inline_and_block_actions_with_valid_callback_sizes():
    from bot.handlers import rich_message_studio as handler

    draft_id = "m" * 40
    keyboard = handler._math_mode_keyboard(draft_id, "en-US")
    callbacks = [
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert callbacks[:2] == [
        f"studio:math-mode:{draft_id}:inline",
        f"studio:math-mode:{draft_id}:block",
    ]
    assert all(len(value.encode("utf-8")) <= 64 for value in callbacks)


def test_math_block_summary_shows_mode_and_expression():
    from bot.handlers import rich_message_studio as handler

    block = {
        "type": "math",
        "math_mode": "inline",
        "expression": r"x^2 + y^2 = z^2",
    }
    assert handler._block_summary(block, "en-US") == "Math formula · Inline · x^2 + y^2 = z^2"


def test_math_block_requires_advanced_block_entitlement(monkeypatch):
    from bot.handlers import rich_message_studio as handler

    enabled = {"rich_message_basic": True, "rich_message_advanced_blocks": False}
    monkeypatch.setattr(handler, "_feature", lambda _uid, name: enabled.get(name, False))
    draft = {
        "blocks": [
            {"type": "math", "math_mode": "block", "expression": r"\frac{a}{b}"}
        ],
        "buttons": [],
    }
    assert not handler._draft_entitlements_allow(1001, draft)
    enabled["rich_message_advanced_blocks"] = True
    assert handler._draft_entitlements_allow(1001, draft)


@pytest.mark.parametrize(
    "button, expected_type",
    [
        ({"text": "Open", "url": "https://example.com"}, "url"),
        ({"text": "Run", "type": "callback", "callback_data": "run:job"}, "callback"),
        (
            {"text": "Login", "type": "login_url", "url": "https://example.com/login"},
            "login_url",
        ),
        (
            {"text": "Search", "type": "inline_query", "switch_inline_query": "hello"},
            "inline_query",
        ),
        ({"text": "Copy", "type": "copy_text", "copy_text": "copied"}, "copy_text"),
    ],
)
def test_advanced_button_types_validate_and_legacy_urls_remain_supported(button, expected_type):
    normalized = validate_studio_button(button)
    assert normalized["type"] == expected_type
    assert normalized["disabled"] is False


def test_callback_data_is_limited_by_utf8_bytes_not_character_count():
    assert validate_studio_button({
        "text": "Callback",
        "type": "callback",
        "callback_data": "a" * 64,
    })["callback_data"] == "a" * 64
    with pytest.raises(ValueError, match="64 UTF-8 bytes"):
        validate_studio_button({
            "text": "Callback",
            "type": "callback",
            "callback_data": "é" * 33,
        })


def test_login_button_requires_https_and_copy_text_is_bounded():
    with pytest.raises(ValueError, match="HTTPS"):
        validate_studio_button({
            "text": "Login", "type": "login_url", "url": "http://example.com"
        })
    with pytest.raises(ValueError, match="256 characters"):
        validate_studio_button({
            "text": "Copy", "type": "copy_text", "copy_text": "x" * 257
        })


def test_advanced_button_creation_update_and_disable_preserve_payload(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_button(
        1001,
        draft["id"],
        "Run action",
        button_type="callback",
        payload="action:run",
        max_buttons=5,
    )
    assert draft["buttons"][0]["callback_data"] == "action:run"
    draft = store.update_button(
        1001, draft["id"], 0, disabled=True
    )
    assert draft["buttons"][0]["disabled"] is True
    assert draft["buttons"][0]["callback_data"] == "action:run"
    draft = store.update_button(
        1001,
        draft["id"],
        0,
        button_type="copy_text",
        payload="copy this",
    )
    assert draft["buttons"][0]["type"] == "copy_text"
    assert draft["buttons"][0]["copy_text"] == "copy this"
    assert draft["buttons"][0]["disabled"] is True


def test_advanced_buttons_survive_template_export_import(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    draft = store.add_button(
        1001,
        draft["id"],
        "Copy code",
        button_type="copy_text",
        payload="Q-MEMBER",
        max_buttons=5,
        style="success",
    )
    template = store.save_template(1001, draft["id"], "Advanced buttons", max_templates=5)
    exported = store.export_template(1001, template["id"])
    imported = store.import_template(2002, exported, max_templates=5, max_buttons=5)
    assert imported["buttons"] == template["buttons"]


def test_inline_keyboard_builder_emits_native_action_types_and_disabled_buttons(tmp_path):
    store = RichMessageStudioStore(tmp_path / "studio.json")
    draft = create_draft(store)
    for title, kind, value in (
        ("Open", "url", "https://example.com"),
        ("Run", "callback", "run:job"),
        ("Login", "login_url", "https://example.com/login"),
        ("Search", "inline_query", "hello"),
        ("Copy", "copy_text", "copied text"),
    ):
        draft = store.add_button(
            1001, draft["id"], title, button_type=kind, payload=value, max_buttons=10
        )
    draft = store.update_button(1001, draft["id"], 4, disabled=True)
    markup = build_studio_reply_markup(draft)
    buttons = [row[0] for row in markup.inline_keyboard]
    assert buttons[0].url == "https://example.com"
    assert buttons[1].callback_data == "run:job"
    assert buttons[2].login_url.url == "https://example.com/login"
    assert buttons[3].switch_inline_query == "hello"
    assert buttons[4].disabled is not None
    assert buttons[4].copy_text is None


def test_advanced_button_type_and_management_keyboards_use_valid_callback_sizes():
    from bot.handlers import rich_message_studio as handler

    draft_id = "d" * 32
    add_keyboard = handler._button_type_keyboard(draft_id, "en-US")
    edit_keyboard = handler._button_type_keyboard(draft_id, "en-US", button_index=49)
    styles = handler._button_style_keyboard(draft_id, "en-US", button_index=49)
    callbacks = [
        button.callback_data
        for keyboard in (add_keyboard, edit_keyboard, styles)
        for row in keyboard.inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert callbacks
    assert all(len(value.encode("utf-8")) <= 64 for value in callbacks)
    assert "studio:bta:" + draft_id + ":inline_query" in callbacks
    assert "studio:bts:" + draft_id + ":49:inline_query" in callbacks
    assert "studio:bs:" + draft_id + ":49:success" in callbacks


def test_button_management_keyboard_supports_advanced_button_actions(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from aiogram.types import CallbackQuery, Chat, Message, User

    from bot.handlers import rich_message_studio as handler

    async def run() -> None:
        store = RichMessageStudioStore(tmp_path / "studio.json")
        draft = create_draft(store)
        store.add_button(
            1001,
            draft["id"],
            "Copy code",
            button_type="copy_text",
            payload="Q-MEMBER",
            max_buttons=5,
        )
        monkeypatch.setattr(handler, "_store", lambda: store)
        monkeypatch.setattr(handler, "_feature", lambda _user_id, _feature_name: True)

        user = User(id=1001, is_bot=False, first_name="Test")
        message = Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=1001, type="private", first_name="Test"),
            from_user=user,
        )
        captured = {}

        async def answer_rich(_message, **kwargs):
            captured.update(kwargs)

        async def answer(_callback):
            return None

        monkeypatch.setattr(Message, "answer_rich", answer_rich, raising=False)
        monkeypatch.setattr(CallbackQuery, "answer", answer, raising=False)
        callback = CallbackQuery(
            id="callback-test",
            from_user=user,
            chat_instance="test-chat-instance",
            message=message,
            data=f"studio:button-manage:{draft['id']}:0",
        )

        class State:
            async def clear(self):
                return None

        await handler.studio_callback(callback, State())

        keyboard = captured["reply_markup"]
        labels = [button.text for row in keyboard.inline_keyboard for button in row]
        callbacks = [
            button.callback_data
            for row in keyboard.inline_keyboard
            for button in row
            if button.callback_data
        ]
        assert any(label in labels for label in ("Edit copied text", "ویرایش متن کپی"))
        assert f"studio:bte:{draft['id']}:0" in callbacks
        assert f"studio:btd:{draft['id']}:0" in callbacks

    asyncio.run(run())
