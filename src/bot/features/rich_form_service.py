from __future__ import annotations

import json
import os
import re
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

DEFAULT_ATTACHMENTS_FILE = Path("data/rich_message_form_attachments.json")
_FORM_ID = re.compile(r"^[0-9a-f]{10}$")
_DRAFT_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class RichFormError(ValueError):
    """Invalid or unavailable form attachment for a Rich Message draft."""


class RichFormAttachmentStore:
    """Owner-scoped sidecar mapping one optional Form Builder form to a draft."""

    def __init__(self, path: str | Path = DEFAULT_ATTACHMENTS_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

    @staticmethod
    def _key(owner_id: int, draft_id: str) -> str:
        if isinstance(owner_id, bool) or not isinstance(owner_id, int) or owner_id <= 0:
            raise ValueError("A positive Telegram owner ID is required.")
        if not isinstance(draft_id, str) or not _DRAFT_ID.fullmatch(draft_id):
            raise ValueError("A valid Rich Message draft ID is required.")
        return f"{owner_id}:{draft_id}"

    @staticmethod
    def _validate_form_id(form_id: str) -> str:
        if not isinstance(form_id, str) or not _FORM_ID.fullmatch(form_id):
            raise ValueError("A valid Form Builder form ID is required.")
        return form_id

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "drafts": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RichFormError("Unable to read Rich Message form attachments.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("drafts"), dict)
            or any(
                not isinstance(key, str)
                or not isinstance(value, str)
                or not _FORM_ID.fullmatch(value)
                for key, value in payload["drafts"].items()
            )
        ):
            raise RichFormError("Rich Message form attachment storage is invalid.")
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError as exc:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise RichFormError("Unable to save Rich Message form attachment.") from exc

    def get_form_id(self, owner_id: int, draft_id: str) -> str | None:
        key = self._key(owner_id, draft_id)
        with self._lock:
            value = self._read()["drafts"].get(key)
            return value if isinstance(value, str) else None

    def attach(self, owner_id: int, draft_id: str, form_id: str) -> str | None:
        key = self._key(owner_id, draft_id)
        normalized = self._validate_form_id(form_id)
        with self._lock:
            payload = self._read()
            previous = payload["drafts"].get(key)
            payload["drafts"][key] = normalized
            self._write(payload)
            return previous if isinstance(previous, str) else None

    def detach(self, owner_id: int, draft_id: str) -> str | None:
        key = self._key(owner_id, draft_id)
        with self._lock:
            payload = self._read()
            previous = payload["drafts"].pop(key, None)
            if previous is not None:
                self._write(payload)
            return previous if isinstance(previous, str) else None

    def delete_draft(self, owner_id: int, draft_id: str) -> bool:
        key = self._key(owner_id, draft_id)
        with self._lock:
            payload = self._read()
            removed = payload["drafts"].pop(key, None) is not None
            if removed:
                self._write(payload)
            return removed


def form_start_url(bot_username: str, form_id: str) -> str:
    if not isinstance(bot_username, str):
        raise TypeError("Bot username must be text.")
    username = bot_username.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{4,31}", username):
        raise ValueError("The bot must have a valid public username to publish an embedded form.")
    RichFormAttachmentStore._validate_form_id(form_id)
    return f"https://t.me/{username}?start=form_{form_id}"


def prepare_form_publication(
    owner_id: int,
    draft_id: str,
    bot_username: str,
    base_markup: Any = None,
) -> tuple[Any, tuple[str, dict[str, Any]] | None]:
    """Activate the attached form and add its private-chat deep-link button.

    Returns the final keyboard and a rollback token. Call rollback_form_publication
    if Telegram rejects the post; on success retain the activation.
    """
    form_id = RichFormAttachmentStore().get_form_id(owner_id, draft_id)
    if form_id is None:
        return base_markup, None

    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    from bot.features.form_builder import _allowed, _owned, _save_form, _settings

    if not _allowed(owner_id) or not _settings()["enabled"]:
        raise RichFormError("Form Builder is not enabled for the form owner.")
    form = _owned(form_id, owner_id)
    if form is None or not isinstance(form.get("fields"), list) or not form["fields"]:
        raise RichFormError("The attached form is missing or has no questions.")

    deep_link = form_start_url(bot_username, form_id)
    previous = {
        "active": bool(form.get("active")),
        "published_at": form.get("published_at"),
    }
    form["active"] = True
    form["published_at"] = datetime.now(UTC).isoformat()
    _save_form(form)

    rows = (
        list(base_markup.inline_keyboard)
        if isinstance(base_markup, InlineKeyboardMarkup)
        else []
    )
    title = str(form.get("title") or "Form").strip()
    label = f"📝 {title[:54]}"[:64]
    rows.append([InlineKeyboardButton(text=label, url=deep_link, style="success")])
    return InlineKeyboardMarkup(inline_keyboard=rows), (form_id, previous)


def rollback_form_publication(
    owner_id: int,
    activation: tuple[str, dict[str, Any]] | None,
) -> None:
    if activation is None:
        return
    form_id, previous = activation
    from bot.features.form_builder import _owned, _save_form

    form = _owned(form_id, owner_id)
    if form is None:
        return
    if not previous.get("active"):
        form["active"] = False
        old_published_at = previous.get("published_at")
        if old_published_at is None:
            form.pop("published_at", None)
        else:
            form["published_at"] = old_published_at
        _save_form(form)
