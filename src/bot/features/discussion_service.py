from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bot.features.storage import FeatureStorageError, read_json, update_json

DEFAULT_DISCUSSION_FILE = Path("data/discussion_channels.json")
_USERNAME = re.compile(r"^[A-Za-z0-9_]{5,32}$")
_ALLOWED_SCHEMES = {"http", "https", "tg"}


class DiscussionError(ValueError):
    """Invalid discussion registration or mapping."""


def _positive_id(value: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DiscussionError(f"{label} must be a positive integer.")


def _chat_id(value: int, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value >= 0:
        raise DiscussionError(f"{label} must be a Telegram channel/group ID.")


def _username(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise DiscussionError("Telegram username must be text.")
    normalized = value.removeprefix("@").strip()
    if not _USERNAME.fullmatch(normalized):
        raise DiscussionError("Telegram username is invalid.")
    return normalized


def _post_key(channel_id: int, message_id: int) -> str:
    _chat_id(channel_id, "Channel ID")
    if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
        raise DiscussionError("Channel post ID must be positive.")
    return f"{channel_id}:{message_id}"


def _read_payload(path: Path) -> dict[str, Any]:
    payload = read_json(
        path,
        {"version": 1, "channels": {}, "forwards": {}, "managed_posts": {}},
    )
    if (
        not isinstance(payload, dict)
        or payload.get("version") != 1
        or not isinstance(payload.get("channels"), dict)
        or not isinstance(payload.get("forwards"), dict)
        or not isinstance(payload.get("managed_posts"), dict)
    ):
        raise FeatureStorageError("Discussion data is invalid; existing data was not changed.")
    return payload


class DiscussionStore:
    """Persist channel discussion links and auto-forward mappings without altering projects."""

    def __init__(self, path: str | Path = DEFAULT_DISCUSSION_FILE) -> None:
        self.path = Path(path)

    def register_channel(
        self,
        *,
        channel_id: int,
        discussion_group_id: int,
        owner_id: int,
        registered_by_user_id: int,
        channel_title: str,
        channel_username: str | None,
        discussion_group_title: str,
        discussion_group_username: str | None,
    ) -> dict[str, Any]:
        _chat_id(channel_id, "Channel ID")
        _chat_id(discussion_group_id, "Discussion group ID")
        if channel_id == discussion_group_id:
            raise DiscussionError("Channel and discussion group must be different chats.")
        _positive_id(owner_id, "Owner ID")
        _positive_id(registered_by_user_id, "Registering user ID")
        if not isinstance(channel_title, str) or not channel_title.strip():
            raise DiscussionError("Channel title is required.")
        if not isinstance(discussion_group_title, str) or not discussion_group_title.strip():
            raise DiscussionError("Discussion group title is required.")
        record = {
            "channel_id": channel_id,
            "channel_title": channel_title.strip()[:160],
            "channel_username": _username(channel_username),
            "discussion_group_id": discussion_group_id,
            "discussion_group_title": discussion_group_title.strip()[:160],
            "discussion_group_username": _username(discussion_group_username),
            "owner_id": owner_id,
            "registered_by_user_id": registered_by_user_id,
            "created_at": datetime.now(UTC).isoformat(),
        }

        def update(payload: Any) -> dict[str, Any]:
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise FeatureStorageError("Discussion data has an unsupported format.")
            channels = payload.setdefault("channels", {})
            if not isinstance(channels, dict):
                raise FeatureStorageError("Discussion channel registry is invalid.")
            previous = channels.get(str(channel_id))
            if isinstance(previous, dict):
                record["created_at"] = previous.get("created_at", record["created_at"])
            record["updated_at"] = datetime.now(UTC).isoformat()
            channels[str(channel_id)] = record
            return payload

        update_json(
            self.path,
            {"version": 1, "channels": {}, "forwards": {}, "managed_posts": {}},
            update,
        )
        return dict(record)

    def get_channel(self, channel_id: int) -> dict[str, Any] | None:
        _chat_id(channel_id, "Channel ID")
        record = _read_payload(self.path)["channels"].get(str(channel_id))
        return dict(record) if isinstance(record, dict) else None

    def list_for_user(self, user_id: int) -> list[dict[str, Any]]:
        _positive_id(user_id, "User ID")
        records = [
            dict(item)
            for item in _read_payload(self.path)["channels"].values()
            if isinstance(item, dict)
            and user_id in (item.get("owner_id"), item.get("registered_by_user_id"))
        ]
        return sorted(records, key=lambda item: str(item.get("channel_title", "")).casefold())

    def remove_channel(self, channel_id: int, actor_user_id: int) -> bool:
        _chat_id(channel_id, "Channel ID")
        _positive_id(actor_user_id, "User ID")
        removed = {"value": False}

        def update(payload: Any) -> dict[str, Any]:
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise FeatureStorageError("Discussion data has an unsupported format.")
            channels = payload.setdefault("channels", {})
            record = channels.get(str(channel_id)) if isinstance(channels, dict) else None
            if not isinstance(record, dict):
                return payload
            if actor_user_id not in (record.get("owner_id"), record.get("registered_by_user_id")):
                return payload
            del channels[str(channel_id)]
            removed["value"] = True
            forwards = payload.setdefault("forwards", {})
            managed = payload.setdefault("managed_posts", {})
            prefix = f"{channel_id}:"
            for key in list(forwards):
                if key.startswith(prefix):
                    del forwards[key]
            for key in list(managed):
                if key.startswith(prefix):
                    del managed[key]
            return payload

        update_json(
            self.path,
            {"version": 1, "channels": {}, "forwards": {}, "managed_posts": {}},
            update,
        )
        return removed["value"]

    def record_automatic_forward(
        self,
        *,
        channel_id: int,
        channel_message_id: int,
        discussion_group_id: int,
        discussion_message_id: int,
    ) -> bool:
        key = _post_key(channel_id, channel_message_id)
        _chat_id(discussion_group_id, "Discussion group ID")
        if (
            isinstance(discussion_message_id, bool)
            or not isinstance(discussion_message_id, int)
            or discussion_message_id <= 0
        ):
            raise DiscussionError("Discussion message ID must be positive.")
        matched = {"value": False}

        def update(payload: Any) -> dict[str, Any]:
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise FeatureStorageError("Discussion data has an unsupported format.")
            channel = payload.setdefault("channels", {}).get(str(channel_id))
            if (
                not isinstance(channel, dict)
                or channel.get("discussion_group_id") != discussion_group_id
            ):
                return payload
            forwards = payload.setdefault("forwards", {})
            if not isinstance(forwards, dict):
                raise FeatureStorageError("Discussion forward map is invalid.")
            forwards[key] = {
                "channel_id": channel_id,
                "channel_message_id": channel_message_id,
                "discussion_group_id": discussion_group_id,
                "discussion_message_id": discussion_message_id,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            matched["value"] = True
            return payload

        update_json(
            self.path,
            {"version": 1, "channels": {}, "forwards": {}, "managed_posts": {}},
            update,
        )
        return matched["value"]

    def get_comments_link(self, channel_id: int, channel_message_id: int) -> str | None:
        key = _post_key(channel_id, channel_message_id)
        payload = _read_payload(self.path)
        channel = payload["channels"].get(str(channel_id))
        forward = payload["forwards"].get(key)
        if not isinstance(channel, dict) or not isinstance(forward, dict):
            return None
        group_username = channel.get("discussion_group_username")
        message_id = forward.get("discussion_message_id")
        if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id <= 0:
            return None
        if isinstance(group_username, str) and _USERNAME.fullmatch(group_username):
            return f"https://t.me/{group_username}/{message_id}"
        group_id = channel.get("discussion_group_id")
        if not isinstance(group_id, int) or not str(group_id).startswith("-100"):
            return None
        internal_id = str(group_id)[4:]
        if not internal_id.isdigit():
            return None
        return f"https://t.me/c/{internal_id}/{message_id}"

    def register_managed_post(
        self,
        *,
        channel_id: int,
        post_message_id: int,
        owner_id: int,
        buttons: Any,
    ) -> None:
        key = _post_key(channel_id, post_message_id)
        _positive_id(owner_id, "Owner ID")
        if not isinstance(buttons, list):
            raise DiscussionError("Published button data must be a list.")
        normalized: list[dict[str, str | None]] = []
        for item in buttons:
            if not isinstance(item, dict):
                raise DiscussionError("Published button data is invalid.")
            title = item.get("title", item.get("text"))
            url = item.get("url")
            style = item.get("style")
            if not isinstance(title, str) or not 1 <= len(title.strip()) <= 64:
                raise DiscussionError("Published button title is invalid.")
            if not isinstance(url, str) or len(url.strip()) > 2048:
                raise DiscussionError("Published button URL is invalid.")
            parsed = urlsplit(url.strip())
            if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
                raise DiscussionError("Published button URL must use a supported link scheme.")
            if style not in (None, "primary", "success", "danger"):
                raise DiscussionError("Published button style is invalid.")
            normalized.append({"text": title.strip(), "url": url.strip(), "style": style})
        if len(normalized) > 100:
            raise DiscussionError("Too many published buttons.")
        record = {
            "channel_id": channel_id,
            "post_message_id": post_message_id,
            "owner_id": owner_id,
            "buttons": normalized,
            "updated_at": datetime.now(UTC).isoformat(),
        }

        def update(payload: Any) -> dict[str, Any]:
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise FeatureStorageError("Discussion data has an unsupported format.")
            managed = payload.setdefault("managed_posts", {})
            if not isinstance(managed, dict):
                raise FeatureStorageError("Managed discussion post registry is invalid.")
            channels = payload.setdefault("channels", {})
            if not isinstance(channels, dict) or str(channel_id) not in channels:
                return payload
            managed[key] = record
            return payload

        update_json(
            self.path,
            {"version": 1, "channels": {}, "forwards": {}, "managed_posts": {}},
            update,
        )

    def get_managed_post(self, channel_id: int, post_message_id: int) -> dict[str, Any] | None:
        key = _post_key(channel_id, post_message_id)
        value = _read_payload(self.path)["managed_posts"].get(key)
        return dict(value) if isinstance(value, dict) else None


def append_comments_button(markup: Any, url: str, language: str = "fa") -> Any:
    """Return a new inline keyboard with a separate comments row, preserving current rows."""
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    if not isinstance(url, str):
        raise DiscussionError("Comments URL must be text.")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "t.me":
        raise DiscussionError("Comments URL must be a Telegram HTTPS link.")
    rows = []
    existing = getattr(markup, "inline_keyboard", None)
    if isinstance(existing, list):
        rows = [list(row) for row in existing if isinstance(row, list)]
    for row in rows:
        for button in row:
            if getattr(button, "url", None) == url:
                return InlineKeyboardMarkup(inline_keyboard=rows)
    rows.append(
        [
            InlineKeyboardButton(
                text="💬 دیدگاه‌ها" if language == "fa" else "💬 Comments",
                url=url,
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)
