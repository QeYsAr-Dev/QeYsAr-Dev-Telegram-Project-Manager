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
_ALLOWED_KINDS = frozenset({"photo", "video", "animation", "audio", "voice", "document"})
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
    def _normalize_asset(asset: dict[str, Any]) -> dict[str, Any]:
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

        # Legacy document uploads intentionally ignore their incoming Telegram caption.
        if kind != "document":
            caption = asset.get("caption", "") or ""
            credit = asset.get("credit", "") or ""
            if not isinstance(caption, str) or len(caption.strip()) > MAX_CAPTION_CHARS:
                raise ValueError("Media caption cannot exceed 1024 characters.")
            if not isinstance(credit, str) or len(credit.strip()) > 120:
                raise ValueError("Media credit cannot exceed 120 characters.")
            if caption.strip():
                result["caption"] = caption.strip()
            if credit.strip():
                result["credit"] = credit.strip()

        title = asset.get("title", "") or ""
        performer = asset.get("performer", "") or ""
        if kind == "audio":
            if not isinstance(title, str) or len(title.strip()) > 64:
                raise ValueError("Audio title cannot exceed 64 characters.")
            if not isinstance(performer, str) or len(performer.strip()) > 64:
                raise ValueError("Audio performer cannot exceed 64 characters.")
            if title.strip():
                result["title"] = title.strip()
            if performer.strip():
                result["performer"] = performer.strip()
        elif title or performer:
            raise ValueError(
                "Title and performer metadata are only valid for audio files."
            )

        has_spoiler = asset.get("has_spoiler", False)
        if not isinstance(has_spoiler, bool):
            raise TypeError("Media spoiler setting must be a boolean.")
        if kind in {"photo", "video", "animation"}:
            if has_spoiler:
                result["has_spoiler"] = True
        elif has_spoiler:
            raise ValueError("Spoiler settings require photo, video or animation media.")
        return result

    def list_for_draft(self, owner_id: int, draft_id: str) -> list[dict[str, Any]]:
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
    ) -> list[dict[str, Any]]:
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

    def update_media_metadata(
        self,
        owner_id: int,
        draft_id: str,
        index: int,
        *,
        caption: str | None = None,
        credit: str | None = None,
        has_spoiler: bool | None = None,
        title: str | None = None,
        performer: str | None = None,
    ) -> list[dict[str, Any]]:
        """Update metadata for photo, video, animation, audio, voice or document media."""
        key = self._key(owner_id, draft_id)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("Invalid media attachment position.")
        if caption is not None:
            if not isinstance(caption, str) or len(caption.strip()) > MAX_CAPTION_CHARS:
                raise ValueError("Media caption cannot exceed 1024 characters.")
            caption = caption.strip()
        if credit is not None:
            if not isinstance(credit, str) or len(credit.strip()) > 120:
                raise ValueError("Media credit cannot exceed 120 characters.")
            credit = credit.strip()
        if title is not None:
            if not isinstance(title, str) or len(title.strip()) > 64:
                raise ValueError("Audio title cannot exceed 64 characters.")
            title = title.strip()
        if performer is not None:
            if not isinstance(performer, str) or len(performer.strip()) > 64:
                raise ValueError("Audio performer cannot exceed 64 characters.")
            performer = performer.strip()
        if has_spoiler is not None and not isinstance(has_spoiler, bool):
            raise TypeError("Media spoiler setting must be a boolean.")
        if all(
            value is None
            for value in (caption, credit, has_spoiler, title, performer)
        ):
            raise ValueError("At least one media setting must be changed.")

        with self._lock:
            payload = self._read()
            current = payload["drafts"].get(key, [])
            if not isinstance(current, list) or index >= len(current):
                raise IndexError("Media attachment not found.")
            updated = [dict(item) for item in current]
            item = updated[index]
            kind = item.get("kind")
            if kind not in _ALLOWED_KINDS:
                raise ValueError("Unsupported media attachment type.")
            if has_spoiler is not None and kind not in {"photo", "video", "animation"}:
                raise ValueError("Spoiler settings require photo, video or animation media.")
            if (caption is not None or credit is not None) and kind == "document":
                raise ValueError(
                    "Document upload captions remain unchanged for compatibility."
                )
            if (title is not None or performer is not None) and kind != "audio":
                raise ValueError("Title and performer settings require an audio attachment.")

            for field, value in (
                ("caption", caption),
                ("credit", credit),
                ("title", title),
                ("performer", performer),
            ):
                if value is not None:
                    if value:
                        item[field] = value
                    else:
                        item.pop(field, None)
            if has_spoiler is not None:
                if has_spoiler:
                    item["has_spoiler"] = True
                else:
                    item.pop("has_spoiler", None)
            payload["drafts"][key] = updated
            self._write(payload)
            return [dict(item) for item in updated]

    def update_photo_metadata(
        self,
        owner_id: int,
        draft_id: str,
        index: int,
        *,
        caption: str | None = None,
        credit: str | None = None,
        has_spoiler: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Backward-compatible photo-only metadata update API."""
        current = self.list_for_draft(owner_id, draft_id)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("Invalid media attachment position.")
        if index >= len(current):
            raise IndexError("Media attachment not found.")
        if current[index].get("kind") != "photo":
            raise ValueError("Photo settings can only be applied to photo attachments.")
        return self.update_media_metadata(
            owner_id,
            draft_id,
            index,
            caption=caption,
            credit=credit,
            has_spoiler=has_spoiler,
        )

    def remove(self, owner_id: int, draft_id: str, index: int) -> list[dict[str, Any]]:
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
    """Validate media groups against Telegram's album type restrictions."""
    if not isinstance(attachments, list) or not attachments:
        raise ValueError("At least one media item is required.")
    if len(attachments) > MAX_TELEGRAM_ALBUM_ITEMS:
        raise RichMediaLimitError(
            "Telegram allows at most 10 items in one media album."
        )
    if any(not isinstance(item, dict) for item in attachments):
        raise ValueError("Invalid media attachment record.")
    kinds = {item.get("kind") for item in attachments}
    if not kinds.issubset(_ALLOWED_KINDS):
        raise ValueError("Unsupported media type in draft attachments.")
    if len(kinds) > 1 and ("document" in kinds or "audio" in kinds):
        raise RichMediaLimitError(
            "Telegram audio and document albums cannot be mixed with other media types."
        )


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


def build_media_item_caption(
    draft_caption: str,
    attachment: dict[str, Any],
    *,
    include_draft_caption: bool,
) -> str:
    """Combine the draft caption with one media caption and optional credit."""
    if not isinstance(attachment, dict):
        raise TypeError("Media attachment must be an object.")
    parts: list[str] = []
    if include_draft_caption and draft_caption:
        parts.append(draft_caption)
    item_caption = attachment.get("caption", "")
    credit = attachment.get("credit", "")
    if not isinstance(item_caption, str) or not isinstance(credit, str):
        raise ValueError("Media caption metadata is invalid.")
    if item_caption.strip():
        parts.append(html.escape(item_caption.strip()))
    if credit.strip():
        parts.append(f"<i>— {html.escape(credit.strip())}</i>")
    combined = "\n\n".join(parts)
    if len(combined) > MAX_CAPTION_CHARS:
        raise RichMediaLimitError(
            "The combined draft and media caption cannot exceed 1024 characters."
        )
    return combined


def build_photo_caption(
    draft_caption: str,
    attachment: dict[str, Any],
    *,
    include_draft_caption: bool,
) -> str:
    """Backward-compatible caption builder for photo attachments."""
    return build_media_item_caption(
        draft_caption,
        attachment,
        include_draft_caption=include_draft_caption,
    )


async def send_draft_media(
    bot: Any,
    chat_id: int,
    owner_id: int,
    draft: dict[str, Any],
    reply_markup: Any = None,
) -> Any | None:
    """Send supported media types while preserving order and per-item metadata."""
    from aiogram.types import (
        InputMediaAudio,
        InputMediaDocument,
        InputMediaPhoto,
        InputMediaVideo,
    )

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

    async def send_one(item: dict[str, Any], index: int) -> Any:
        kind = item["kind"]
        if kind == "document":
            caption_value = caption if index == 0 else ""
        else:
            caption_value = build_media_item_caption(
                caption, item, include_draft_caption=index == 0
            )
        kwargs: dict[str, Any] = {
            "chat_id": chat_id,
            "caption": caption_value or None,
            "parse_mode": "HTML" if caption_value else None,
        }
        if index == 0 and reply_markup is not None:
            kwargs["reply_markup"] = reply_markup
        if kind == "photo":
            kwargs["has_spoiler"] = item.get("has_spoiler", False) is True
            return await bot.send_photo(photo=item["file_id"], **kwargs)
        if kind == "video":
            kwargs["has_spoiler"] = item.get("has_spoiler", False) is True
            return await bot.send_video(video=item["file_id"], **kwargs)
        if kind == "animation":
            kwargs["has_spoiler"] = item.get("has_spoiler", False) is True
            return await bot.send_animation(animation=item["file_id"], **kwargs)
        if kind == "audio":
            if item.get("title"):
                kwargs["title"] = item["title"]
            if item.get("performer"):
                kwargs["performer"] = item["performer"]
            return await bot.send_audio(audio=item["file_id"], **kwargs)
        if kind == "voice":
            return await bot.send_voice(voice=item["file_id"], **kwargs)
        if kind == "document":
            return await bot.send_document(document=item["file_id"], **kwargs)
        raise ValueError("Unsupported attached media type.")

    kinds = {item["kind"] for item in attachments}
    sequential = (
        len(attachments) == 1
        or "animation" in kinds
        or "voice" in kinds
        or ("audio" in kinds and len(kinds) > 1)
    )
    if sequential:
        first = None
        for index, item in enumerate(attachments):
            sent = await send_one(item, index)
            if first is None:
                first = sent
        return first

    media: list[Any] = []
    for index, item in enumerate(attachments):
        kind = item["kind"]
        if kind == "document":
            caption_value = caption if index == 0 else ""
        else:
            caption_value = build_media_item_caption(
                caption, item, include_draft_caption=index == 0
            )
        parse_mode = "HTML" if caption_value else None
        common = {
            "media": item["file_id"],
            "caption": caption_value or None,
            "parse_mode": parse_mode,
        }
        if kind == "photo":
            media.append(
                InputMediaPhoto(
                    **common,
                    has_spoiler=item.get("has_spoiler", False) is True,
                )
            )
        elif kind == "video":
            media.append(
                InputMediaVideo(
                    **common,
                    has_spoiler=item.get("has_spoiler", False) is True,
                )
            )
        elif kind == "audio":
            media.append(
                InputMediaAudio(
                    **common,
                    title=item.get("title"),
                    performer=item.get("performer"),
                )
            )
        elif kind == "document":
            media.append(InputMediaDocument(**common))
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
