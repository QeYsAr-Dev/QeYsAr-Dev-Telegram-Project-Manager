from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from typing import Any


class StateStorage:
    def __init__(self, path: str | Path = "data/states.json") -> None:
        self.path = Path(path)
        self._lock = Lock()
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
        storage = self._read()
        storage[user_key] = dict(data)
        self._write(storage)

    def update(
        self,
        user_key: str,
        data: dict[str, Any],
    ) -> None:
        storage = self._read()
        current = storage.get(user_key, {})
        current.update(data)
        storage[user_key] = current
        self._write(storage)

    def delete(self, user_key: str) -> None:
        storage = self._read()

        if user_key in storage:
            del storage[user_key]
            self._write(storage)

    def clear(self) -> None:
        self._write({})
