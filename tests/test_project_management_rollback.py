from __future__ import annotations

import asyncio

from bot.handlers import project_management
from bot.services.button_project_service import ButtonProjectStore


def save_project(store: ButtonProjectStore) -> dict:
    return store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/100",
        chat_id=-1001234567890,
        message_id=100,
        buttons=[
            {"title": "First", "url": "https://example.com/1", "style": None},
            {"title": "Second", "url": "https://example.com/2", "style": "primary"},
            {"title": "Third", "url": "https://example.com/3", "style": "success"},
        ],
        layout="vertical",
        max_buttons=5,
    )


def update_project(store: ButtonProjectStore, saved: dict) -> dict:
    return store.update_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
        changes={"title": "Updated second"},
    )


def test_telegram_failure_restores_previous_local_snapshot(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    previous = save_project(store)
    updated = update_project(store, previous)

    async def reject_telegram_update(bot, project):
        assert project == updated
        raise RuntimeError("Simulated Telegram API failure")

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        reject_telegram_update,
    )

    result = asyncio.run(
        project_management._restore_on_telegram_failure(
            store=store,
            previous=previous,
            updated=updated,
            bot=object(),
        )
    )

    assert result is False
    assert store.get_for_user(previous["id"], 1001) == previous


def test_successful_telegram_sync_keeps_updated_snapshot(tmp_path, monkeypatch):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    previous = save_project(store)
    updated = update_project(store, previous)

    async def accept_telegram_update(bot, project):
        assert project == updated

    monkeypatch.setattr(
        project_management,
        "_sync_project_to_telegram",
        accept_telegram_update,
    )

    result = asyncio.run(
        project_management._restore_on_telegram_failure(
            store=store,
            previous=previous,
            updated=updated,
            bot=object(),
        )
    )

    assert result is True
    assert store.get_for_user(previous["id"], 1001) == updated


def test_syncing_project_without_buttons_removes_telegram_keyboard():
    class FakeBot:
        def __init__(self):
            self.call = None

        async def edit_message_reply_markup(
            self,
            *,
            chat_id,
            message_id,
            reply_markup,
        ):
            self.call = {
                "chat_id": chat_id,
                "message_id": message_id,
                "reply_markup": reply_markup,
            }

    bot = FakeBot()
    project = {
        "chat_id": -1001234567890,
        "message_id": 100,
        "buttons": [],
        "layout": "vertical",
    }

    asyncio.run(project_management._sync_project_to_telegram(bot, project))

    assert bot.call == {
        "chat_id": -1001234567890,
        "message_id": 100,
        "reply_markup": None,
    }
