from __future__ import annotations

import html
import json
import logging
import os
from contextlib import suppress
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import urlsplit

DEFAULT_ATTACHMENTS_FILE = Path("data/rich_message_media_attachments.json")
MAX_TELEGRAM_ALBUM_ITEMS = 10
MAX_CAPTION_CHARS = 1024
_ALLOWED_KINDS = frozenset({"photo", "video", "document"})
logger = logging.getLogger(__name__)
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class RichMediaError(ValueError):
    """Base exception for attaching media to Rich Message drafts."""


class RichMediaLimitError(RichMediaError):
    """The active media or Telegram limit would be exceeded."""


class RichMediaAttachmentStore:
    """Owner-scoped sidecar storage; existing Rich Message draft JSON stays untouched."""

    def __init__(self, path: str | Path = DEFAULT_ATTACHMENTS_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "drafts": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RichMediaError("Unable to read media attachment storage.") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("drafts"), dict)
        ):
            raise RichMediaError("Media attachment storage has an invalid format.")
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError as exc:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise RichMediaError("Unable to save media attachment storage.") from exc

    @staticmethod
    def _key(owner_id: int, draft_id: str) -> str:
        if isinstance(owner_id, bool) or not isinstance(owner_id, int) or owner_id <= 0:
            raise ValueError("A positive owner ID is required.")
        if not isinstance(draft_id, str) or not draft_id or len(draft_id) > 80:
            raise ValueError("A valid draft ID is required.")
        return f"{owner_id}:{draft_id}"

    @staticmethod
    def _normalize_asset(asset: dict[str, Any]) -> dict[str, str]:
        if not isinstance(asset, dict):
            raise TypeError("Media asset must be an object.")
        asset_id = asset.get("id")
        kind = asset.get("kind")
        file_id = asset.get("file_id")
        if not isinstance(asset_id, str) or not 1 <= len(asset_id) <= 64:
            raise ValueError("Invalid media asset ID.")
        if kind not in _ALLOWED_KINDS:
            raise ValueError("Unsupported media kind.")
        if not isinstance(file_id, str) or not file_id.strip() or len(file_id) > 2048:
            raise ValueError("Invalid Telegram file ID.")
        result = {"asset_id": asset_id, "kind": kind, "file_id": file_id.strip()}
        file_unique_id = asset.get("file_unique_id")
        if isinstance(file_unique_id, str) and file_unique_id:
            result["file_unique_id"] = file_unique_id[:256]
        return result

    def list_for_draft(self, owner_id: int, draft_id: str) -> list[dict[str, str]]:
        key = self._key(owner_id, draft_id)
        with self._lock:
            value = self._read()["drafts"].get(key, [])
            if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                raise RichMediaError("Draft media attachment data is invalid.")
            return [dict(item) for item in value]

    def attach(
        self,
        owner_id: int,
        draft_id: str,
        asset: dict[str, Any],
        *,
        limit: int,
    ) -> list[dict[str, str]]:
        key = self._key(owner_id, draft_id)
        normalized = self._normalize_asset(asset)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Media attachment limit must be between 1 and 50.")
        with self._lock:
            payload = self._read()
            current = payload["drafts"].get(key, [])
            if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
                raise RichMediaError("Draft media attachment data is invalid.")
            if any(item.get("asset_id") == normalized["asset_id"] for item in current):
                return [dict(item) for item in current]
            if len(current) >= min(limit, MAX_TELEGRAM_ALBUM_ITEMS):
                maximum = min(limit, MAX_TELEGRAM_ALBUM_ITEMS)
                raise RichMediaLimitError(
                    f"A draft can contain at most {maximum} media assets."
                )
            updated = [*current, normalized]
            payload["drafts"][key] = updated
            self._write(payload)
            return [dict(item) for item in updated]

    def remove(self, owner_id: int, draft_id: str, index: int) -> list[dict[str, str]]:
        key = self._key(owner_id, draft_id)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("Invalid media attachment position.")
        with self._lock:
            payload = self._read()
            current = payload["drafts"].get(key, [])
            if not isinstance(current, list) or index >= len(current):
                raise IndexError("Media attachment not found.")
            updated = list(current)
            del updated[index]
            if updated:
                payload["drafts"][key] = updated
            else:
                payload["drafts"].pop(key, None)
            self._write(payload)
            return [dict(item) for item in updated]

    def delete_draft(self, owner_id: int, draft_id: str) -> bool:
        key = self._key(owner_id, draft_id)
        with self._lock:
            payload = self._read()
            removed = payload["drafts"].pop(key, None) is not None
            if removed:
                self._write(payload)
            return removed


def validate_media_collection(attachments: list[dict[str, Any]]) -> None:
    if not isinstance(attachments, list) or not attachments:
        raise ValueError("At least one media item is required.")
    if len(attachments) > MAX_TELEGRAM_ALBUM_ITEMS:
        raise RichMediaLimitError("Telegram allows at most 10 items in one media album.")
    if any(not isinstance(item, dict) for item in attachments):
        raise ValueError("Invalid media attachment record.")
    kinds = {item.get("kind") for item in attachments}
    if len(kinds) != 1 and "document" in kinds:
        raise RichMediaLimitError(
            "Telegram albums cannot mix documents with photos or videos. "
            "Keep one media type per draft."
        )
    if not kinds.issubset(_ALLOWED_KINDS):
        raise ValueError("Unsupported media type in draft attachments.")


def effective_media_limit(owner_id: int) -> int:
    from bot.features.media_studio import _allowed, _settings
    from bot.services.plan_service import get_feature_limit

    if not _allowed(owner_id):
        raise RichMediaLimitError("Media Studio is not enabled for the active plan.")
    configured = _settings()["max_media_per_message"]
    plan_limit = get_feature_limit(owner_id, "media_per_message")
    if plan_limit is not None:
        configured = min(configured, plan_limit)
    effective = min(configured, MAX_TELEGRAM_ALBUM_ITEMS)
    if effective < 1:
        raise RichMediaLimitError("The active plan does not allow media attachments.")
    return effective


def count_draft_media(owner_id: int, draft_id: str) -> int:
    try:
        return len(RichMediaAttachmentStore().list_for_draft(owner_id, draft_id))
    except RichMediaError:
        logger.exception("Unable to read media attachments for draft %s.", draft_id)
        return 0


def build_media_caption(draft: dict[str, Any]) -> str:
    """Compile draft blocks to Telegram's supported HTML caption subset."""
    if not isinstance(draft, dict):
        raise TypeError("Draft must be an object.")
    title = draft.get("title", "")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Draft title is missing.")
    parts = [f"<b>{html.escape(title.strip())}</b>"]
    blocks = draft.get("blocks", [])
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Add at least one content block before previewing or publishing.")
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("Draft contains an invalid content block.")
        kind = block.get("type")
        text = block.get("text", "")
        if kind == "divider":
            parts.append("────────────")
            continue
        if not isinstance(text, str):
            raise ValueError("Draft block text is invalid.")
        safe = html.escape(text.strip())
        if kind == "paragraph":
            parts.append(safe)
        elif kind == "heading":
            parts.append(f"<b>{safe}</b>")
        elif kind == "quote":
            parts.append(f"<blockquote>{safe}</blockquote>")
        elif kind == "code":
            parts.append(f"<pre><code>{safe}</code></pre>")
        elif kind == "link":
            url = block.get("url")
            if not isinstance(url, str):
                raise ValueError("Draft link URL is invalid.")
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https", "tg"} or not parsed.netloc:
                raise ValueError("Draft link URL is not supported in a media caption.")
            parts.append(f'<a href="{html.escape(url, quote=True)}">{safe}</a>')
        else:
            raise ValueError(f"Unsupported draft block type: {kind!r}.")
    caption = "\n\n".join(part for part in parts if part)
    if len(caption) > MAX_CAPTION_CHARS:
        raise RichMediaLimitError(
            "Telegram captions are limited to 1024 characters. "
            "Shorten this draft or publish it without media."
        )
    return caption


async def send_draft_media(
    bot: Any,
    chat_id: int,
    owner_id: int,
    draft: dict[str, Any],
    reply_markup: Any = None,
) -> Any | None:
    """Send one media item or a Telegram album; return its first message.

    Returns None when the draft has no media so the caller can use Rich Messages.
    """
    from aiogram.types import InputMediaDocument, InputMediaPhoto, InputMediaVideo

    draft_id = draft.get("id")
    if not isinstance(draft_id, str):
        raise ValueError("Draft ID is missing.")
    attachments = RichMediaAttachmentStore().list_for_draft(owner_id, draft_id)
    if not attachments:
        return None
    limit = effective_media_limit(owner_id)
    if len(attachments) > limit:
        raise RichMediaLimitError(
            f"This draft exceeds the current plan media limit ({limit})."
        )
    validate_media_collection(attachments)
    caption = build_media_caption(draft)
    if len(attachments) == 1:
        item = attachments[0]
        kwargs = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": "HTML",
            "reply_markup": reply_markup,
        }
        if item["kind"] == "photo":
            return await bot.send_photo(photo=item["file_id"], **kwargs)
        if item["kind"] == "video":
            return await bot.send_video(video=item["file_id"], **kwargs)
        if item["kind"] == "document":
            return await bot.send_document(document=item["file_id"], **kwargs)
        raise ValueError("Unsupported attached media type.")

    media: list[Any] = []
    for index, item in enumerate(attachments):
        caption_value = caption if index == 0 else None
        parse_mode = "HTML" if caption_value else None
        if item["kind"] == "photo":
            media.append(
                InputMediaPhoto(
                    media=item["file_id"], caption=caption_value, parse_mode=parse_mode
                )
            )
        elif item["kind"] == "video":
            media.append(
                InputMediaVideo(
                    media=item["file_id"], caption=caption_value, parse_mode=parse_mode
                )
            )
        elif item["kind"] == "document":
            media.append(
                InputMediaDocument(
                    media=item["file_id"], caption=caption_value, parse_mode=parse_mode
                )
            )
        else:
            raise ValueError("Unsupported attached media type.")
    sent = await bot.send_media_group(chat_id=chat_id, media=media)
    if not isinstance(sent, list) or not sent:
        raise RichMediaError("Telegram did not return the media album messages.")
    first = sent[0]
    if reply_markup is not None:
        await bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=first.message_id,
            reply_markup=reply_markup,
        )
    return first
