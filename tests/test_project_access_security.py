from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import CallbackQuery

from bot.services import project_access
from bot.services.project_access import ProjectChannelAccessMiddleware


class FakeState:
    def __init__(self, current_state=None, data=None, *, fail_data=False):
        self.current_state = current_state
        self.data = data or {}
        self.fail_data = fail_data
        self.cleared = False

    async def get_state(self):
        return self.current_state

    async def get_data(self):
        if self.fail_data:
            raise RuntimeError("FSM storage unavailable")
        return self.data

    async def clear(self):
        self.cleared = True


def _callback(data: str) -> CallbackQuery:
    return CallbackQuery.model_construct(data=data)


@pytest.mark.asyncio
async def test_unknown_project_callback_fails_closed(monkeypatch):
    middleware = ProjectChannelAccessMiddleware()
    callback = _callback("projects:future-admin-action")
    state = FakeState()
    denied: list[str] = []
    called = False

    async def deny(event, current_state, reason):
        denied.append(reason)
        if current_state is not None:
            await current_state.clear()
        return None

    async def handler(event, data):
        nonlocal called
        called = True
        return "handled"

    monkeypatch.setattr(middleware, "_deny", deny)

    result = await middleware(
        handler,
        callback,
        {"event_from_user": SimpleNamespace(id=101), "state": state},
    )

    assert result is None
    assert not called
    assert denied
    assert state.cleared


@pytest.mark.asyncio
async def test_project_action_fails_closed_when_fsm_cannot_be_read(monkeypatch):
    middleware = ProjectChannelAccessMiddleware()
    callback = _callback("projects:delete-confirm")
    state = FakeState(
        "ButtonManagementStates:waiting_for_delete_confirmation",
        fail_data=True,
    )
    denied: list[str] = []
    handler = AsyncMock()

    async def deny(event, current_state, reason):
        denied.append(reason)
        if current_state is not None:
            await current_state.clear()
        return None

    monkeypatch.setattr(middleware, "_deny", deny)

    await middleware(
        handler,
        callback,
        {"event_from_user": SimpleNamespace(id=101), "state": state},
    )

    handler.assert_not_awaited()
    assert denied
    assert state.cleared


@pytest.mark.asyncio
async def test_resolved_project_action_requires_live_channel_verification(monkeypatch):
    middleware = ProjectChannelAccessMiddleware()
    callback = _callback("projects:open:project-1")
    state = FakeState()
    handler = AsyncMock(return_value="handled")
    verified: list[tuple[int, int]] = []

    class FakeProjectStore:
        def find_by_id(self, project_id):
            assert project_id == "project-1"
            return {"id": project_id, "chat_id": -1001234567890}

    class FakeAccessService:
        async def verify_and_authorize(self, bot, chat_id, user_id):
            verified.append((chat_id, user_id))
            return {"owner_user_id": user_id}

    monkeypatch.setattr(project_access, "ButtonProjectStore", FakeProjectStore)
    monkeypatch.setattr(project_access, "ChannelAccessService", FakeAccessService)

    result = await middleware(
        handler,
        callback,
        {
            "event_from_user": SimpleNamespace(id=101),
            "state": state,
            "bot": object(),
        },
    )

    assert result == "handled"
    handler.assert_awaited_once()
    assert verified == [(-1001234567890, 101)]


@pytest.mark.asyncio
async def test_public_reaction_vote_is_not_treated_as_channel_management(monkeypatch):
    middleware = ProjectChannelAccessMiddleware()
    callback = _callback("qrx:vote:project-1:heart")
    handler = AsyncMock(return_value="vote-handled")

    result = await middleware(
        handler,
        callback,
        {"event_from_user": SimpleNamespace(id=501)},
    )

    assert result == "vote-handled"
    handler.assert_awaited_once()


def test_channel_scoped_callback_classification_is_fail_closed():
    assert ProjectChannelAccessMiddleware._callback_requires_channel_access(
        "projects:future-action"
    )
    assert ProjectChannelAccessMiddleware._callback_requires_channel_access(
        "qrx:toggle:project-1:heart:0"
    )
    assert ProjectChannelAccessMiddleware._callback_requires_channel_access(
        "builder:confirm"
    )
    assert not ProjectChannelAccessMiddleware._callback_requires_channel_access(
        "projects:list"
    )
    assert not ProjectChannelAccessMiddleware._callback_requires_channel_access(
        "qrx:vote:project-1:heart"
    )


@pytest.mark.asyncio
async def test_live_project_list_hides_channels_without_current_telegram_access(
    monkeypatch,
):
    from bot.handlers import project_management

    projects = [
        {"id": "allowed-1", "chat_id": -100111, "post_url": "https://t.me/a/1"},
        {"id": "allowed-2", "chat_id": -100111, "post_url": "https://t.me/a/2"},
        {"id": "revoked", "chat_id": -100222, "post_url": "https://t.me/b/1"},
        {"id": "invalid", "chat_id": "-100333", "post_url": "https://t.me/c/1"},
    ]
    calls: list[int] = []

    class FakeAccessService:
        async def verify_and_authorize(self, bot, chat_id, user_id):
            calls.append(chat_id)
            if chat_id == -100222:
                raise project_access.ChannelAccessDenied("Manager access was revoked.")

    monkeypatch.setattr(project_management, "ChannelAccessService", FakeAccessService)

    visible = await project_management._filter_live_authorized_projects(
        object(),
        202,
        projects,
    )

    assert [item["id"] for item in visible] == ["allowed-1", "allowed-2"]
    assert calls == [-100111, -100222]


@pytest.mark.asyncio
async def test_live_project_list_fails_closed_without_bot_context():
    from bot.handlers import project_management

    visible = await project_management._filter_live_authorized_projects(
        None,
        202,
        [{"id": "project-1", "chat_id": -100111}],
    )

    assert visible == []
