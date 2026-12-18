from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram.types import CallbackQuery, Message

from bot.services.activity_service import ActivityService


class ActivityTrackingMiddleware:
    """Tracks accepted private interactions after outer access gates pass."""

    def __init__(self, service: ActivityService | None = None) -> None:
        self.service = service or ActivityService()

    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is not None:
            should_track = False
            if isinstance(event, Message):
                should_track = getattr(event.chat.type, "value", event.chat.type) == "private"
            elif isinstance(event, CallbackQuery):
                message = event.message
                chat = getattr(message, "chat", None)
                chat_type = getattr(
                    getattr(chat, "type", None), "value", getattr(chat, "type", None)
                )
                should_track = chat_type == "private"
            if should_track:
                self.service.touch(user.id)
        return await handler(event, data)
