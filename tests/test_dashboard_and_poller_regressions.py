import pytest
from aiogram.types import (
    InlineKeyboardMarkup,
    InputRichBlockButtons,
    InputRichMessage,
)

from bot.handlers.dashboard import (
    DASHBOARD_RETURN_LABEL,
    closed_keyboard,
    dashboard_action_for_text,
    dashboard_keyboard,
    language_reply_keyboard,
    page_keyboard,
    settings_keyboard,
    stats_keyboard,
)
from bot.services.worker_poller import ALLOWED_UPDATES


def test_persian_dashboard_title_is_localized():
    from bot.handlers.dashboard import page_text

    title = page_text("fa", "title")
    assert "سازنده دکمه‌های اختصاصی تلگرام" in title
    assert "Custom Telegram Button Builder" not in title


def test_dashboard_uses_inline_callbacks_and_preserves_button_styles():
    keyboard = dashboard_keyboard("fa")
    assert isinstance(keyboard, InlineKeyboardMarkup)
    rows = keyboard.inline_keyboard
    assert [len(row) for row in rows] == [2, 2, 1, 1, 1]
    buttons = [button for row in rows for button in row]
    assert [button.text for button in buttons] == [
        "❓ راهنما", "🛠️ ساخت دکمه جدید", "💎 اشتراک Q Diamond", "⚙️ تنظیمات",
        "📊 آمار و گزارش", "✍️ استودیوی پیام پیشرفته", "⬇️ بستن منو",
    ]
    assert [button.callback_data for button in buttons] == [
        "dashboard:help", "dashboard:new", "dashboard:coin", "dashboard:settings",
        "dashboard:stats", "dashboard:studio", "dashboard:close",
    ]
    assert [button.style for button in buttons] == [
        "success", "success", "primary", "primary", "primary", "primary", "danger"
    ]


def test_english_dashboard_preserves_order_and_button_styles():
    keyboard = dashboard_keyboard("en-US")
    rows = keyboard.inline_keyboard
    assert isinstance(keyboard, InlineKeyboardMarkup)
    assert [len(row) for row in rows] == [2, 2, 1, 1, 1]
    assert rows[0][0].text == "❓ Help"
    assert rows[0][1].text == "🛠️ Create New Buttons"
    assert rows[1][0].text == "💎 Q Diamond Subscription"
    assert rows[1][1].text == "⚙️ Settings"
    assert rows[2][0].text == "📊 Analytics & Reports"
    assert rows[3][0].text == "✍️ Advanced Message Studio"
    assert rows[4][0].text == "⬇️ Hide Menu"
    assert [button.style for row in rows for button in row] == [
        "success", "success", "primary", "primary", "primary", "primary", "danger"
    ]


def test_creator_channel_is_a_direct_url_button_in_dashboard_rich_content():
    from aiogram.types import InputRichBlockButtons

    from bot.handlers.dashboard import (
        CREATOR_CHANNEL_URL,
        DASHBOARD_BUTTON_LABELS,
        dashboard_home_rich_message,
    )

    rich_message = dashboard_home_rich_message("fa")
    button_block = next(
        block for block in rich_message.blocks if isinstance(block, InputRichBlockButtons)
    )
    creator_button = button_block.buttons[0]

    assert creator_button.text == "📢 کانال سازنده"
    assert creator_button.url == CREATOR_CHANNEL_URL
    assert creator_button.style == "success"
    assert "📢 کانال سازنده" not in DASHBOARD_BUTTON_LABELS
    assert dashboard_action_for_text("📢 کانال سازنده", "fa") is None


@pytest.mark.asyncio
async def test_show_dashboard_sends_rich_creator_url_and_inline_keyboard():
    from unittest.mock import AsyncMock

    from bot.handlers.dashboard import CREATOR_CHANNEL_URL, show_dashboard

    message = AsyncMock()
    await show_dashboard(message, "fa")

    message.answer_rich.assert_awaited_once()
    kwargs = message.answer_rich.await_args.kwargs
    rich_message = kwargs["rich_message"]
    reply_markup = kwargs["reply_markup"]

    assert isinstance(rich_message, InputRichMessage)
    assert isinstance(reply_markup, InlineKeyboardMarkup)
    keyboard_buttons = [button for row in reply_markup.inline_keyboard for button in row]
    assert [button.style for button in keyboard_buttons] == [
        "success",
        "success",
        "primary",
        "primary",
        "primary",
        "primary",
        "danger",
    ]

    creator_block = next(
        block for block in rich_message.blocks if isinstance(block, InputRichBlockButtons)
    )
    creator_button = creator_block.buttons[0]
    assert creator_button.url == CREATOR_CHANNEL_URL
    assert creator_button.style == "success"


@pytest.mark.asyncio
async def test_edit_dashboard_updates_the_current_message_without_sending_another():
    from unittest.mock import AsyncMock

    from bot.handlers.dashboard import edit_dashboard

    message = AsyncMock()
    await edit_dashboard(message, "fa")

    message.edit_text.assert_awaited_once()
    message.answer_rich.assert_not_awaited()
    markup = message.edit_text.await_args.kwargs["reply_markup"]
    assert isinstance(markup, InlineKeyboardMarkup)


def test_stats_submenu_contains_projects_and_history_as_separate_blue_actions():
    keyboard = stats_keyboard("fa")
    projects = keyboard.inline_keyboard[0][0]
    history = keyboard.inline_keyboard[1][0]
    back = keyboard.inline_keyboard[2][0]

    assert projects.callback_data == "dashboard:projects"
    assert history.callback_data == "dashboard:history"
    assert projects.style == history.style == back.style == "primary"
    assert back.callback_data == "dashboard:home"


def test_dashboard_reply_labels_resolve_current_and_legacy_actions():
    assert dashboard_action_for_text("🛠️ ساخت دکمه جدید", "fa") == "new"
    assert dashboard_action_for_text("✍️ استودیوی پیام پیشرفته", "fa") == "studio"
    assert dashboard_action_for_text("📂 My Projects", "fa") == "projects"
    assert dashboard_action_for_text("⬇️ بستن منو", "fa") == "close"
    assert dashboard_action_for_text("⬆️ نمایش منو", "fa") == "open"
    assert dashboard_action_for_text("❤️🤍💚 فارسی", "fa") == "set-language:fa"
    assert dashboard_action_for_text("🇮🇷 فارسی", "fa") == "set-language:fa"
    assert dashboard_action_for_text("🌐 تغییر زبان", "fa") == "language"
    assert dashboard_action_for_text("🌐 Change Language", "en-US") == "language"
    assert dashboard_action_for_text(DASHBOARD_RETURN_LABEL, "fa") == "home"
    assert dashboard_action_for_text("not a dashboard button", "fa") is None


@pytest.mark.asyncio
async def test_legacy_reply_keyboard_is_removed_and_upgraded_to_inline_dashboard(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import ReplyKeyboardRemove

    from bot.handlers import dashboard

    message = AsyncMock()
    message.from_user = SimpleNamespace(id=8801)
    message.text = "🛠️ ساخت دکمه جدید"
    state = SimpleNamespace(clear=AsyncMock())
    show_dashboard = AsyncMock()
    monkeypatch.setattr(
        dashboard, "LanguageService",
        lambda: SimpleNamespace(get_language=lambda _user_id: "fa"),
    )
    monkeypatch.setattr(dashboard, "show_dashboard", show_dashboard)

    await dashboard.dashboard_message(message, state)

    message.answer.assert_awaited_once()
    assert isinstance(message.answer.await_args.kwargs["reply_markup"], ReplyKeyboardRemove)
    state.clear.assert_awaited_once()
    show_dashboard.assert_awaited_once_with(message, "fa")


def test_poller_explicitly_requests_callback_updates():
    assert "callback_query" in ALLOWED_UPDATES
    assert "message" in ALLOWED_UPDATES
    assert "channel_post" in ALLOWED_UPDATES


def test_closed_dashboard_exposes_inline_button_to_reopen_same_message():
    keyboard = closed_keyboard("fa")

    assert isinstance(keyboard, InlineKeyboardMarkup)
    assert [len(row) for row in keyboard.inline_keyboard] == [1]
    button = keyboard.inline_keyboard[0][0]
    assert button.callback_data == "dashboard:open"
    assert button.style == "primary"


def test_page_keyboard_uses_blue_dashboard_return_button():
    keyboard = page_keyboard("fa")
    assert isinstance(keyboard, InlineKeyboardMarkup)
    button = keyboard.inline_keyboard[0][0]
    assert button.text == DASHBOARD_RETURN_LABEL
    assert button.callback_data == "dashboard:home"
    assert button.style == "primary"


def test_project_history_uses_only_saved_creation_and_update_timestamps():
    from bot.handlers import dashboard

    projects = [
        {
            "id": "p1",
            "buttons": [{"title": "A"}, {"title": "B"}],
            "created_at": "2026-12-01T10:00:00+00:00",
            "updated_at": "2026-12-02T11:00:00+00:00",
        }
    ]
    rendered = dashboard._project_history_text(projects, "fa")

    assert "پروژه ۱ · ۲ دکمه" in rendered
    assert "2026-12-01T10:00:00+00:00" in rendered
    assert "2026-12-02T11:00:00+00:00" in rendered


def test_settings_and_language_pages_use_blue_actions_including_dashboard_return():
    for keyboard in (settings_keyboard("fa"), language_reply_keyboard("fa")):
        buttons = [button for row in keyboard.inline_keyboard for button in row]
        back = buttons[-1]
        assert back.callback_data == "dashboard:home"
        assert all(button.style == "primary" for button in buttons)


@pytest.mark.asyncio
async def test_stats_projects_callback_replaces_stats_page_with_projects(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import CallbackQuery, Chat, Message, User

    from bot.handlers import dashboard, project_management

    user = User(id=7701, is_bot=False, first_name="Tester")
    message = Message(
        message_id=301,
        date=datetime.now(UTC),
        chat=Chat(id=7701, type="private"),
        text="Analytics",
    )
    callback = CallbackQuery(
        id="stats-projects",
        from_user=user,
        chat_instance="stats-test",
        message=message,
        data="dashboard:projects",
    )
    callback_answer = AsyncMock()
    show_projects = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", callback_answer)
    monkeypatch.setattr(
        dashboard,
        "LanguageService",
        lambda: SimpleNamespace(get_language=lambda _user_id: "fa"),
    )
    monkeypatch.setattr(project_management, "show_projects", show_projects)
    state = SimpleNamespace(clear=AsyncMock())

    await dashboard.dashboard_callback(callback, state)

    callback_answer.assert_awaited_once_with()
    state.clear.assert_awaited_once_with()
    show_projects.assert_awaited_once_with(message, user.id, "fa", edit=True)


@pytest.mark.asyncio
async def test_stats_history_callback_replaces_stats_page_with_history(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import CallbackQuery, Chat, Message, User

    from bot.handlers import dashboard

    user = User(id=7702, is_bot=False, first_name="Tester")
    message = Message(
        message_id=302,
        date=datetime.now(UTC),
        chat=Chat(id=7702, type="private"),
        text="Analytics",
    )
    callback = CallbackQuery(
        id="stats-history",
        from_user=user,
        chat_instance="stats-test",
        message=message,
        data="dashboard:history",
    )
    callback_answer = AsyncMock()
    edit_text = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", callback_answer)
    monkeypatch.setattr(Message, "edit_text", edit_text)
    monkeypatch.setattr(
        dashboard,
        "LanguageService",
        lambda: SimpleNamespace(get_language=lambda _user_id: "fa"),
    )
    monkeypatch.setattr(
        dashboard,
        "_live_dashboard_projects",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        dashboard,
        "_project_history_text",
        lambda _projects, _language: "<h2>تاریخچه پروژه‌ها</h2>",
    )
    state = SimpleNamespace(clear=AsyncMock())

    await dashboard.dashboard_callback(callback, state)

    callback_answer.assert_awaited_once_with()
    state.clear.assert_awaited_once_with()
    edit_text.assert_awaited_once()
    edited_markup = edit_text.await_args.kwargs["reply_markup"]
    assert edited_markup.inline_keyboard[0][0].callback_data == "dashboard:home"
    assert "تاریخچه پروژه‌ها" in edit_text.await_args.kwargs["rich_message"].html
