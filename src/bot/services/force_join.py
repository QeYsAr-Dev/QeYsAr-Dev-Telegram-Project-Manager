from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Any

from aiogram import Bot
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.services.language_service import LanguageService, get_text
from bot.services.rich_message_service import build_plain_rich_message

REQUIRED_CHANNELS: tuple[tuple[str, str], ...] = (
    ("@QeYsAr_Dev", "https://t.me/QeYsAr_Dev"),
    ("@CH_QBUTTON", "https://t.me/CH_QBUTTON"),
    ("@CH_QBUTTON_News", "https://t.me/CH_QBUTTON_News"),
)
CHECK_CALLBACK = "force_join:check"
MEMBERSHIP_CACHE_TTL_SECONDS = 600.0


def force_join_keyboard(language: str = "fa") -> InlineKeyboardMarkup:
    channel_rows = [
        [
            InlineKeyboardButton(
                text=get_text(language, "force_join_subscribe"),
                url=url,
                style="primary",
            )
        ]
        for _, url in REQUIRED_CHANNELS
    ]
    channel_rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "force_join_check"),
                callback_data=CHECK_CALLBACK,
                style="success",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=channel_rows)


async def _is_member_of_channel(bot: Bot, user_id: int, channel: str) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
    except Exception:
        return False

    status = getattr(member, "status", "")
    status = getattr(status, "value", status)
    if status in {"creator", "administrator", "member"}:
        return True
    return status == "restricted" and bool(getattr(member, "is_member", False))


async def is_channel_member(bot: Bot, user_id: int) -> bool:
    results = await asyncio.gather(
        *(_is_member_of_channel(bot, user_id, channel) for channel, _ in REQUIRED_CHANNELS)
    )
    return all(results)


class ForceJoinMiddleware:
    def __init__(self) -> None:
        # A successful /start check is reused for the active interaction window.
        # Without this cache, every inline-button click triggers three Telegram
        # getChatMember requests before the callback can be acknowledged.
        self._membership_cache: dict[int, float] = {}

    async def _is_verified_member(
        self,
        bot: Bot,
        user_id: int,
        *,
        force_refresh: bool = False,
    ) -> bool:
        now = monotonic()
        expires_at = self._membership_cache.get(user_id)
        if not force_refresh and expires_at is not None and expires_at > now:
            return True

        if expires_at is not None:
            self._membership_cache.pop(user_id, None)

        is_member = await is_channel_member(bot, user_id)
        if is_member:
            self._membership_cache[user_id] = monotonic() + MEMBERSHIP_CACHE_TTL_SECONDS

        # Keep the in-memory cache bounded for long-running bot workers.
        if len(self._membership_cache) > 2048:
            current_time = monotonic()
            self._membership_cache = {
                cached_user_id: expiry
                for cached_user_id, expiry in self._membership_cache.items()
                if expiry > current_time
            }

        return is_member

    async def __call__(
        self,
        handler: Callable[..., Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        bot: Bot = data["bot"]
        language = LanguageService().get_language(user.id) or "fa"

        if isinstance(event, CallbackQuery) and event.data == CHECK_CALLBACK:
            if await self._is_verified_member(bot, user.id, force_refresh=True):
                await event.answer(get_text(language, "force_join_verified_alert"))
                if isinstance(event.message, Message):
                    state = data.get("state")
                    if state is not None:
                        await state.clear()
                    # Import locally to avoid a router/middleware import cycle.
                    from bot.handlers.dashboard import edit_dashboard

                    await edit_dashboard(event.message, language)
            else:
                await event.answer(
                    get_text(language, "force_join_not_member_alert"),
                    show_alert=True,
                )
            return None

        if await self._is_verified_member(bot, user.id):
            return await handler(event, data)

        text = get_text(language, "force_join_required")
        keyboard = force_join_keyboard(language)

        if isinstance(event, Message):
            await event.answer_rich(
                rich_message=build_plain_rich_message(text, language),
                reply_markup=keyboard,
            )
        elif isinstance(event, CallbackQuery):
            await event.answer(
                get_text(language, "force_join_callback_alert"),
                show_alert=True,
            )
            if isinstance(event.message, Message):
                await event.message.answer_rich(
                    rich_message=build_plain_rich_message(text, language),
                    reply_markup=keyboard,
                )
        return None
