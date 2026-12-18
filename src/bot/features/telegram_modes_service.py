from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bot.features.storage import update_json

DEFAULT_TELEGRAM_MODES_FILE = Path("data/telegram_modes.json")
MAX_SEEN_EVENTS = 5000


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer.")
    return value


def _connection_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise ValueError("Invalid Telegram Business connection ID.")
    return value.strip()


def _clone(value: Any) -> Any:
    import json

    return json.loads(json.dumps(value, ensure_ascii=False))


class TelegramModesStorage:
    """Stores Business connection metadata and inbox counters, never message bodies."""

    def __init__(self, path: str | Path = DEFAULT_TELEGRAM_MODES_FILE) -> None:
        self.path = Path(path)

    @staticmethod
    def _default() -> dict[str, Any]:
        return {
            "version": 1,
            "connections": {},
            "inbox": {},
            "seen_events": [],
        }

    def _update(self, updater: Callable[[dict[str, Any]], Any]) -> Any:
        result: dict[str, Any] = {}

        def apply(payload: Any) -> dict[str, Any]:
            if not isinstance(payload, dict) or payload.get("version") != 1:
                raise ValueError("Invalid Telegram modes storage format.")
            if not isinstance(payload.get("connections"), dict):
                raise ValueError("Invalid Business connections storage.")
            if not isinstance(payload.get("inbox"), dict):
                raise ValueError("Invalid Business inbox storage.")
            if not isinstance(payload.get("seen_events"), list):
                raise ValueError("Invalid Business event index.")
            result["value"] = updater(payload)
            return payload

        update_json(self.path, self._default(), apply)
        return result.get("value")

    def upsert_connection(
        self,
        connection_id: str,
        owner_user_id: int,
        *,
        is_enabled: bool,
        rights: dict[str, Any] | None,
        user_chat_id: int | None = None,
    ) -> dict[str, Any]:
        key = _connection_id(connection_id)
        owner = _positive_int(owner_user_id, "Business account owner ID")
        if not isinstance(is_enabled, bool):
            raise ValueError("Business connection enabled flag must be boolean.")
        if rights is not None and not isinstance(rights, dict):
            raise ValueError("Business rights must be an object.")
        if user_chat_id is not None:
            _positive_int(user_chat_id, "Business owner chat ID")
        clean_rights = {
            str(name): value
            for name, value in (rights or {}).items()
            if isinstance(name, str) and type(value) is bool
        }

        def update(payload: dict[str, Any]) -> dict[str, Any]:
            previous = payload["connections"].get(key, {})
            record = {
                "connection_id": key,
                "owner_user_id": owner,
                "user_chat_id": user_chat_id,
                "is_enabled": is_enabled,
                "rights": clean_rights,
                "created_at": previous.get("created_at", _now()),
                "updated_at": _now(),
            }
            payload["connections"][key] = record
            payload["inbox"].setdefault(key, {})
            return record

        return _clone(self._update(update))

    def get_connection(self, connection_id: str) -> dict[str, Any] | None:
        key = _connection_id(connection_id)
        from bot.features.storage import read_json

        payload = read_json(self.path, self._default())
        connections = payload.get("connections") if isinstance(payload, dict) else None
        record = connections.get(key) if isinstance(connections, dict) else None
        return _clone(record) if isinstance(record, dict) else None

    def list_connections(self, owner_user_id: int) -> list[dict[str, Any]]:
        owner = _positive_int(owner_user_id, "Business account owner ID")
        from bot.features.storage import read_json

        payload = read_json(self.path, self._default())
        connections = payload.get("connections", {})
        records = [
            _clone(item)
            for item in connections.values()
            if isinstance(item, dict) and item.get("owner_user_id") == owner
        ]
        return sorted(records, key=lambda item: str(item.get("updated_at", "")), reverse=True)

    def record_business_message(
        self,
        connection_id: str,
        chat_id: int,
        message_id: int,
        *,
        sender_id: int | None,
        message_date: int,
        edited: bool = False,
    ) -> bool:
        key = _connection_id(connection_id)
        chat = _positive_int(chat_id, "Business chat ID")
        message = _positive_int(message_id, "Business message ID")
        if sender_id is not None:
            _positive_int(sender_id, "Business message sender ID")
        if isinstance(message_date, bool) or not isinstance(message_date, int) or message_date < 0:
            raise ValueError("Business message date must be a Unix timestamp.")
        if not isinstance(edited, bool):
            raise ValueError("Edited flag must be boolean.")
        event_key = f"{key}:{chat}:{message}:{'edit' if edited else 'new'}"

        def update(payload: dict[str, Any]) -> bool:
            connection = payload["connections"].get(key)
            if not isinstance(connection, dict) or not connection.get("is_enabled"):
                return False
            seen = payload["seen_events"]
            if event_key in seen:
                return False
            seen.append(event_key)
            if len(seen) > MAX_SEEN_EVENTS:
                del seen[:-MAX_SEEN_EVENTS]
            chats = payload["inbox"].setdefault(key, {})
            record = chats.setdefault(
                str(chat),
                {
                    "chat_id": chat,
                    "message_count": 0,
                    "edit_count": 0,
                    "deleted_message_count": 0,
                    "last_message_id": None,
                    "last_message_at": None,
                    "last_sender_id": None,
                    "updated_at": _now(),
                },
            )
            if edited:
                record["edit_count"] = int(record.get("edit_count", 0)) + 1
            else:
                record["message_count"] = int(record.get("message_count", 0)) + 1
                record["last_message_id"] = message
                record["last_message_at"] = datetime.fromtimestamp(
                    message_date, UTC
                ).isoformat()
                record["last_sender_id"] = sender_id
            record["updated_at"] = _now()
            return True

        return bool(self._update(update))

    def record_deleted_messages(
        self,
        connection_id: str,
        chat_id: int,
        message_ids: list[int],
    ) -> int:
        key = _connection_id(connection_id)
        chat = _positive_int(chat_id, "Business chat ID")
        if not isinstance(message_ids, list) or any(
            isinstance(item, bool) or not isinstance(item, int) or item <= 0
            for item in message_ids
        ):
            raise ValueError("Deleted business message IDs must be positive integers.")
        event_key = f"{key}:{chat}:deleted:{','.join(map(str, sorted(message_ids)))}"

        def update(payload: dict[str, Any]) -> int:
            connection = payload["connections"].get(key)
            if not isinstance(connection, dict):
                return 0
            if event_key in payload["seen_events"]:
                return 0
            payload["seen_events"].append(event_key)
            if len(payload["seen_events"]) > MAX_SEEN_EVENTS:
                del payload["seen_events"][:-MAX_SEEN_EVENTS]
            chats = payload["inbox"].setdefault(key, {})
            record = chats.setdefault(
                str(chat),
                {
                    "chat_id": chat,
                    "message_count": 0,
                    "edit_count": 0,
                    "deleted_message_count": 0,
                    "last_message_id": None,
                    "last_message_at": None,
                    "last_sender_id": None,
                    "updated_at": _now(),
                },
            )
            record["deleted_message_count"] = int(
                record.get("deleted_message_count", 0)
            ) + len(message_ids)
            record["updated_at"] = _now()
            return len(message_ids)

        return int(self._update(update))

    def list_inbox(self, connection_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        key = _connection_id(connection_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Inbox limit must be between 1 and 100.")
        from bot.features.storage import read_json

        payload = read_json(self.path, self._default())
        inbox = payload.get("inbox", {})
        chats = inbox.get(key, {}) if isinstance(inbox, dict) else {}
        records = [_clone(item) for item in chats.values() if isinstance(item, dict)]
        return sorted(
            records,
            key=lambda item: str(item.get("updated_at", "")),
            reverse=True,
        )[:limit]


def filter_inline_projects(
    projects: list[dict[str, Any]],
    query: str,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("Inline result limit must be between 1 and 50.")
    needle = query.strip().casefold() if isinstance(query, str) else ""
    matches: list[dict[str, Any]] = []
    for project in projects:
        if not isinstance(project, dict):
            continue
        project_id = project.get("id")
        post_url = project.get("post_url")
        buttons = project.get("buttons", [])
        if not isinstance(project_id, str) or not isinstance(post_url, str):
            continue
        if not post_url.startswith(("https://", "http://")):
            continue
        if not isinstance(buttons, list):
            continue
        searchable = " ".join(
            [post_url, project_id]
            + [
                str(value)
                for button in buttons
                if isinstance(button, dict)
                for value in (
                    button.get("title", ""),
                    button.get("text", ""),
                    button.get("url", ""),
                )
            ]
        ).casefold()
        if needle and needle not in searchable:
            continue
        matches.append(_clone(project))
        if len(matches) >= limit:
            break
    return matches


def business_reply_allowed(
    connection: dict[str, Any] | None,
    settings: dict[str, Any],
    *,
    chat_type: str,
    sender_id: int | None,
) -> bool:
    if not isinstance(connection, dict) or not isinstance(settings, dict):
        return False
    rights = connection.get("rights")
    owner_id = connection.get("owner_user_id")
    return bool(
        connection.get("is_enabled") is True
        and settings.get("business_mode_enabled") is True
        and settings.get("secretary_mode_enabled") is True
        and isinstance(rights, dict)
        and rights.get("can_reply") is True
        and chat_type == "private"
        and isinstance(owner_id, int)
        and sender_id is not None
        and sender_id != owner_id
        and isinstance(settings.get("secretary_auto_reply_text"), str)
        and 0 < len(settings["secretary_auto_reply_text"].strip()) <= 4096
    )


__all__ = [
    "TelegramModesStorage",
    "filter_inline_projects",
    "business_reply_allowed",
    "DEFAULT_TELEGRAM_MODES_FILE",
]
