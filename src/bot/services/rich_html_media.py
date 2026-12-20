from __future__ import annotations

from typing import Any

from aiogram.types import InputMediaPhoto, InputMediaVideo

MAX_RICH_HTML_ATTACHMENTS = 10

SUPPORTED_MEDIA_FIELDS = (
    "photo",
    "video",
    "animation",
    "audio",
    "voice",
    "document",
)

ALBUM_MEDIA_FIELDS = {"photo", "video"}


def extract_rich_html_media(message: Any) -> dict[str, Any] | None:
    """Extract one uploaded Telegram media reference from a Message-like object."""
    for kind in SUPPORTED_MEDIA_FIELDS:
        value = getattr(message, kind, None)

        if value is None:
            continue

        if kind == "photo":
            if not isinstance(value, (list, tuple)) or not value:
                continue
            value = value[-1]

        file_id = getattr(value, "file_id", None)

        if not isinstance(file_id, str) or not file_id.strip():
            continue

        item: dict[str, Any] = {
            "kind": kind,
            "file_id": file_id.strip(),
        }

        caption = getattr(message, "caption", None)

        if isinstance(caption, str) and caption.strip():
            item["caption"] = caption.strip()

        if kind in {"photo", "video", "animation"}:
            item["has_spoiler"] = (
                getattr(message, "has_media_spoiler", False) is True
            )

        if kind == "audio":
            for field in ("title", "performer"):
                field_value = getattr(value, field, None)

                if isinstance(field_value, str) and field_value.strip():
                    item[field] = field_value.strip()

        return item

    return None


def _build_album_item(item: dict[str, Any]) -> Any:
    """Build a Telegram InputMedia object for photo/video albums."""
    kind = item["kind"]

    kwargs: dict[str, Any] = {
        "media": item["file_id"],
    }

    caption = item.get("caption")

    if isinstance(caption, str) and caption.strip():
        kwargs["caption"] = caption.strip()

    if item.get("has_spoiler") is True:
        kwargs["has_spoiler"] = True

    if kind == "photo":
        return InputMediaPhoto(**kwargs)

    if kind == "video":
        return InputMediaVideo(**kwargs)

    raise ValueError(f"Unsupported album media type: {kind}")


def _validate_attachments(attachments: Any) -> list[dict[str, Any]]:
    if not isinstance(attachments, list):
        raise ValueError("Media attachments must be provided as a list.")

    if len(attachments) > MAX_RICH_HTML_ATTACHMENTS:
        raise ValueError(
            f"A rich HTML post supports at most "
            f"{MAX_RICH_HTML_ATTACHMENTS} attachments."
        )

    methods = {
        "photo": ("send_photo", "photo"),
        "video": ("send_video", "video"),
        "animation": ("send_animation", "animation"),
        "audio": ("send_audio", "audio"),
        "voice": ("send_voice", "voice"),
        "document": ("send_document", "document"),
    }

    prepared: list[dict[str, Any]] = []

    for item in attachments:
        if not isinstance(item, dict):
            raise ValueError("Invalid rich HTML media attachment.")

        kind = item.get("kind")
        file_id = item.get("file_id")

        if kind not in methods:
            raise ValueError(
                "Unsupported or invalid rich HTML media attachment."
            )

        if not isinstance(file_id, str) or not file_id.strip():
            raise ValueError(
                "Unsupported or invalid rich HTML media attachment."
            )

        prepared.append({
            **item,
            "kind": kind,
            "file_id": file_id.strip(),
        })

    return prepared


async def _send_single_media(
    bot: Any,
    chat_id: int,
    item: dict[str, Any],
) -> Any:
    kind = item["kind"]

    methods = {
        "photo": ("send_photo", "photo"),
        "video": ("send_video", "video"),
        "animation": ("send_animation", "animation"),
        "audio": ("send_audio", "audio"),
        "voice": ("send_voice", "voice"),
        "document": ("send_document", "document"),
    }

    method_name, argument_name = methods[kind]
    method = getattr(bot, method_name, None)

    if method is None:
        raise ValueError(
            f"Telegram sender does not support {method_name}."
        )

    kwargs: dict[str, Any] = {
        "chat_id": chat_id,
        argument_name: item["file_id"],
    }

    caption = item.get("caption")

    if isinstance(caption, str) and caption.strip():
        kwargs["caption"] = caption.strip()

    if kind in {"photo", "video", "animation"}:
        kwargs["has_spoiler"] = item.get("has_spoiler", False) is True

    if kind == "audio":
        for field in ("title", "performer"):
            value = item.get(field)

            if isinstance(value, str) and value.strip():
                kwargs[field] = value.strip()

    return await method(**kwargs)


async def send_rich_html_media(
    bot: Any,
    chat_id: int,
    attachments: list[dict[str, Any]],
    *,
    return_all: bool = False,
) -> Any:
    """
    Publish rich HTML attachments.

    Consecutive photos/videos are grouped into Telegram media albums.
    Other media types are sent individually.
    All returned Telegram messages are preserved in sending order.
    """
    prepared = _validate_attachments(attachments)

    sent_messages: list[Any] = []
    index = 0

    while index < len(prepared):
        item = prepared[index]

        if item["kind"] in ALBUM_MEDIA_FIELDS:
            album_items = []

            while (
                index < len(prepared)
                and prepared[index]["kind"] in ALBUM_MEDIA_FIELDS
            ):
                album_items.append(prepared[index])
                index += 1

            if len(album_items) >= 2:
                send_media_group = getattr(
                    bot,
                    "send_media_group",
                    None,
                )

                if send_media_group is None:
                    raise ValueError(
                        "Telegram sender does not support send_media_group."
                    )

                media = [
                    _build_album_item(album_item)
                    for album_item in album_items
                ]

                messages = await send_media_group(
                    chat_id=chat_id,
                    media=media,
                )

                if not isinstance(messages, (list, tuple)):
                    raise ValueError(
                        "Telegram returned an invalid media group response."
                    )

                sent_messages.extend(messages)

            else:
                sent_messages.append(
                    await _send_single_media(
                        bot,
                        chat_id,
                        album_items[0],
                    )
                )

            continue

        sent_messages.append(
            await _send_single_media(
                bot,
                chat_id,
                item,
            )
        )

        index += 1

    if return_all:
        return sent_messages

    return sent_messages[0] if sent_messages else None
