from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

DEFAULT_ACTIVITY_FILE = Path("data/user_activity.json")
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class ActivityStorageError(RuntimeError):
    pass


class ActivityService:
    """Stores the last valid interaction timestamp per Telegram user."""

    def __init__(self, path: str | Path = DEFAULT_ACTIVITY_FILE) -> None:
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
            return {"version": 1, "users": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ActivityStorageError("Unable to read activity storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("users"), dict)
        ):
            raise ActivityStorageError("Invalid activity storage format.")
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temp = self.path.with_name(self.path.name + ".tmp")
        try:
            with temp.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, self.path)
        except OSError as exc:
            temp.unlink(missing_ok=True)
            raise ActivityStorageError("Unable to write activity storage.") from exc

    @staticmethod
    def _validate_user(user_id: int) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid Telegram user ID.")

    def touch(self, user_id: int, *, now: datetime | None = None) -> None:
        self._validate_user(user_id)
        current = now or datetime.now(UTC)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware activity timestamp required.")
        with self._locked():
            payload = self._read()
            payload["users"][str(user_id)] = current.astimezone(UTC).isoformat()
            self._write(payload)

    def list_last_activity(self) -> dict[int, datetime]:
        result: dict[int, datetime] = {}
        with self._locked():
            users = self._read()["users"]
        for key, value in users.items():
            try:
                user_id = int(key)
                timestamp = datetime.fromisoformat(value)
                if timestamp.tzinfo is not None and timestamp.utcoffset() is not None:
                    result[user_id] = timestamp.astimezone(UTC)
            except (TypeError, ValueError):
                continue
        return result

    def delete_user(self, user_id: int) -> None:
        self._validate_user(user_id)
        with self._locked():
            payload = self._read()
            if payload["users"].pop(str(user_id), None) is not None:
                self._write(payload)
