from __future__ import annotations

import contextlib
import html
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, InputRichMessage

DEFAULT_STUDIO_FILE = Path("data/rich_message_studio.json")
MAX_STUDIO_BLOCKS = 30
MAX_STUDIO_BUTTONS = 10
# Keep the owner editor below Telegram's practical inline-keyboard button ceiling.
MAX_OWNER_STUDIO_BUTTONS = 50
MAX_BLOCK_TEXT = 5000
MAX_MESSAGE_CHARS = 32768
ALLOWED_BLOCK_TYPES = frozenset({"paragraph", "heading", "quote", "code", "divider", "link"})
ALLOWED_BUTTON_STYLES = frozenset({None, "primary", "success", "danger"})
ALLOWED_URL_SCHEMES = frozenset({"http", "https", "tg"})
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class RichMessageStudioError(RuntimeError):
    """Base error for Rich Message Studio storage and editing."""


class RichMessageDraftNotFound(RichMessageStudioError):
    """A draft or template is missing or belongs to another user."""


class RichMessageStudioLimitError(RichMessageStudioError):
    """The active Q Diamond plan does not allow the requested operation."""


def _validate_user_id(user_id: int) -> None:
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("A positive Telegram user ID is required.")


def _validate_title(title: str) -> str:
    if not isinstance(title, str):
        raise TypeError("Title must be text.")
    value = title.strip()
    if not 2 <= len(value) <= 80:
        raise ValueError("Title must contain between 2 and 80 characters.")
    return value


def validate_studio_url(url: str) -> str:
    if not isinstance(url, str):
        raise TypeError("URL must be text.")
    value = url.strip()
    if not value or len(value) > 2048:
        raise ValueError("Only valid HTTP, HTTPS, or Telegram links are supported.")
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
    except ValueError as exc:
        raise ValueError("The destination URL is malformed.") from exc
    if scheme not in ALLOWED_URL_SCHEMES or not parsed.netloc:
        raise ValueError("Only valid HTTP, HTTPS, or Telegram links are supported.")
    if scheme in {"http", "https"} and not hostname:
        raise ValueError("The link must contain a valid host name.")
    return value


def validate_studio_block(block: dict[str, Any]) -> dict[str, str]:
    if not isinstance(block, dict):
        raise TypeError("A message block must be an object.")
    block_type = block.get("type")
    if not isinstance(block_type, str) or block_type not in ALLOWED_BLOCK_TYPES:
        raise ValueError("Unsupported message block type.")
    if block_type == "divider":
        return {"type": "divider"}

    text = block.get("text")
    if not isinstance(text, str):
        raise TypeError("Block text must be a string.")
    text = text.strip()
    if not text or len(text) > MAX_BLOCK_TEXT:
        raise ValueError(f"Block text must contain 1–{MAX_BLOCK_TEXT} characters.")
    if block_type == "heading" and len(text) > 160:
        raise ValueError("A heading cannot exceed 160 characters.")

    result = {"type": block_type, "text": text}
    if block_type == "link":
        result["url"] = validate_studio_url(block.get("url"))
    return result


def _copy_json(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _bump_revision(draft: dict[str, Any]) -> None:
    revision = draft.get("revision", 1)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise RichMessageStudioError("Draft revision data is invalid.")
    draft["revision"] = revision + 1
    draft["updated_at"] = _now()


def _check_limit(limit: int | None, label: str) -> None:
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise ValueError(f"Invalid {label} limit.")
    if limit == 0:
        raise RichMessageStudioLimitError(f"The active plan does not allow {label}.")


class RichMessageStudioStore:
    """Atomic per-user drafts/templates store backed by one versioned JSON file."""

    def __init__(self, path: str | Path = DEFAULT_STUDIO_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            yield

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "drafts": [], "templates": []}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RichMessageStudioError("Unable to read Rich Message Studio storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("drafts"), list)
            or not isinstance(payload.get("templates"), list)
            or any(not isinstance(item, dict) for item in payload["drafts"])
            or any(not isinstance(item, dict) for item in payload["templates"])
        ):
            raise RichMessageStudioError("Invalid Rich Message Studio storage format.")
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise RichMessageStudioError("Unable to save Rich Message Studio data.") from exc

    @staticmethod
    def _owned_record(records: list[dict[str, Any]], record_id: str, owner_id: int):
        return next(
            (
                item
                for item in records
                if isinstance(item, dict)
                and item.get("id") == record_id
                and item.get("owner_id") == owner_id
            ),
            None,
        )

    def list_drafts(self, owner_id: int) -> list[dict[str, Any]]:
        _validate_user_id(owner_id)
        with self._locked():
            records = [
                _copy_json(item)
                for item in self._read()["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            ]
        return sorted(records, key=lambda item: str(item.get("updated_at", "")), reverse=True)

    def get_draft(self, owner_id: int, draft_id: str) -> dict[str, Any] | None:
        _validate_user_id(owner_id)
        with self._locked():
            record = self._owned_record(self._read()["drafts"], draft_id, owner_id)
            return _copy_json(record) if isinstance(record, dict) else None

    def create_draft(
        self,
        owner_id: int,
        title: str,
        language: str,
        *,
        max_drafts: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        _check_limit(max_drafts, "drafts")
        selected_language = language if language in {"fa", "en-US"} else "fa"
        with self._locked():
            payload = self._read()
            owned_count = sum(
                1
                for item in payload["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_drafts is not None and owned_count >= max_drafts:
                raise RichMessageStudioLimitError("You have reached the draft limit for your plan.")
            now = _now()
            draft = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": normalized_title,
                "language": selected_language,
                "blocks": [],
                "buttons": [],
                "published": [],
                "revision": 1,
                "previewed_revision": 0,
                "previewed_updated_at": None,
                "created_at": now,
                "updated_at": now,
            }
            payload["drafts"].append(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_draft_title(self, owner_id: int, draft_id: str, title: str) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            draft["title"] = normalized_title
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_block(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        block: dict[str, Any],
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        normalized = validate_studio_block(block)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            candidate = list(blocks)
            candidate[block_index] = normalized
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")
            draft["blocks"] = candidate
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def move_block(
        self,
        owner_id: int,
        draft_id: str,
        block_index: int,
        direction: str,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        if direction not in {"up", "down"}:
            raise ValueError("Invalid block movement direction.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            target = block_index - 1 if direction == "up" else block_index + 1
            if 0 <= target < len(blocks):
                blocks[block_index], blocks[target] = blocks[target], blocks[block_index]
                draft["blocks"] = blocks
                _bump_revision(draft)
                self._write(payload)
            return _copy_json(draft)

    def delete_block(self, owner_id: int, draft_id: str, block_index: int) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
            raise ValueError("Invalid message block index.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list) or block_index >= len(blocks):
                raise RichMessageDraftNotFound("Message block not found.")
            del blocks[block_index]
            draft["blocks"] = blocks
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def add_block(self, owner_id: int, draft_id: str, block: dict[str, Any]) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized = validate_studio_block(block)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            blocks = draft.get("blocks")
            if not isinstance(blocks, list):
                raise RichMessageStudioError("Draft block data is invalid.")
            if len(blocks) >= MAX_STUDIO_BLOCKS:
                raise RichMessageStudioLimitError("A draft cannot contain more than 40 blocks.")
            candidate = [*blocks, normalized]
            character_count = sum(
                len(json.dumps(item, ensure_ascii=False)) for item in candidate
            )
            if character_count > MAX_MESSAGE_CHARS:
                raise RichMessageStudioLimitError("The message content exceeds Telegram's limit.")
            draft["blocks"] = candidate
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def add_button(
        self,
        owner_id: int,
        draft_id: str,
        title: str,
        url: str,
        *,
        style: str | None = None,
        max_buttons: int = MAX_STUDIO_BUTTONS,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 64:
            raise ValueError("Button title must contain 1–64 characters.")
        if style not in ALLOWED_BUTTON_STYLES:
            raise ValueError("Unsupported button style.")
        if isinstance(max_buttons, bool) or not isinstance(max_buttons, int) or max_buttons < 1:
            raise ValueError("Invalid button limit.")
        normalized = {"text": title.strip(), "url": validate_studio_url(url), "style": style}
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list):
                raise RichMessageStudioError("Draft button data is invalid.")
            if len(buttons) >= max_buttons:
                raise RichMessageStudioLimitError(
                    "You have reached the button limit for this plan."
                )
            buttons.append(normalized)
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def update_button(
        self,
        owner_id: int,
        draft_id: str,
        button_index: int,
        *,
        title: str | None = None,
        url: str | None = None,
        style: str | None = None,
        update_style: bool = False,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        if title is None and url is None and not update_style:
            raise ValueError("At least one button field must be updated.")
        if title is not None and (not isinstance(title, str) or not 1 <= len(title.strip()) <= 64):
            raise ValueError("Button title must contain 1–64 characters.")
        if update_style and style not in ALLOWED_BUTTON_STYLES:
            raise ValueError("Unsupported button style.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            button = dict(buttons[button_index])
            if title is not None:
                button["text"] = title.strip()
            if url is not None:
                button["url"] = validate_studio_url(url)
            if update_style:
                button["style"] = style
            if (
                not isinstance(button.get("text"), str)
                or not 1 <= len(button["text"]) <= 64
                or button.get("style") not in ALLOWED_BUTTON_STYLES
            ):
                raise RichMessageStudioError("Stored button data is invalid.")
            button["url"] = validate_studio_url(button.get("url"))
            buttons[button_index] = button
            draft["buttons"] = buttons
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def move_button(
        self,
        owner_id: int,
        draft_id: str,
        button_index: int,
        direction: str,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        if direction not in {"up", "down"}:
            raise ValueError("Invalid button movement direction.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            target = button_index - 1 if direction == "up" else button_index + 1
            if 0 <= target < len(buttons):
                buttons[button_index], buttons[target] = buttons[target], buttons[button_index]
                draft["buttons"] = buttons
                _bump_revision(draft)
                self._write(payload)
            return _copy_json(draft)

    def delete_button(self, owner_id: int, draft_id: str, button_index: int) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(button_index, bool) or not isinstance(button_index, int) or button_index < 0:
            raise ValueError("Invalid button index.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            buttons = draft.get("buttons")
            if not isinstance(buttons, list) or button_index >= len(buttons):
                raise RichMessageDraftNotFound("Message button not found.")
            del buttons[button_index]
            draft["buttons"] = buttons
            _bump_revision(draft)
            self._write(payload)
            return _copy_json(draft)

    def delete_draft(self, owner_id: int, draft_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            kept = [
                item
                for item in payload["drafts"]
                if not (item.get("id") == draft_id and item.get("owner_id") == owner_id)
            ]
            changed = len(kept) != len(payload["drafts"])
            if changed:
                payload["drafts"] = kept
                self._write(payload)
            return changed

    def save_template(
        self,
        owner_id: int,
        draft_id: str,
        title: str,
        *,
        max_templates: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        normalized_title = _validate_title(title)
        _check_limit(max_templates, "templates")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            count = sum(
                1
                for item in payload["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_templates is not None and count >= max_templates:
                raise RichMessageStudioLimitError(
                    "You have reached the template limit for your plan."
                )
            template = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": normalized_title,
                "language": draft.get("language", "fa"),
                "blocks": _copy_json(draft.get("blocks", [])),
                "buttons": _copy_json(draft.get("buttons", [])),
                "created_at": _now(),
            }
            payload["templates"].append(template)
            self._write(payload)
            return _copy_json(template)

    def list_templates(self, owner_id: int) -> list[dict[str, Any]]:
        _validate_user_id(owner_id)
        with self._locked():
            records = [
                _copy_json(item)
                for item in self._read()["templates"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            ]
        return sorted(records, key=lambda item: str(item.get("created_at", "")), reverse=True)

    def get_template(self, owner_id: int, template_id: str) -> dict[str, Any] | None:
        _validate_user_id(owner_id)
        with self._locked():
            record = self._owned_record(self._read()["templates"], template_id, owner_id)
            return _copy_json(record) if isinstance(record, dict) else None

    def create_draft_from_template(
        self,
        owner_id: int,
        template_id: str,
        *,
        max_drafts: int | None,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        _check_limit(max_drafts, "drafts")
        with self._locked():
            payload = self._read()
            template = self._owned_record(payload["templates"], template_id, owner_id)
            if template is None:
                raise RichMessageDraftNotFound("Template not found or access denied.")
            count = sum(
                1
                for item in payload["drafts"]
                if isinstance(item, dict) and item.get("owner_id") == owner_id
            )
            if max_drafts is not None and count >= max_drafts:
                raise RichMessageStudioLimitError("You have reached the draft limit for your plan.")
            now = _now()
            draft = {
                "id": uuid4().hex,
                "owner_id": owner_id,
                "title": template["title"],
                "language": template.get("language", "fa"),
                "blocks": _copy_json(template.get("blocks", [])),
                "buttons": _copy_json(template.get("buttons", [])),
                "published": [],
                "revision": 1,
                "previewed_revision": 0,
                "previewed_updated_at": None,
                "created_at": now,
                "updated_at": now,
                "source_template_id": template_id,
            }
            payload["drafts"].append(draft)
            self._write(payload)
            return _copy_json(draft)

    def delete_template(self, owner_id: int, template_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            kept = [
                item
                for item in payload["templates"]
                if not (item.get("id") == template_id and item.get("owner_id") == owner_id)
            ]
            changed = len(kept) != len(payload["templates"])
            if changed:
                payload["templates"] = kept
                self._write(payload)
            return changed

    def mark_previewed(
        self,
        owner_id: int,
        draft_id: str,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Record a preview only when the stored revision matches the rendered snapshot."""
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            revision = draft.get("revision")
            updated_at = draft.get("updated_at")
            if expected_revision is not None and revision != expected_revision:
                raise RichMessageStudioError(
                    "The draft changed while its preview was being generated. Preview it again."
                )
            if (
                isinstance(revision, bool)
                or not isinstance(revision, int)
                or revision < 1
                or not isinstance(updated_at, str)
                or not updated_at
            ):
                raise RichMessageStudioError("Draft revision data is invalid.")
            draft["previewed_revision"] = revision
            draft["previewed_updated_at"] = updated_at
            draft["last_previewed_at"] = _now()
            self._write(payload)
            return _copy_json(draft)

    def has_current_preview(self, owner_id: int, draft_id: str) -> bool:
        _validate_user_id(owner_id)
        with self._locked():
            draft = self._owned_record(self._read()["drafts"], draft_id, owner_id)
            if draft is None:
                return False
            revision = draft.get("revision")
            previewed_revision = draft.get("previewed_revision")
            return (
                isinstance(revision, int)
                and not isinstance(revision, bool)
                and isinstance(previewed_revision, int)
                and not isinstance(previewed_revision, bool)
                and revision >= 1
                and previewed_revision == revision
            )

    def mark_published(
        self,
        owner_id: int,
        draft_id: str,
        *,
        chat_id: int,
        message_id: int,
    ) -> dict[str, Any]:
        _validate_user_id(owner_id)
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id >= 0:
            raise ValueError("A negative Telegram channel ID is required.")
        if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
            raise ValueError("A positive Telegram message ID is required.")
        with self._locked():
            payload = self._read()
            draft = self._owned_record(payload["drafts"], draft_id, owner_id)
            if draft is None:
                raise RichMessageDraftNotFound("Draft not found or access denied.")
            published = draft.setdefault("published", [])
            if not isinstance(published, list):
                raise RichMessageStudioError("Draft publication history is invalid.")
            published.append({"chat_id": chat_id, "message_id": message_id, "published_at": _now()})
            draft["published"] = published[-50:]
            draft["updated_at"] = _now()
            self._write(payload)
            return _copy_json(draft)

    def delete_user_data(self, owner_id: int) -> tuple[int, int]:
        """Delete one inactive user's drafts and templates after backup."""
        _validate_user_id(owner_id)
        with self._locked():
            payload = self._read()
            old_drafts = len(payload["drafts"])
            old_templates = len(payload["templates"])
            payload["drafts"] = [
                item for item in payload["drafts"] if item.get("owner_id") != owner_id
            ]
            payload["templates"] = [
                item for item in payload["templates"] if item.get("owner_id") != owner_id
            ]
            removed_drafts = old_drafts - len(payload["drafts"])
            removed_templates = old_templates - len(payload["templates"])
            if removed_drafts or removed_templates:
                self._write(payload)
            return removed_drafts, removed_templates


def build_studio_message(draft: dict[str, Any]) -> InputRichMessage:
    """Compile a validated draft to Telegram's native Rich Message HTML format."""
    if not isinstance(draft, dict):
        raise TypeError("Draft must be an object.")
    title = html.escape(_validate_title(draft.get("title", "")))
    language = draft.get("language", "fa")
    blocks = draft.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Add at least one content block before previewing or publishing.")

    parts = [f"<h2>{title}</h2>"]
    for raw_block in blocks:
        block = validate_studio_block(raw_block)
        kind = block["type"]
        text = html.escape(block.get("text", ""))
        if kind == "paragraph":
            parts.append(f"<p>{text}</p>")
        elif kind == "heading":
            parts.append(f"<h3>{text}</h3>")
        elif kind == "quote":
            parts.append(f"<blockquote><p>{text}</p></blockquote>")
        elif kind == "code":
            parts.append(f"<pre><code>{text}</code></pre>")
        elif kind == "divider":
            parts.append("<hr/>")
        elif kind == "link":
            url = html.escape(block["url"], quote=True)
            parts.append(f'<p><a href="{url}">{text}</a></p>')

    content = "".join(parts)
    if len(content) > MAX_MESSAGE_CHARS:
        raise RichMessageStudioLimitError("The compiled message exceeds Telegram's text limit.")
    return InputRichMessage(html=content, is_rtl=(language == "fa"))


def build_studio_reply_markup(draft: dict[str, Any]) -> InlineKeyboardMarkup | None:
    buttons = draft.get("buttons", [])
    if not isinstance(buttons, list) or not buttons:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for button in buttons:
        if not isinstance(button, dict):
            raise ValueError("Invalid saved button.")
        title = button.get("text")
        style = button.get("style", "primary")
        url = validate_studio_url(button.get("url"))
        if not isinstance(title, str) or not 1 <= len(title) <= 64:
            raise ValueError("Invalid saved button title.")
        if style not in ALLOWED_BUTTON_STYLES:
            raise ValueError("Invalid saved button style.")
        rows.append([InlineKeyboardButton(text=title, url=url, style=style)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
