from __future__ import annotations

import re
from urllib.parse import urlsplit

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

MAX_FREE_BUTTONS = 5
MAX_PREMIUM_BUTTONS = 10
# Backwards-compatible default: callers that do not supply a plan remain Free.
MAX_BUTTONS = MAX_FREE_BUTTONS
MAX_TITLE_LENGTH = 64
ALLOWED_STYLES = {None, "primary", "success", "danger"}
ALLOWED_LAYOUTS = {"horizontal", "vertical", "mixed"}
STYLE_LABELS = {
    None: "شفاف",
    "primary": "آبی",
    "success": "سبز",
    "danger": "قرمز",
}


def normalize_button_url(value: str) -> str | None:
    """Normalize Telegram usernames/short links and validate safe button URLs."""
    if not isinstance(value, str):
        return None

    value = value.strip()
    if not value or len(value) > 2048 or any(char.isspace() or ord(char) < 32 for char in value):
        return None

    if value.startswith("@"):
        username = value[1:]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
            return None
        return f"https://t.me/{username}"

    if value.lower().startswith("t.me/") or value.lower().startswith("www.t.me/"):
        value = f"https://{value}"

    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() in {"http", "https"}:
            if not parsed.netloc or not parsed.hostname or parsed.username or parsed.password:
                return None
            _ = parsed.port  # Force validation of malformed port values.
            return value
        if parsed.scheme.lower() == "tg" and parsed.netloc:
            return value
    except ValueError:
        return None

    return None


def is_valid_button_url(value: str) -> bool:
    return normalize_button_url(value) is not None


def build_button_keyboard(
    buttons: list[dict[str, object]],
    layout: str,
    *,
    max_buttons: int = MAX_FREE_BUTTONS,
) -> InlineKeyboardMarkup:
    if not 1 <= len(buttons) <= max_buttons:
        raise ValueError(f"A keyboard must contain between 1 and {max_buttons} buttons.")

    if layout not in ALLOWED_LAYOUTS:
        raise ValueError("Unsupported keyboard layout.")

    telegram_buttons: list[InlineKeyboardButton] = []

    for item in buttons:
        title = item.get("title")
        url = item.get("url")
        style = item.get("style")

        if not isinstance(title, str) or not 1 <= len(title) <= MAX_TITLE_LENGTH:
            raise ValueError("Invalid button title.")

        normalized_url = normalize_button_url(url) if isinstance(url, str) else None
        if normalized_url is None:
            raise ValueError("Invalid button URL.")

        if style not in ALLOWED_STYLES:
            raise ValueError("Invalid button style.")

        telegram_buttons.append(
            InlineKeyboardButton(
                text=title,
                url=normalized_url,
                style=style,
            )
        )

    if layout == "horizontal":
        rows = [telegram_buttons]
    elif layout == "vertical":
        rows = [[button] for button in telegram_buttons]
    else:
        rows = [telegram_buttons[index : index + 2] for index in range(0, len(telegram_buttons), 2)]

    return InlineKeyboardMarkup(inline_keyboard=rows)
