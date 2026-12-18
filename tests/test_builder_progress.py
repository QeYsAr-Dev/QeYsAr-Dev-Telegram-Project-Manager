import pytest
from aiogram.types import InlineKeyboardMarkup

from bot.handlers.button_builder import (
    button_progress,
    dashboard_reply_markup,
    format_builder_completion,
    format_builder_prompt,
    format_layout_prompt,
    format_preview_message,
    with_builder_navigation,
)
from bot.services.language_service import get_text


def test_builder_stage_labels_are_available_in_both_languages():
    keys = (
        "builder_progress_post",
        "builder_progress_count",
        "builder_progress_layout",
        "builder_progress_preview",
    )

    for key in keys:
        assert get_text("fa", key)
        assert get_text("en-US", key)

    for key in ("builder_progress_post", "builder_progress_count", "builder_progress_layout"):
        assert "مرحله" not in get_text("fa", key)
        assert "Step " not in get_text("en-US", key)


def test_button_progress_is_clean_and_uses_localized_count_for_multiple_buttons():
    assert button_progress("fa", "url", number=2, count=5) == "لینک مقصد\nدکمه ۲ از ۵"
    assert button_progress("en-US", "style", number=3, count=10) == ("Button color\nButton 3 of 10")


def test_button_progress_hides_redundant_one_of_one_counter():
    assert button_progress("fa", "title", number=1, count=1) == "عنوان دکمه"
    assert button_progress("en-US", "url", number=1, count=1) == "Destination link"


def test_button_progress_rejects_unknown_phase():
    with pytest.raises(ValueError, match="Unsupported button-builder progress phase"):
        button_progress("fa", "unknown", number=1, count=1)


def test_button_progress_rejects_invalid_position():
    with pytest.raises(ValueError, match="Invalid button-builder progress position"):
        button_progress("fa", "title", number=2, count=1)


def test_builder_completion_returns_the_inline_dashboard_keyboard():
    keyboard = dashboard_reply_markup("fa")

    assert isinstance(keyboard, InlineKeyboardMarkup)

    flattened = [button for row in keyboard.inline_keyboard for button in row]

    assert [button.style for button in flattened] == [
        "success",
        "success",
        "primary",
        "primary",
        "primary",
        "primary",
        "danger",
    ]

    assert [button.callback_data for button in flattened] == [
        "dashboard:help",
        "dashboard:new",
        "dashboard:coin",
        "dashboard:settings",
        "dashboard:stats",
        "dashboard:studio",
        "dashboard:close",
    ]

def test_prompt_displays_heading_and_instruction_with_escaped_html():
    rendered = format_builder_prompt("Enter <title>", "Step 2")

    assert rendered == "<h2>Step 2</h2>\n\n<p>Enter &lt;title&gt;</p>"


def test_prompt_without_progress_keeps_a_clean_heading():
    assert format_builder_prompt("Enter a title") == "<h2>Enter a title</h2>"


def test_prompt_separates_instruction_from_labeled_examples_without_decorative_lines():
    rendered = format_builder_prompt(
        "Choose a title.\n\nButton label\nDescribe the action clearly.\n\n"
        "Suggested examples\n• <Support>\n• Website",
        "Button title",
    )

    assert rendered.startswith("<h2>Button title</h2>")
    assert "<p>Choose a title.</p>" in rendered
    assert "<mark><b>Button label</b></mark>" in rendered
    assert "<mark><b>Suggested examples</b></mark>" in rendered
    assert "<ul><li>&lt;Support&gt;</li><li>Website</li></ul>" in rendered
    assert "<hr/>" not in rendered


def test_builder_copy_is_detailed_and_localized_for_both_languages():
    keys = (
        "send_post",
        "button_title",
        "button_url",
        "choose_style",
        "layout_selection_intro",
        "layout_horizontal_description",
        "layout_vertical_description",
        "layout_mixed_description",
        "layout_selection_hint",
        "edit_title_prompt",
        "edit_url_prompt",
        "completed",
    )
    for key in keys:
        arguments = {"number": 1} if key in {"button_url", "choose_style"} else {}
        assert len(get_text("fa", key, **arguments)) > 40
        assert len(get_text("en-US", key, **arguments)) > 40


def test_post_title_and_destination_prompts_use_clean_rich_html_in_both_languages():
    for language in ("fa", "en-US"):
        prompts = (
            format_builder_prompt(
                get_text(language, "send_post"),
                get_text(language, "builder_progress_post"),
            ),
            format_builder_prompt(
                get_text(language, "button_title"),
                button_progress(language, "title", number=1, count=1),
            ),
            format_builder_prompt(
                get_text(language, "button_url"),
                button_progress(language, "url", number=1, count=1),
            ),
        )

        for rendered in prompts:
            assert rendered.startswith("<h2>")
            assert "<blockquote>" in rendered
            assert "──────────────" not in rendered
            assert "✍️" not in rendered
            assert "🔗" not in rendered
            assert "1 of 1" not in rendered

        assert "<code>https://t.me/channel/123</code>" in prompts[0]
        assert "<mark><b>Button label</b></mark>" in prompts[1] or language == "fa"
        assert "<mark><b>Suggested examples</b></mark>" in prompts[1] or language == "fa"
        assert "<mark><b>Supported formats</b></mark>" in prompts[2] or language == "fa"


def test_layout_button_label_stays_compact_in_both_languages():
    assert len(get_text("fa", "choose_layout")) <= 64
    assert len(get_text("en-US", "choose_layout")) <= 64


def test_layout_prompt_has_separate_bold_sections_in_persian_and_english():
    for language, expected_labels in (
        ("fa", ("↔️ افقی", "↕️ عمودی", "▦ ترکیبی")),
        ("en-US", ("↔️ Horizontal", "↕️ Vertical", "▦ Mixed")),
    ):
        rendered = format_layout_prompt(language)

        assert rendered.startswith("<h2>")
        assert rendered.count("<blockquote>") == 3
        assert rendered.count("<hr/>") == 3
        assert rendered.count("<mark><b>") == 3
        assert "──────────────" not in rendered

        for label in expected_labels:
            assert f"<mark><b>{label}" in rendered

        assert "<i>" in rendered


@pytest.mark.parametrize("layout", ("horizontal", "vertical", "mixed"))
@pytest.mark.asyncio
async def test_layout_callback_acknowledges_and_advances_to_title(monkeypatch, layout):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import CallbackQuery, Chat, Message, User

    from bot.handlers import button_builder
    from bot.states import ButtonBuilderStates

    user = User(id=7001, is_bot=False, first_name="Tester")
    message = Message(
        message_id=10,
        date=datetime.now(UTC),
        chat=Chat(id=7001, type="private"),
        text="Choose layout",
    )
    callback = CallbackQuery(
        id="layout-callback",
        from_user=user,
        chat_instance="test-chat-instance",
        message=message,
        data=f"builder:layout:{layout}",
    )

    answer = AsyncMock()
    remove_keyboard = AsyncMock()
    ask_title = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(Message, "edit_reply_markup", remove_keyboard)
    monkeypatch.setattr(button_builder, "user_language", lambda _user_id: "fa")
    monkeypatch.setattr(button_builder, "ask_button_title", ask_title)

    state = SimpleNamespace(
        get_state=AsyncMock(return_value=ButtonBuilderStates.choosing_layout.state),
        update_data=AsyncMock(),
    )

    await button_builder.choose_layout(callback, state)

    answer.assert_awaited_once_with()
    state.update_data.assert_awaited_once_with(layout=layout)
    remove_keyboard.assert_awaited_once_with(reply_markup=None)
    ask_title.assert_awaited_once_with(message, state, "fa")


@pytest.mark.asyncio
async def test_layout_callback_answers_stale_state_instead_of_spinning(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import CallbackQuery, Chat, Message, User

    from bot.handlers import button_builder

    callback = CallbackQuery(
        id="stale-layout-callback",
        from_user=User(id=7002, is_bot=False, first_name="Tester"),
        chat_instance="test-chat-instance",
        message=Message(
            message_id=11,
            date=datetime.now(UTC),
            chat=Chat(id=7002, type="private"),
            text="Old layout prompt",
        ),
        data="builder:layout:horizontal",
    )
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(button_builder, "user_language", lambda _user_id: "fa")
    state = SimpleNamespace(get_state=AsyncMock(return_value=None), update_data=AsyncMock())

    await button_builder.choose_layout(callback, state)

    answer.assert_awaited_once()
    assert answer.await_args.kwargs["show_alert"] is True
    state.update_data.assert_not_awaited()


def test_builder_navigation_uses_danger_for_both_back_actions():
    keyboard = with_builder_navigation(None, "en-US")
    back, home = keyboard.inline_keyboard[0]

    assert back.callback_data == "builder:back"
    assert back.style == "danger"
    assert home.callback_data == "builder:home"
    assert home.style == "danger"


def test_completion_separates_success_heading_from_next_step():
    rendered = format_builder_completion(
        "Success\n\nThe post is ready.\n\nOpen My Projects to manage it."
    )
    assert rendered == (
        "<h2>Success</h2>\n\n"
        "<p>The post is ready.</p>\n\n"
        "<blockquote><p>Open My Projects to manage it.</p></blockquote>"
    )


def test_final_preview_is_structured_and_escapes_user_content():
    rendered = format_preview_message(
        [
            {
                "title": "Support <now>",
                "url": "https://example.com?a=1&b=2",
                "style": "primary",
            }
        ],
        "horizontal",
        "fa",
    )

    assert rendered.startswith("<h2>بازبینی نهایی</h2>")
    assert "<h3>۱. دکمه</h3>" in rendered
    assert "Support &lt;now&gt;" in rendered
    assert "https://example.com?a=1&amp;b=2" in rendered
    assert "<mark>" in rendered
    assert "<blockquote expandable>" in rendered
    assert "🎉" not in rendered


def test_final_preview_is_available_in_english():
    rendered = format_preview_message(
        [{"title": "Website", "url": "https://example.com", "style": None}],
        "vertical",
        "en-US",
    )
    assert "<h2>Final review</h2>" in rendered
    assert "<h3>1. Button</h3>" in rendered
    assert "Website" in rendered
    assert "Destination link" in rendered


@pytest.mark.asyncio
async def test_invalid_preview_fallback_shows_dashboard_without_builder_navigation():
    from unittest.mock import AsyncMock

    from bot.handlers.button_builder import send_preview

    state = AsyncMock()
    state.get_data.return_value = {
        "buttons": [],
        "layout": "horizontal",
        "max_buttons": 5,
    }
    message = AsyncMock()

    await send_preview(message, state, "fa")

    state.clear.assert_awaited_once()
    message.answer_rich.assert_awaited_once()
    assert message.answer_rich.await_args.kwargs["reply_markup"] == dashboard_reply_markup("fa")
