from aiogram.types import ReplyKeyboardMarkup

from bot.handlers.dashboard import (
    closed_keyboard,
    dashboard_action_for_text,
    dashboard_keyboard,
    language_reply_keyboard,
)
from bot.handlers.project_management import _project_detail_rich_html, _project_list_keyboard
from bot.services.force_join import force_join_keyboard
from bot.services.keyboard_service import build_language_keyboard
from bot.services.language_service import get_text


def test_both_language_menus_use_the_requested_persian_hearts():
    first_run = build_language_keyboard()
    settings = language_reply_keyboard("fa")

    assert first_run.inline_keyboard[1][0].text == "❤️🤍💚 فارسی"
    assert settings.inline_keyboard[1][0].text == "❤️🤍💚 فارسی"


def test_force_join_keyboard_is_localized():
    fa = force_join_keyboard("fa")
    en = force_join_keyboard("en-US")

    assert fa.inline_keyboard[0][0].text == get_text("fa", "force_join_subscribe")
    assert en.inline_keyboard[0][0].text == get_text("en-US", "force_join_subscribe")
    assert fa.inline_keyboard[1][0].text != en.inline_keyboard[1][0].text


def test_project_list_uses_compact_labels_instead_of_long_urls():
    project = {
        "id": "project-1",
        "post_url": "https://t.me/example_channel/123456",
        "buttons": [{"title": "Website", "url": "https://example.com"}] * 3,
    }
    keyboard = _project_list_keyboard([project], "fa")

    assert keyboard.inline_keyboard[0][0].text == "📌 پروژه 1 · 3 دکمه"
    assert "https://" not in keyboard.inline_keyboard[0][0].text


def test_project_detail_uses_short_clickable_link_labels():
    project = {
        "post_url": "https://t.me/example_channel/123456",
        "layout": "vertical",
        "buttons": [
            {"title": "My Website", "url": "https://example.com/a/long/path", "style": "success"}
        ],
    }
    html = _project_detail_rich_html(project, "fa")

    assert ">مشاهده پست</a>" in html
    assert ">مشاهده لینک</a>" in html
    assert "https://t.me/example_channel/123456</a>" not in html
    assert "https://example.com/a/long/path</a>" not in html
    assert "──────────────" in html
    assert "<hr" not in html


def test_dashboard_uses_the_requested_reply_keyboard_colors_and_blue_reopen_button():
    full_menu = dashboard_keyboard("fa")
    compact_menu = closed_keyboard("fa")

    assert isinstance(full_menu, ReplyKeyboardMarkup)
    assert isinstance(compact_menu, ReplyKeyboardMarkup)
    assert [len(row) for row in full_menu.keyboard] == [2, 2, 1, 1, 1]
    full_buttons = [button for row in full_menu.keyboard for button in row]
    assert dashboard_action_for_text(full_menu.keyboard[3][0].text, "fa") == "studio"
    assert [button.style for button in full_buttons] == [
        "success",
        "success",
        "primary",
        "primary",
        "primary",
        "primary",
        "danger",
    ]
    assert full_menu.is_persistent is True
    assert dashboard_action_for_text(compact_menu.keyboard[0][0].text, "fa") == "open"
    assert compact_menu.keyboard[0][0].style == "primary"
