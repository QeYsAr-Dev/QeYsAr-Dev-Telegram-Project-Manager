from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

DEFAULT_RICH_POSTS_FILE = Path("data/rich_published_posts.json")
_LOCK = RLock()


class RichPublishedPostError(RuntimeError):
    """Raised when the published HTML post store cannot be used."""


class RichPublishedPostStore:
    """Persistent index of HTML posts published through the Q BUTTON composer."""

    def __init__(self, path: str | Path = DEFAULT_RICH_POSTS_FILE) -> None:
        self.path = Path(path)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")
        with _LOCK, lock_path.open("a+b") as handle:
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
            raise RichPublishedPostError("Unable to read published HTML post storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("posts"), dict)
        ):
            raise RichPublishedPostError("Invalid published HTML post storage format.")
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
            raise RichPublishedPostError("Unable to write published HTML post storage.") from exc

    @staticmethod
    def _key(chat_id: int, message_id: int) -> str:
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or chat_id >= 0
            or isinstance(message_id, bool)
            or not isinstance(message_id, int)
            or message_id <= 0
        ):
            raise ValueError("Invalid channel or message ID.")
        return f"{chat_id}:{message_id}"

    def save(
        self,
        *,
        chat_id: int,
        message_id: int,
        author_user_id: int,
        html_content: str,
        message_ids: list[int] | None = None,
        attachments: list[dict[str, Any]] | None = None,
        channel_title: str = "",
        channel_username: str | None = None,
    ) -> dict[str, Any]:
        key = self._key(chat_id, message_id)
        if (
            isinstance(author_user_id, bool)
            or not isinstance(author_user_id, int)
            or author_user_id <= 0
        ):
            raise ValueError("Invalid author user ID.")
        if not isinstance(html_content, str) or not html_content.strip():
            raise ValueError("HTML content is required.")
        ids = message_ids or [message_id]
        if (
            not isinstance(ids, list)
            or not ids
            or any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in ids)
            or message_id not in ids
        ):
            raise ValueError("Invalid published message ID list.")
        safe_attachments = attachments if isinstance(attachments, list) else []
        record = {
            "chat_id": chat_id,
            "message_id": message_id,
            "message_ids": list(dict.fromkeys(ids)),
            "author_user_id": author_user_id,
            "html_content": html_content,
            "attachments": safe_attachments,
            "channel_title": str(channel_title)[:255],
            "channel_username": channel_username if isinstance(channel_username, str) else None,
            "created_at": datetime.now(UTC).isoformat(),
            "updated_at": datetime.now(UTC).isoformat(),
        }
        with self._locked():
            payload = self._read()
            payload["posts"][key] = record
            if len(payload["posts"]) > 2000:
                ordered = sorted(
                    payload["posts"].items(),
                    key=lambda pair: str(pair[1].get("created_at", "")),
                )
                for old_key, _ in ordered[: len(payload["posts"]) - 2000]:
                    payload["posts"].pop(old_key, None)
            self._write(payload)
        return json.loads(json.dumps(record))

    def get(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        key = self._key(chat_id, message_id)
        with self._locked():
            record = self._read()["posts"].get(key)
            return json.loads(json.dumps(record)) if isinstance(record, dict) else None

    def list_for_channels(self, chat_ids: set[int], *, limit: int = 80) -> list[dict[str, Any]]:
        if not isinstance(chat_ids, set) or any(
            isinstance(item, bool) or not isinstance(item, int) for item in chat_ids
        ):
            raise ValueError("Invalid channel ID set.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("Invalid published post limit.")
        with self._locked():
            records = [
                json.loads(json.dumps(item))
                for item in self._read()["posts"].values()
                if isinstance(item, dict) and item.get("chat_id") in chat_ids
            ]
        return sorted(
            records,
            key=lambda item: str(item.get("created_at", "")),
            reverse=True,
        )[:limit]

    def update_message_ids(
        self, chat_id: int, old_message_id: int, *, message_ids: list[int]
    ) -> dict[str, Any]:
        key = self._key(chat_id, old_message_id)
        if not isinstance(message_ids, list) or not message_ids or any(
            isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in message_ids
        ):
            raise ValueError("Invalid replacement message IDs.")
        with self._locked():
            payload = self._read()
            record = payload["posts"].get(key)
            if not isinstance(record, dict):
                raise RichPublishedPostError("Published HTML post was not found.")
            new_primary = message_ids[0]
            new_key = self._key(chat_id, new_primary)
            if new_key != key and new_key in payload["posts"]:
                raise RichPublishedPostError("Replacement message is already indexed.")
            record["message_id"] = new_primary
            record["message_ids"] = list(dict.fromkeys(message_ids))
            record["updated_at"] = datetime.now(UTC).isoformat()
            if new_key != key:
                payload["posts"].pop(key, None)
                payload["posts"][new_key] = record
            self._write(payload)
            return json.loads(json.dumps(record))

    def replace(
        self,
        chat_id: int,
        old_message_id: int,
        *,
        html_content: str,
        message_ids: list[int],
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        old_key = self._key(chat_id, old_message_id)
        if not isinstance(html_content, str) or not html_content.strip():
            raise ValueError("HTML content is required.")
        if not isinstance(message_ids, list) or not message_ids or any(
            isinstance(item, bool) or not isinstance(item, int) or item <= 0
            for item in message_ids
        ):
            raise ValueError("Invalid replacement message IDs.")
        new_ids = list(dict.fromkeys(message_ids))
        new_key = self._key(chat_id, new_ids[0])
        with self._locked():
            payload = self._read()
            record = payload["posts"].get(old_key)
            if not isinstance(record, dict):
                raise RichPublishedPostError("Published HTML post was not found.")
            if new_key != old_key and new_key in payload["posts"]:
                raise RichPublishedPostError("Replacement message is already indexed.")
            record["message_id"] = new_ids[0]
            record["message_ids"] = new_ids
            record["html_content"] = html_content
            record["attachments"] = attachments if isinstance(attachments, list) else []
            record["updated_at"] = datetime.now(UTC).isoformat()
            if new_key != old_key:
                payload["posts"].pop(old_key, None)
                payload["posts"][new_key] = record
            self._write(payload)
            return json.loads(json.dumps(record))

    def remove(self, chat_id: int, message_id: int) -> dict[str, Any] | None:
        key = self._key(chat_id, message_id)
        with self._locked():
            payload = self._read()
            record = payload["posts"].pop(key, None)
            if record is not None:
                self._write(payload)
        return json.loads(json.dumps(record)) if isinstance(record, dict) else None
