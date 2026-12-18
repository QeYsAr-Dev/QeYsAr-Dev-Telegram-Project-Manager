from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram.types import CallbackQuery, Message

from bot.services.button_project_service import ButtonProjectStore
from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService


class ProjectChannelAccessMiddleware:
    """Revalidate Telegram channel privileges before project/builder actions.

    This middleware deliberately fails closed when a project-scoped callback or
    an active project FSM session cannot be resolved to a registered channel.
    Q Reactions vote callbacks are viewer-facing post interactions and are
    handled by their own feature checks.
    """

    _SAFE_CALLBACKS = frozenset(
        {
            "builder:cancel",
            "builder:home",
            "builder:back",
            "projects:home",
            "projects:list",
            "dashboard:home",
        }
    )

    _PROJECT_STATE_MARKERS = (
        "ButtonBuilderStates",
        "ButtonManagementStates",
        "ProjectFlowStates",
    )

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

    @classmethod
    def _callback_requires_channel_access(cls, callback_data: str) -> bool:
        if not callback_data or callback_data in cls._SAFE_CALLBACKS:
            return False
        if callback_data.startswith("qrx:vote:"):
            return False
        return callback_data.startswith(("projects:", "qrx:", "builder:"))

    @classmethod
    def _is_project_state(cls, current_state: str | None) -> bool:
        return bool(
            current_state
            and any(marker in current_state for marker in cls._PROJECT_STATE_MARKERS)
        )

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
        requires_callback_access = self._callback_requires_channel_access(callback_data)

        if callback_data.startswith("qrx:vote:") or callback_data in self._SAFE_CALLBACKS:
            return await handler(event, data)
        if isinstance(event, Message) and (event.text or "").startswith("/"):
            return await handler(event, data)

        project_id = self._project_id_from_callback(callback_data)
        chat_id: int | None = None
        state = data.get("state")
        current_state: str | None = None
        state_data: dict[str, Any] = {}

        if state is not None:
            try:
                current_state = await state.get_state()
                if self._is_project_state(current_state):
                    state_data = await state.get_data()
                    if not isinstance(state_data, dict):
                        return await self._deny(
                            event,
                            state,
                            "The project session data is invalid. Please reopen the project.",
                        )
            except Exception:
                # A project-related callback must never continue when its FSM
                # session cannot be read and therefore cannot be authorized.
                if requires_callback_access or isinstance(event, Message):
                    return await self._deny(
                        event,
                        state,
                        "The project session could not be verified. Please reopen the project.",
                    )
                return await handler(event, data)

            if project_id is None and isinstance(state_data.get("project_id"), str):
                project_id = state_data["project_id"]

            raw_chat_id = state_data.get("chat_id")
            if raw_chat_id is not None:
                if isinstance(raw_chat_id, int) and not isinstance(raw_chat_id, bool):
                    chat_id = raw_chat_id
                else:
                    return await self._deny(
                        event,
                        state,
                        "The stored channel reference is invalid. Please restart the operation.",
                    )

        if project_id is not None:
            project = ButtonProjectStore().find_by_id(project_id)
            if not isinstance(project, dict):
                return await self._deny(event, state, "This project no longer exists.")
            raw_chat_id = project.get("chat_id")
            if (
                not isinstance(raw_chat_id, int)
                or isinstance(raw_chat_id, bool)
                or raw_chat_id >= 0
            ):
                return await self._deny(
                    event,
                    state,
                    "The project is not linked to a valid Telegram channel.",
                )
            chat_id = raw_chat_id

        # The first post-link message is verified directly inside receive_post
        # and post_handler, because the target channel is not known before then.
        is_preflight_post = bool(
            current_state
            and current_state.endswith(":waiting_for_post")
        )

        if self._is_project_state(current_state) and not is_preflight_post and chat_id is None:
            return await self._deny(
                event,
                state,
                "The project session has no verified channel. Please restart the operation.",
            )

        if chat_id is None:
            if requires_callback_access:
                return await self._deny(
                    event,
                    state,
                    "This project action has no verifiable channel context.",
                )
            return await handler(event, data)

        if chat_id >= 0:
            return await self._deny(
                event,
                state,
                "The channel reference is invalid. Please reopen the project.",
            )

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
