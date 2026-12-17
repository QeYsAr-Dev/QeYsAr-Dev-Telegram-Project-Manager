import asyncio

import pytest

from bot.handlers import project_management
from bot.handlers.project_management import (
    _project_detail_keyboard,
    _project_layout_keyboard,
)
from bot.services.button_project_service import ButtonProjectStore


def sample_buttons():
    return [
        {"title": "Portfolio", "url": "https://example.com/portfolio", "style": None},
        {"title": "Contact", "url": "https://example.com/contact", "style": "primary"},
    ]


def save_project(store):
    return store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/100",
        chat_id=-1001234567890,
        message_id=100,
        buttons=sample_buttons(),
        layout="vertical",
        max_buttons=5,
    )


def test_update_layout_preserves_custom_buttons(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    updated = store.update_layout(
        project_id=saved["id"],
        owner_id=1001,
        layout="horizontal",
    )

    assert updated["layout"] == "horizontal"
    assert updated["buttons"] == saved["buttons"]
    assert store.get_for_user(saved["id"], 1001) == updated


def test_invalid_layout_does_not_change_storage(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    with pytest.raises(ValueError):
        store.update_layout(
            project_id=saved["id"],
            owner_id=1001,
            layout="diagonal",
        )

    assert store.get_for_user(saved["id"], 1001) == saved


def test_project_detail_keyboard_contains_layout_action(monkeypatch):
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)

    project = {
        "id": "test-project",
        "owner_id": 1001,
        "post_url": "https://t.me/example_channel/100",
        "buttons": sample_buttons(),
        "layout": "vertical",
    }

    keyboard = _project_detail_keyboard(project, "fa")

    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

    assert "projects:layout:test-project" in callbacks


def test_layout_keyboard_contains_all_options_and_navigation():
    keyboard = _project_layout_keyboard("test-project", "en-US")

    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]

    assert "projects:set-layout:test-project:horizontal" in callbacks
    assert "projects:set-layout:test-project:vertical" in callbacks
    assert "projects:set-layout:test-project:mixed" in callbacks
    assert "projects:open:test-project" in callbacks
    assert "projects:home" in callbacks


def test_layout_change_rolls_back_if_telegram_fails(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    async def fail_sync(bot, project):
        assert project["layout"] == "horizontal"
        raise RuntimeError("Simulated Telegram rejection")

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        fail_sync,
    )

    with pytest.raises(project_management.ProjectUpdateError):
        asyncio.run(
            project_management._apply_layout_change(
                bot=object(),
                project_id=saved["id"],
                owner_id=1001,
                layout="horizontal",
                store=store,
            )
        )

    assert store.get_for_user(saved["id"], 1001) == saved


def test_successful_layout_change_syncs_and_persists(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_project(store)

    async def successful_sync(bot, project):
        assert project["layout"] == "mixed"
        assert project["buttons"] == saved["buttons"]

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        successful_sync,
    )

    updated = asyncio.run(
        project_management._apply_layout_change(
            bot=object(),
            project_id=saved["id"],
            owner_id=1001,
            layout="mixed",
            store=store,
        )
    )

    assert updated["layout"] == "mixed"
    assert updated["buttons"] == saved["buttons"]
    assert store.get_for_user(saved["id"], 1001) == updated


@pytest.mark.asyncio
async def test_project_layout_callback_acknowledges_before_telegram_sync(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import Chat, Message

    user_id = 1001
    message = Message(
        message_id=200,
        date=datetime.now(UTC),
        chat=Chat(id=user_id, type="private"),
        text="Choose a layout",
    )
    callback = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=user_id),
        data="projects:set-layout:test-project:horizontal",
        bot=object(),
        answer=AsyncMock(),
    )
    updated = {
        "id": "test-project",
        "owner_id": user_id,
        "post_url": "https://t.me/example_channel/100",
        "buttons": sample_buttons(),
        "layout": "horizontal",
    }

    async def apply_layout(**kwargs):
        assert callback.answer.await_count == 1
        assert kwargs["layout"] == "horizontal"
        return updated

    monkeypatch.setattr(project_management, "_language", lambda _user_id: "fa")
    monkeypatch.setattr(project_management, "_apply_layout_change", apply_layout)
    show_project = AsyncMock()
    monkeypatch.setattr(project_management, "_show_project", show_project)

    await project_management.project_set_layout_callback(callback)

    callback.answer.assert_awaited_once_with()
    show_project.assert_awaited_once_with(message, updated, "fa")


@pytest.mark.asyncio
async def test_project_layout_callback_keeps_retry_keyboard_after_sync_failure(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from aiogram.types import Chat, Message

    user_id = 1002
    message = Message(
        message_id=201,
        date=datetime.now(UTC),
        chat=Chat(id=user_id, type="private"),
        text="Choose a layout",
    )
    edit_text = AsyncMock()
    monkeypatch.setattr(Message, "edit_text", edit_text)
    callback = SimpleNamespace(
        message=message,
        from_user=SimpleNamespace(id=user_id),
        data="projects:set-layout:test-project:vertical",
        bot=object(),
        answer=AsyncMock(),
    )

    async def fail_layout(**_kwargs):
        raise project_management.ProjectUpdateError("simulated sync failure")

    monkeypatch.setattr(project_management, "_language", lambda _user_id: "fa")
    monkeypatch.setattr(project_management, "_apply_layout_change", fail_layout)

    await project_management.project_set_layout_callback(callback)

    callback.answer.assert_awaited_once_with()
    edit_text.assert_awaited_once()
    assert edit_text.await_args.kwargs["reply_markup"] == _project_layout_keyboard(
        "test-project", "fa"
    )
