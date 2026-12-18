import pytest
from aiogram.types import Chat, InputRichMessage

from bot.handlers.project_management import (
    _add_style_keyboard,
    _builder_completion_html,
    _builder_prompt_html,
    _delete_confirmation_keyboard,
    _edit_field_keyboard,
    _project_add_input_keyboard,
    _project_detail_keyboard,
    _project_layout_keyboard,
    _project_list_keyboard,
    _style_keyboard,
)
from bot.services.language_service import get_text


def _buttons(rows):
    return [button for row in rows for button in row]


def test_saved_project_list_uses_compact_labels_in_both_languages():
    project = {
        "id": "project-1",
        "post_url": "https://t.me/example_channel/123456",
        "buttons": [{"title": "A", "url": "https://a.example", "style": None}],
        "layout": "horizontal",
    }
    expected_labels = {
        "fa": "📌 پروژه 1 · 1 دکمه",
        "en-US": "📌 Project 1 · 1 buttons",
    }
    for language, expected_label in expected_labels.items():
        keyboard = _project_list_keyboard([project], language)
        item = keyboard.inline_keyboard[0][0]
        assert item.text == expected_label
        assert "https://" not in item.text
        assert item.callback_data == "projects:open:project-1"
        assert item.style == "primary"
        back = keyboard.inline_keyboard[-2][0]
        home = keyboard.inline_keyboard[-1][0]
        assert back.style == "danger"
        assert home.style == "danger"


def test_project_list_intro_count_is_localized():
    assert "2" in get_text("fa", "projects_intro_count", count=2)
    assert "2" in get_text("en-US", "projects_intro_count", count=2)


def test_edit_fields_are_grouped_without_losing_callbacks():
    keyboard = _edit_field_keyboard("project-1", 2, "fa")
    assert [len(row) for row in keyboard.inline_keyboard[:3]] == [2, 1, 1]
    callbacks = [button.callback_data for button in _buttons(keyboard.inline_keyboard)]
    assert "projects:field:title:project-1:2" in callbacks
    assert "projects:field:url:project-1:2" in callbacks
    assert "projects:field:style:project-1:2" in callbacks
    assert "projects:open:project-1" in callbacks
    fields = _buttons(keyboard.inline_keyboard[:2])
    assert all(button.style == "primary" for button in fields)
    back = next(
        button
        for button in _buttons(keyboard.inline_keyboard)
        if button.callback_data == "projects:open:project-1"
    )
    home = next(
        button
        for button in _buttons(keyboard.inline_keyboard)
        if button.callback_data == "projects:home"
    )
    assert back.style == "danger"
    assert home.style == "danger"


def test_delete_confirmation_groups_confirm_and_cancel_and_keeps_back():
    for language in ("fa", "en-US"):
        keyboard = _delete_confirmation_keyboard(language, "project-1")
        assert len(keyboard.inline_keyboard[0]) == 2
        confirm, cancel = keyboard.inline_keyboard[0]
        assert confirm.callback_data == "projects:delete-confirm"
        assert confirm.style == "danger"
        assert cancel.callback_data == "projects:delete-cancel"
        callbacks = [button.callback_data for button in _buttons(keyboard.inline_keyboard)]
        assert "projects:open:project-1" in callbacks
        back = next(
            button
            for button in _buttons(keyboard.inline_keyboard)
            if button.callback_data == "projects:open:project-1"
        )
        home = next(
            button
            for button in _buttons(keyboard.inline_keyboard)
            if button.callback_data == "projects:home"
        )
        assert back.style == "danger"
        assert home.style == "danger"


def test_add_button_color_selector_is_two_by_two_and_localized():
    expected = {
        "fa": ["⚪️ شفاف", "🔵 آبی", "🟢 سبز", "🔴 قرمز"],
        "en-US": ["⚪️ Transparent", "🔵 Blue", "🟢 Green", "🔴 Red"],
    }
    for language, labels in expected.items():
        keyboard = _add_style_keyboard("project-1", language)
        assert [len(row) for row in keyboard.inline_keyboard[:2]] == [2, 2]
        colors = _buttons(keyboard.inline_keyboard[:2])
        assert [button.text for button in colors] == labels
        assert [button.callback_data for button in colors] == [
            f"projects:add-style:project-1:{key}"
            for key in ("default", "primary", "success", "danger")
        ]


def test_delete_confirmation_mentions_selected_button_in_both_languages():
    assert "عنوان «پشتیبانی»" in get_text(
        "fa", "delete_prompt_selected", number=2, title="پشتیبانی"
    )
    assert "Support" in get_text("en-US", "delete_prompt_selected", number=2, title="Support")


def test_project_detail_uses_blue_for_edit_and_open_post_and_red_for_back():
    project = {
        "id": "project-1",
        "post_url": "https://t.me/example_channel/123456",
        "buttons": [{"title": "Website", "url": "https://example.com", "style": None}],
        "layout": "horizontal",
    }
    keyboard = _project_detail_keyboard(project, "fa")
    buttons = _buttons(keyboard.inline_keyboard)

    edit = next(button for button in buttons if button.callback_data == "projects:edit:project-1:0")
    open_post = next(button for button in buttons if button.url == project["post_url"])
    back = next(button for button in buttons if button.callback_data == "projects:list")
    home = next(button for button in buttons if button.callback_data == "projects:home")

    assert edit.style == "primary"
    assert open_post.style == "primary"
    assert back.style == "danger"
    assert home.style == "danger"


def test_add_and_edit_prompts_use_the_same_rich_hierarchy_as_the_builder():
    for language in ("fa", "en-US"):
        for key, arguments in (
            ("button_title", {}),
            ("button_url", {"number": 2}),
            ("choose_style", {"number": 2}),
            ("edit_title_prompt", {}),
            ("edit_url_prompt", {}),
        ):
            rendered = _builder_prompt_html(get_text(language, key, **arguments))
            assert "<h2>" in rendered
            assert "<blockquote>" in rendered
            assert "</blockquote>" in rendered

        completion = _builder_completion_html(get_text(language, "completed"))
        assert "<h2>" in completion
        assert "<blockquote>" in completion
        assert "──────────────" not in completion


def test_remaining_project_management_back_actions_are_red():
    keyboards = (
        _project_add_input_keyboard("fa"),
        _add_style_keyboard("project-1", "fa"),
        _project_layout_keyboard("project-1", "fa"),
        _style_keyboard("project-1", 0, "fa"),
    )
    for keyboard in keyboards:
        back_buttons = [
            button
            for button in _buttons(keyboard.inline_keyboard)
            if button.callback_data
            and (
                button.callback_data.endswith("add-cancel")
                or button.callback_data.startswith("projects:open:")
                or button.callback_data.startswith("projects:edit:")
            )
        ]
        assert back_buttons
        assert all(button.style == "danger" for button in back_buttons)


def test_project_list_rich_message_uses_distinct_project_sections():
    from bot.handlers.project_management import _project_list_rich_html

    project = {
        "id": "project-1",
        "post_url": "https://t.me/example_channel/123",
        "buttons": [{"title": "Support", "url": "https://example.com", "style": "primary"}],
        "layout": "horizontal",
    }
    rendered = _project_list_rich_html([project], "fa")

    assert rendered.startswith("<h2>پروژه‌های من</h2>")
    assert "<h3>پروژه ۱</h3>" in rendered
    assert "<blockquote>" in rendered
    assert "<mark>۱</mark>" in rendered
    assert '<a href="https://t.me/example_channel/123">باز کردن پست</a>' in rendered


@pytest.mark.asyncio
async def test_show_projects_sends_a_structured_page_for_saved_projects(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    from aiogram.types import Message

    from bot.handlers import project_management

    project = {
        "id": "project-1",
        "owner_id": 8801,
        "post_url": "https://t.me/example_channel/456",
        "buttons": [{"title": "Support", "url": "https://example.com", "style": "primary"}],
        "layout": "horizontal",
    }

    class FakeStore:
        def list_for_user(self, owner_id):
            assert owner_id == 8801
            return [project]

    send_rich = AsyncMock()
    monkeypatch.setattr(project_management, "ButtonProjectStore", FakeStore)
    monkeypatch.setattr(
        project_management,
        "_filter_live_authorized_projects",
        AsyncMock(return_value=[project]),
    )
    monkeypatch.setattr(Message, "answer_rich", send_rich)
    message = Message(
        message_id=401,
        date=datetime.now(UTC),
        chat=Chat(id=8801, type="private"),
        text="My Projects",
    )

    await project_management.show_projects(message, 8801, "fa", edit=False)

    send_rich.assert_awaited_once()
    rich_message = send_rich.await_args.kwargs["rich_message"]
    assert isinstance(rich_message, InputRichMessage)
    markup = send_rich.await_args.kwargs["reply_markup"]
    callbacks = [button.callback_data for row in markup.inline_keyboard for button in row]
    assert "projects:open:project-1" in callbacks


@pytest.mark.asyncio
async def test_show_projects_sends_a_clear_empty_state(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    from aiogram.types import Message

    from bot.handlers import project_management

    class EmptyStore:
        def list_for_user(self, owner_id):
            assert owner_id == 8802
            return []

    send_rich = AsyncMock()
    monkeypatch.setattr(project_management, "ButtonProjectStore", EmptyStore)
    monkeypatch.setattr(
        project_management,
        "_filter_live_authorized_projects",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(Message, "answer_rich", send_rich)
    message = Message(
        message_id=402,
        date=datetime.now(UTC),
        chat=Chat(id=8802, type="private"),
        text="My Projects",
    )

    await project_management.show_projects(message, 8802, "fa", edit=False)

    send_rich.assert_awaited_once()
    markup = send_rich.await_args.kwargs["reply_markup"]
    buttons = [button for row in markup.inline_keyboard for button in row]
    assert any(button.callback_data == "dashboard:home" for button in buttons)
