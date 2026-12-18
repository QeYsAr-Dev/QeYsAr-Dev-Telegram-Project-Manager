from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Any


class StateStorage:
    def __init__(self, path: str | Path = "data/states.json") -> None:
        self.path = Path(path)
        self._lock = RLock()
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if not self.path.exists():
            self._write({})

    def _read(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            try:
                raw = json.loads(
                    self.path.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(
                    f"Unable to read state storage: {self.path}"
                ) from exc

        if not isinstance(raw, dict):
            raise RuntimeError("Invalid state storage format.")

        result: dict[str, dict[str, Any]] = {}

        for key, value in raw.items():
            if isinstance(key, str) and isinstance(value, dict):
                result[key] = value

        return result

    def _write(self, data: dict[str, dict[str, Any]]) -> None:
        temporary_path = self.path.with_suffix(".tmp")

        with self._lock:
            temporary_path.write_text(
                json.dumps(
                    data,
                    indent=4,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            temporary_path.replace(self.path)

    def get(self, user_key: str) -> dict[str, Any]:
        return self._read().get(user_key, {}).copy()

    def set(
        self,
        user_key: str,
        data: dict[str, Any],
    ) -> None:
        with self._lock:
            storage = self._read()
            storage[user_key] = dict(data)
            self._write(storage)

    def update(
        self,
        user_key: str,
        data: dict[str, Any],
    ) -> None:
        with self._lock:
            storage = self._read()
            current = storage.get(user_key, {})
            current.update(data)
            storage[user_key] = current
            self._write(storage)

    def delete(self, user_key: str) -> None:
        with self._lock:
            storage = self._read()
            if user_key in storage:
                del storage[user_key]
                self._write(storage)

    def clear(self) -> None:
        with self._lock:
            self._write({})

    def delete_user(self, user_id: int) -> int:
        """Delete only this user's private and chat-scoped state records."""
        suffix = f":user:{user_id}"
        exact = f"user:{user_id}"
        with self._lock:
            storage = self._read()
            keys = [
                key for key in storage
                if key == exact or key.endswith(suffix)
            ]
            if keys:
                for key in keys:
                    storage.pop(key, None)
                self._write(storage)
            return len(keys)

