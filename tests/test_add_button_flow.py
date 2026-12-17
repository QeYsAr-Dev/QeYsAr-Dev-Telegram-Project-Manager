import asyncio

import pytest

from bot.handlers import project_management
from bot.handlers.project_management import _project_detail_keyboard
from bot.services.button_project_service import (
    ButtonProjectStore,
)


def sample_buttons():
    return [
        {"title": "Portfolio", "url": "https://example.com/portfolio", "style": None},
        {"title": "Contact", "url": "https://example.com/contact", "style": "primary"},
    ]


def save_project(store, buttons=None):
    return store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/100",
        chat_id=-1001234567890,
        message_id=100,
        buttons=buttons if buttons is not None else sample_buttons(),
        layout="vertical",
        max_buttons=5,
    )


def test_add_button_preserves_existing_custom_buttons(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)
    original = saved["buttons"]

    updated = store.add_button(
        project_id=saved["id"],
        owner_id=1001,
        button={
            "title": "My New Link",
            "url": "https://example.org/new",
            "style": "success",
        },
        max_buttons=5,
    )

    assert updated["buttons"] == original + [
        {
            "title": "My New Link",
            "url": "https://example.org/new",
            "style": "success",
        }
    ]

    assert store.get_for_user(saved["id"], 1001) == updated


def test_add_button_rejects_exceeding_plan_limit(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    buttons = [
        {
            "title": f"Link {index}",
            "url": f"https://example.com/{index}",
            "style": None,
        }
        for index in range(1, 6)
    ]
    saved = save_project(store, buttons)

    with pytest.raises(ValueError):
        store.add_button(
            project_id=saved["id"],
            owner_id=1001,
            button={
                "title": "Sixth",
                "url": "https://example.com/6",
                "style": None,
            },
            max_buttons=5,
        )

    assert store.get_for_user(saved["id"], 1001)["buttons"] == buttons


def test_add_button_rejects_invalid_url_without_changing_storage(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    with pytest.raises(ValueError):
        store.add_button(
            project_id=saved["id"],
            owner_id=1001,
            button={
                "title": "Invalid",
                "url": "javascript:alert(1)",
                "style": None,
            },
            max_buttons=5,
        )

    assert store.get_for_user(saved["id"], 1001)["buttons"] == sample_buttons()


def test_detail_keyboard_shows_add_button_below_limit(tmp_path, monkeypatch):
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)

    project = {
        "id": "test-project",
        "owner_id": 1001,
        "post_url": "https://t.me/example_channel/100",
        "buttons": sample_buttons(),
    }

    keyboard = _project_detail_keyboard(project, "fa")
    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

    assert "projects:add:test-project" in callbacks


def test_detail_keyboard_hides_add_button_at_free_limit(monkeypatch):
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)

    project = {
        "id": "test-project",
        "owner_id": 1001,
        "post_url": "https://t.me/example_channel/100",
        "buttons": [
            {
                "title": f"Link {index}",
                "url": f"https://example.com/{index}",
                "style": None,
            }
            for index in range(1, 6)
        ],
    }

    keyboard = _project_detail_keyboard(project, "en-US")
    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

    assert "projects:add:test-project" not in callbacks


def test_add_button_rollback_when_telegram_sync_fails(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    async def fail_sync(bot, project):
        raise RuntimeError("Simulated Telegram rejection")

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        fail_sync,
    )

    with pytest.raises(project_management.ProjectUpdateError):
        asyncio.run(
            project_management._apply_new_button(
                bot=object(),
                project_id=saved["id"],
                owner_id=1001,
                button={
                    "title": "New",
                    "url": "https://example.com/new",
                    "style": None,
                },
                max_buttons=5,
                store=store,
            )
        )

    assert store.get_for_user(saved["id"], 1001) == saved


def test_add_button_keeps_change_after_successful_telegram_sync(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    async def successful_sync(bot, project):
        assert len(project["buttons"]) == 3

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        successful_sync,
    )

    updated = asyncio.run(
        project_management._apply_new_button(
            bot=object(),
            project_id=saved["id"],
            owner_id=1001,
            button={
                "title": "New",
                "url": "https://example.com/new",
                "style": None,
            },
            max_buttons=5,
            store=store,
        )
    )

    assert len(updated["buttons"]) == 3
    assert store.get_for_user(saved["id"], 1001) == updated
