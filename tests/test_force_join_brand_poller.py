from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call

from aiogram.types import CallbackQuery, Chat, Message, Update, User

from bot.handlers.dashboard import page_text
from bot.services import force_join
from bot.services.force_join import (
    CHECK_CALLBACK,
    REQUIRED_CHANNELS,
    ForceJoinMiddleware,
    force_join_keyboard,
    is_channel_member,
)
from bot.services.language_service import LanguageService
from bot.services.worker_poller import WorkerPoller


def test_force_join_keyboard_has_three_blue_channel_links_and_green_check():
    keyboard = force_join_keyboard("fa")

    assert len(keyboard.inline_keyboard) == 4
    channel_buttons = [row[0] for row in keyboard.inline_keyboard[:3]]
    check_button = keyboard.inline_keyboard[3][0]

    assert [button.url for button in channel_buttons] == [url for _, url in REQUIRED_CHANNELS]
    assert all(button.text == "عضویت در کانال" for button in channel_buttons)
    assert all(button.style == "primary" for button in channel_buttons)
    assert check_button.text == "✅ بررسی عضویت"
    assert check_button.callback_data == CHECK_CALLBACK
    assert check_button.style == "success"


async def test_membership_requires_all_three_channels():
    bot = MagicMock()
    bot.get_chat_member = AsyncMock(
        side_effect=[
            SimpleNamespace(status="member"),
            SimpleNamespace(status="administrator"),
            SimpleNamespace(status="creator"),
        ]
    )

    assert await is_channel_member(bot, 77) is True
    checked = {call.kwargs["chat_id"] for call in bot.get_chat_member.await_args_list}
    assert checked == {channel for channel, _ in REQUIRED_CHANNELS}


async def test_membership_fails_when_any_required_channel_is_missing():
    bot = MagicMock()
    bot.get_chat_member = AsyncMock(
        side_effect=[
            SimpleNamespace(status="member"),
            SimpleNamespace(status="left"),
            SimpleNamespace(status="member"),
        ]
    )

    assert await is_channel_member(bot, 77) is False


async def test_force_join_middleware_caches_successful_membership_for_builder_callbacks(
    monkeypatch,
):
    user = SimpleNamespace(id=770)
    bot = MagicMock()
    middleware = ForceJoinMiddleware()
    membership_check = AsyncMock(return_value=True)
    handler = AsyncMock(return_value="handled")
    monkeypatch.setattr(force_join, "is_channel_member", membership_check)
    monkeypatch.setattr(LanguageService, "get_language", lambda self, user_id: "fa")

    event = SimpleNamespace()
    data = {"event_from_user": user, "bot": bot}

    first_result = await middleware(handler, event, data)
    second_result = await middleware(handler, event, data)

    assert first_result == second_result == "handled"
    membership_check.assert_awaited_once_with(bot, user.id)
    assert handler.await_count == 2


async def test_force_join_middleware_does_not_cache_failed_membership(monkeypatch):
    user = SimpleNamespace(id=771)
    bot = MagicMock()
    middleware = ForceJoinMiddleware()
    membership_check = AsyncMock(side_effect=[False, True])
    handler = AsyncMock(return_value="handled")
    monkeypatch.setattr(force_join, "is_channel_member", membership_check)
    monkeypatch.setattr(LanguageService, "get_language", lambda self, user_id: "fa")

    event = SimpleNamespace()
    data = {"event_from_user": user, "bot": bot}

    await middleware(handler, event, data)
    result = await middleware(handler, event, data)

    assert result == "handled"
    membership_check.assert_has_awaits([call(bot, user.id), call(bot, user.id)])


async def test_force_join_check_can_force_a_fresh_membership_lookup(monkeypatch):
    user_id = 772
    bot = MagicMock()
    middleware = ForceJoinMiddleware()
    middleware._membership_cache[user_id] = force_join.monotonic() + 600
    membership_check = AsyncMock(return_value=False)
    monkeypatch.setattr(force_join, "is_channel_member", membership_check)

    result = await middleware._is_verified_member(bot, user_id, force_refresh=True)

    assert result is False
    membership_check.assert_awaited_once_with(bot, user_id)
    assert user_id not in middleware._membership_cache


async def test_force_join_check_revalidates_a_previously_cached_member(monkeypatch):
    user = User(id=773, is_bot=False, first_name="Tester")
    message = Message(
        message_id=12,
        date=datetime.now(UTC),
        chat=Chat(id=773, type="private"),
        text="Membership required",
    )
    callback = CallbackQuery(
        id="force-join-check",
        from_user=user,
        chat_instance="test-chat-instance",
        message=message,
        data=CHECK_CALLBACK,
    )
    middleware = ForceJoinMiddleware()
    middleware._membership_cache[user.id] = force_join.monotonic() + 600
    bot = MagicMock()
    membership_check = AsyncMock(return_value=False)
    callback_answer = AsyncMock()

    monkeypatch.setattr(force_join, "is_channel_member", membership_check)
    monkeypatch.setattr(CallbackQuery, "answer", callback_answer)
    monkeypatch.setattr(LanguageService, "get_language", lambda self, user_id: "fa")

    await middleware(
        AsyncMock(),
        callback,
        {"event_from_user": user, "bot": bot},
    )

    membership_check.assert_awaited_once_with(bot, user.id)
    callback_answer.assert_awaited_once()
    assert callback_answer.await_args.kwargs["show_alert"] is True
    assert user.id not in middleware._membership_cache


def test_dispatcher_shares_one_force_join_middleware_between_messages_and_callbacks(monkeypatch):
    from bot import main as bot_main

    class Observer:
        def __init__(self):
            self.middlewares = []

        def outer_middleware(self, middleware):
            self.middlewares.append(middleware)

    class FakeDispatcher:
        def __init__(self, storage):
            self.storage = storage
            self.message = Observer()
            self.callback_query = Observer()

        def include_router(self, router):
            return None

    monkeypatch.setattr(bot_main, "Dispatcher", FakeDispatcher)
    monkeypatch.setattr(bot_main, "register_handlers", lambda dispatcher: None)

    dispatcher = bot_main.build_dispatcher(MagicMock())

    message_middleware = dispatcher.message.middlewares[0]
    callback_middleware = dispatcher.callback_query.middlewares[0]
    assert message_middleware is callback_middleware
    assert isinstance(message_middleware, ForceJoinMiddleware)


async def test_successful_verification_opens_dashboard_without_another_start(
    monkeypatch,
):
    user = User(id=77, is_bot=False, first_name="Tester")
    message = Message(
        message_id=10,
        date=datetime.now(UTC),
        chat=Chat(id=77, type="private"),
        text="Membership required",
    )
    callback = CallbackQuery(
        id="callback-1",
        from_user=user,
        chat_instance="chat-instance",
        message=message,
        data=CHECK_CALLBACK,
    )

    monkeypatch.setattr(force_join, "is_channel_member", AsyncMock(return_value=True))
    monkeypatch.setattr(LanguageService, "get_language", lambda self, user_id: "fa")
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())

    from bot.handlers import dashboard

    edit_dashboard = AsyncMock()
    monkeypatch.setattr(dashboard, "edit_dashboard", edit_dashboard)
    state = SimpleNamespace(clear=AsyncMock())

    await ForceJoinMiddleware()(
        AsyncMock(),
        callback,
        {"event_from_user": user, "bot": MagicMock(), "state": state},
    )

    edit_dashboard.assert_awaited_once_with(message, "fa")
    state.clear.assert_awaited_once()


async def test_poller_acknowledges_handler_failure_without_replaying_update():
    dispatcher = MagicMock()
    dispatcher.feed_update = AsyncMock(side_effect=RuntimeError("simulated handler failure"))
    poller = WorkerPoller(
        bot=MagicMock(),
        dispatcher=dispatcher,
        relay_url="https://relay.example",
        relay_key="test-key",
    )
    message = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=77, type="private"),
        text="/start",
    )
    update = Update(update_id=123, message=message)

    processed = await poller._process_update_once(update)

    assert processed is True
    assert poller.offset == 124
    dispatcher.feed_update.assert_awaited_once()


async def test_poller_keeps_retry_behavior_for_non_start_handler_failures():
    dispatcher = MagicMock()
    dispatcher.feed_update = AsyncMock(side_effect=RuntimeError("temporary failure"))
    poller = WorkerPoller(
        bot=MagicMock(),
        dispatcher=dispatcher,
        relay_url="https://relay.example",
        relay_key="test-key",
    )
    message = Message(
        message_id=2,
        date=datetime.now(UTC),
        chat=Chat(id=77, type="private"),
        text="hello",
    )
    update = Update(update_id=124, message=message)

    processed = await poller._process_update_once(update)

    assert processed is False
    assert poller.offset is None
    dispatcher.feed_update.assert_awaited_once()


def test_brand_uses_singular_q_button_with_the_existing_font():
    title = page_text("fa", "title")
    assert title.startswith("𝐐 𝐁𝐔𝐓𝐓𝐎𝐍\n")
    assert "𝐐 𝐁𝐔𝐓𝐓𝐎𝐍𝐒" not in title
