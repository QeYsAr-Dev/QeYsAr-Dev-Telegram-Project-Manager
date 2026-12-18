from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram.types import CallbackQuery, Message

from bot.services.button_project_service import ButtonProjectStore
from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService


class ProjectChannelAccessMiddleware:
    """Revalidate Telegram channel privileges before every project/builder mutation."""

    @staticmethod
    def _project_id_from_callback(callback_data: str) -> str | None:
        if callback_data.startswith("qrx:vote:"):
            return None
        parts = callback_data.split(":")
        if not parts:
            return None
        if parts[0] == "projects":
            if len(parts) >= 5 and parts[1] == "field":
                return parts[3]
            if len(parts) >= 3 and parts[1] in {
                "open", "edit", "style", "delete", "add", "add-style",
                "layout", "set-layout",
            }:
                return parts[2]
        if parts[0] == "qrx" and len(parts) >= 3 and parts[1] in {
            "manage", "toggle", "page", "colors", "color", "color-set", "apply",
        }:
            return parts[2]
        return None

    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        callback_data = event.data or "" if isinstance(event, CallbackQuery) else ""
        if callback_data.startswith("qrx:vote:") or callback_data in {
            "builder:cancel", "builder:home", "builder:back",
            "projects:delete-cancel", "projects:add-cancel",
            "projects:home", "projects:list", "dashboard:home",
        }:
            return await handler(event, data)
        if isinstance(event, Message) and (event.text or "").startswith("/"):
            return await handler(event, data)

        project_id = self._project_id_from_callback(callback_data)
        chat_id: int | None = None
        state = data.get("state")
        if state is not None:
            try:
                current_state = await state.get_state()
                state_is_project_flow = bool(
                    current_state
                    and (
                        "ButtonBuilderStates" in current_state
                        or "ButtonManagementStates" in current_state
                        or "ProjectFlowStates" in current_state
                    )
                )
                state_data = await state.get_data() if state_is_project_flow else {}
            except Exception:
                state_data = {}
            if project_id is None and isinstance(state_data.get("project_id"), str):
                project_id = state_data["project_id"]
            raw_chat_id = state_data.get("chat_id")
            if isinstance(raw_chat_id, int):
                chat_id = raw_chat_id

        if project_id is not None:
            project = ButtonProjectStore().find_by_id(project_id)
            if project is None:
                return await self._deny(event, state, "This project no longer exists.")
            raw_chat_id = project.get("chat_id")
            if isinstance(raw_chat_id, int):
                chat_id = raw_chat_id

        if chat_id is None:
            return await handler(event, data)

        bot = data.get("bot")
        if bot is None:
            return await self._deny(event, state, "Telegram bot context is unavailable.")
        try:
            await ChannelAccessService().verify_and_authorize(bot, chat_id, user.id)
        except ChannelAccessDenied as exc:
            return await self._deny(event, state, str(exc))
        return await handler(event, data)

    @staticmethod
    async def _deny(event: Any, state: Any, reason: str) -> None:
        if state is not None:
            with contextlib.suppress(Exception):
                await state.clear()
        if isinstance(event, CallbackQuery):
            await event.answer(reason[:190], show_alert=True)
        elif isinstance(event, Message):
            await event.answer(
                "⛔ دسترسی این عملیات تأیید نشد.\n\n"
                "فقط مالک کانال یا مدیر موردتأیید او که هنوز مجوز ویرایش "
                "پست‌ها را دارد می‌تواند ادامه دهد."
            )
        return None
