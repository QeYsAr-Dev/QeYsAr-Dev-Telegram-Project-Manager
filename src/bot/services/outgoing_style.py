from __future__ import annotations

from html import escape
from typing import Any

from aiogram.client.session.middlewares.base import BaseRequestMiddleware


def _format_message_text(value: str) -> str:
    """Emphasize a short message or only the first non-empty line of a longer one."""
    lines = value.split("\n")
    escaped_lines = [escape(line, quote=False) for line in lines]

    if len(lines) == 1:
        return f"<b>{escaped_lines[0]}</b>"

    first_content_line = next(
        (index for index, line in enumerate(lines) if line.strip()),
        None,
    )
    if first_content_line is not None:
        escaped_lines[first_content_line] = f"<b>{escaped_lines[first_content_line]}</b>"

    return "\n".join(escaped_lines)


class WarmBoldMessagesMiddleware(BaseRequestMiddleware):
    """Apply a clear heading/body hierarchy to outgoing Telegram text and captions."""

    async def __call__(self, make_request: Any, bot: Any, method: Any) -> Any:
        fields = getattr(type(method), "model_fields", {})
        if "parse_mode" not in fields:
            return await make_request(bot, method)

        updates: dict[str, Any] = {}
        for field_name, entities_name in (
            ("text", "entities"),
            ("caption", "caption_entities"),
        ):
            value = getattr(method, field_name, None)
            if not isinstance(value, str) or not value:
                continue

            # Existing Telegram entities are preserved because formatting changes
            # would invalidate their UTF-16 offsets.
            if getattr(method, entities_name, None):
                continue

            updates[field_name] = _format_message_text(value)
            updates[entities_name] = None
            updates["parse_mode"] = "HTML"

        if updates:
            method = method.model_copy(update=updates)

        return await make_request(bot, method)
