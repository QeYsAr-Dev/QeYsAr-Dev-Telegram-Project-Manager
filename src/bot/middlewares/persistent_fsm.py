from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from bot.services.persistent_fsm import PersistentFSM


class PersistentFSMDataMiddleware(BaseMiddleware):
    def __init__(self, fsm: PersistentFSM | None = None) -> None:
        super().__init__()
        self.fsm = fsm or PersistentFSM()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        chat = data.get("event_chat")

        if user is not None:
            user_id = user.id
            chat_id = chat.id if chat is not None else None

            data["persistent_fsm"] = self.fsm
            data["persistent_fsm_data"] = self.fsm.get(
                user_id=user_id,
                chat_id=chat_id,
            )
            data["persistent_fsm_user_id"] = user_id
            data["persistent_fsm_chat_id"] = chat_id

        return await handler(event, data)
