from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

from bot.features.q_reaction_settings import get_q_reaction_settings

DEFAULT_Q_REACTIONS_FILE = Path("data/q_reactions.json")

# Telegram's current Bot API standard ReactionTypeEmoji catalog (73 entries).
# The first four keys are intentionally stable to preserve existing Q BUTTON data.
TELEGRAM_STANDARD_REACTIONS: tuple[str, ...] = (
    "❤️", "👍", "👎", "🔥", "🥰", "👏", "😁", "🤔", "🤯", "😱",
    "🤬", "😢", "🎉", "🤩", "🤮", "💩", "🙏", "👌", "🕊", "🤡",
    "🥱", "🥴", "😍", "🐳", "❤️‍🔥", "🌚", "🌭", "💯", "🤣", "⚡",
    "🍌", "🏆", "💔", "🤨", "😐", "🍓", "🍾", "💋", "🖕", "😈",
    "😴", "😭", "🤓", "👻", "👨‍💻", "👀", "🎃", "🙈", "😇", "😨",
    "🤝", "✍", "🤗", "🫡", "🎅", "🎄", "☃", "💅", "🤪", "🗿",
    "🆒", "💘", "🙉", "🦄", "😘", "💊", "🙊", "😎", "👾", "🤷‍♂",
    "🤷", "🤷‍♀", "😡",
)

REACTION_OPTIONS: dict[str, str] = {
    "heart": TELEGRAM_STANDARD_REACTIONS[0],
    "like": TELEGRAM_STANDARD_REACTIONS[1],
    "dislike": TELEGRAM_STANDARD_REACTIONS[2],
    "fire": TELEGRAM_STANDARD_REACTIONS[3],
}
REACTION_OPTIONS.update(
    {
        f"r{index:02d}": emoji
        for index, emoji in enumerate(TELEGRAM_STANDARD_REACTIONS[4:], start=5)
    }
)

REACTION_STYLES: tuple[str | None, ...] = (None, "primary", "success", "danger")
_STYLE_LABELS = {
    None: "شفاف / Default",
    "primary": "آبی / Blue",
    "success": "سبز / Green",
    "danger": "قرمز / Red",
}
REACTION_PAGE_SIZE = 20
REACTION_GRID_COLUMNS = 5
REACTION_POST_COLUMNS = 5

_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class QReactionError(RuntimeError):
    pass


class QReactionStorage:
    """Stores one active vote per user and per managed Telegram post."""

    def __init__(self, path: str | Path = DEFAULT_Q_REACTIONS_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")
        with self._lock, lock_path.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "posts": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise QReactionError("Unable to read Q Reactions storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("posts"), dict)
        ):
            raise QReactionError("Invalid Q Reactions storage format.")
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise QReactionError("Unable to write Q Reactions storage.") from exc

    @staticmethod
    def _empty_post(chat_id: int, message_id: int) -> dict[str, Any]:
        return {
            "chat_id": chat_id,
            "message_id": message_id,
            "choices": {},
            "votes": {},
            "updated_at": datetime.now(UTC).isoformat(),
        }

    def get(self, project_id: str) -> dict[str, Any]:
        with self._locked():
            record = self._read()["posts"].get(project_id)
            if not isinstance(record, dict):
                return {"choices": {}, "votes": {}}
            return json.loads(json.dumps(record))

    def set_enabled(
        self,
        project_id: str,
        chat_id: int,
        message_id: int,
        reaction_key: str,
        enabled: bool,
    ) -> dict[str, Any]:
        if reaction_key not in REACTION_OPTIONS or not isinstance(enabled, bool):
            raise ValueError("Invalid reaction configuration.")
        settings = get_q_reaction_settings() if enabled else None
        if settings is not None and not settings["enabled"]:
            raise QReactionError("Q Reactions are disabled in feature settings.")
        with self._locked():
            payload = self._read()
            record = payload["posts"].setdefault(
                project_id, self._empty_post(chat_id, message_id)
            )
            if record.get("chat_id") != chat_id or record.get("message_id") != message_id:
                raise QReactionError("Reaction panel does not match this Telegram post.")
            choices = record.setdefault("choices", {})
            if (
                enabled
                and settings is not None
                and reaction_key not in choices
                and len(choices) >= settings["max_reactions_per_post"]
            ):
                raise QReactionError(
                    "This post has reached the configured limit of reactions."
                )
            if enabled:
                current = choices.get(reaction_key, {})
                style = current.get("style") if isinstance(current, dict) else None
                choices[reaction_key] = {
                    "emoji": REACTION_OPTIONS[reaction_key],
                    "style": style,
                }
            else:
                choices.pop(reaction_key, None)
                votes = record.setdefault("votes", {})
                for voter, selected in list(votes.items()):
                    if selected == reaction_key:
                        del votes[voter]
            record["updated_at"] = datetime.now(UTC).isoformat()
            self._write(payload)
            return json.loads(json.dumps(record))

    def set_style(
        self,
        project_id: str,
        chat_id: int,
        message_id: int,
        reaction_key: str,
        style: str | None,
    ) -> dict[str, Any]:
        if reaction_key not in REACTION_OPTIONS or style not in REACTION_STYLES:
            raise ValueError("Invalid reaction style.")
        with self._locked():
            payload = self._read()
            record = payload["posts"].get(project_id)
            if (
                not isinstance(record, dict)
                or record.get("chat_id") != chat_id
                or record.get("message_id") != message_id
            ):
                raise QReactionError("Reaction panel does not exist for this post.")
            choice = record.get("choices", {}).get(reaction_key)
            if not isinstance(choice, dict):
                raise QReactionError("Enable this reaction before choosing its color.")
            choice["style"] = style
            record["updated_at"] = datetime.now(UTC).isoformat()
            self._write(payload)
            return json.loads(json.dumps(record))

    def vote(
        self,
        project_id: str,
        chat_id: int,
        message_id: int,
        user_id: int,
        reaction_key: str,
    ) -> tuple[str | None, dict[str, int]]:
        if user_id <= 0 or reaction_key not in REACTION_OPTIONS:
            raise ValueError("Invalid reaction vote.")
        if not get_q_reaction_settings()["enabled"]:
            raise QReactionError("Q Reactions are disabled in feature settings.")
        with self._locked():
            payload = self._read()
            record = payload["posts"].get(project_id)
            if (
                not isinstance(record, dict)
                or record.get("chat_id") != chat_id
                or record.get("message_id") != message_id
            ):
                raise QReactionError("This reaction button does not belong to this post.")
            choices = record.get("choices", {})
            if reaction_key not in choices:
                raise QReactionError("This reaction is not enabled for this post.")
            votes = record.setdefault("votes", {})
            user_key = str(user_id)
            previous = votes.get(user_key)
            if previous == reaction_key:
                del votes[user_key]
                selected: str | None = None
            else:
                votes[user_key] = reaction_key
                selected = reaction_key
            counts = {key: 0 for key in choices}
            for choice in votes.values():
                if choice in counts:
                    counts[choice] += 1
            record["updated_at"] = datetime.now(UTC).isoformat()
            self._write(payload)
            return selected, counts

    def counts(self, project_id: str) -> dict[str, int]:
        record = self.get(project_id)
        choices = record.get("choices", {})
        votes = record.get("votes", {})
        counts = {key: 0 for key in choices}
        for selected in votes.values():
            if selected in counts:
                counts[selected] += 1
        return counts

    def delete_user_votes(self, user_id: int) -> int:
        removed = 0
        with self._locked():
            payload = self._read()
            changed = False
            for record in payload["posts"].values():
                if not isinstance(record, dict):
                    continue
                votes = record.get("votes", {})
                if isinstance(votes, dict) and str(user_id) in votes:
                    del votes[str(user_id)]
                    removed += 1
                    changed = True
            if changed:
                self._write(payload)
        return removed

    def delete_project(self, project_id: str) -> None:
        with self._locked():
            payload = self._read()
            if payload["posts"].pop(project_id, None) is not None:
                self._write(payload)


def build_project_keyboard(
    project: dict[str, Any],
    storage: QReactionStorage | None = None,
) -> Any:
    """Combine existing URL buttons with enabled Q Reactions in compact rows."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    from bot.services.button_builder_service import build_button_keyboard

    buttons = project.get("buttons", [])
    rows: list[list[InlineKeyboardButton]] = []
    if buttons:
        base = build_button_keyboard(
            buttons,
            str(project.get("layout", "vertical")),
            max_buttons=10,
        )
        rows.extend([list(row) for row in base.inline_keyboard])

    project_id = str(project.get("id", ""))
    if project_id and get_q_reaction_settings()["enabled"]:
        service = storage or QReactionStorage()
        record = service.get(project_id)
        choices = record.get("choices", {})
        counts = service.counts(project_id)
        reaction_buttons: list[InlineKeyboardButton] = []
        for key in REACTION_OPTIONS:
            choice = choices.get(key)
            if not isinstance(choice, dict):
                continue
            emoji = str(choice.get("emoji", REACTION_OPTIONS[key]))
            count = counts.get(key, 0)
            style = choice.get("style")
            if style not in REACTION_STYLES:
                style = None
            reaction_buttons.append(
                InlineKeyboardButton(
                    text=f"{emoji} {count}",
                    callback_data=f"qrx:vote:{project_id}:{key}",
                    style=style,
                )
            )
        for offset in range(0, len(reaction_buttons), REACTION_POST_COLUMNS):
            rows.append(reaction_buttons[offset : offset + REACTION_POST_COLUMNS])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


__all__ = [
    "QReactionError",
    "QReactionStorage",
    "REACTION_OPTIONS",
    "TELEGRAM_STANDARD_REACTIONS",
    "REACTION_STYLES",
    "REACTION_PAGE_SIZE",
    "REACTION_GRID_COLUMNS",
    "_STYLE_LABELS",
    "build_project_keyboard",
]

# Q_REACTIONS_SETTINGS_STAGE06
