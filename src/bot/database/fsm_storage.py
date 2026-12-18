from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey


class PersistentFileStorage(BaseStorage):
    def __init__(
        self,
        path: str | Path = "data/fsm.json",
    ) -> None:
        self.path = Path(path)
        self._lock = asyncio.Lock()
        self._ensure_file()

    def _ensure_file(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if not self.path.exists():
            self.path.write_text(
                "{}",
                encoding="utf-8",
            )

    def _key(self, key: StorageKey) -> str:
        return (
            f"{key.bot_id}:"
            f"{key.chat_id}:"
            f"{key.user_id}:"
            f"{key.thread_id}:"
            f"{key.business_connection_id}:"
            f"{key.destiny}"
        )

    def _read_sync(self) -> dict[str, Any]:
        try:
            raw = json.loads(
                self.path.read_text(
                    encoding="utf-8-sig"
                )
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Unable to read FSM storage: {self.path}"
            ) from exc

        if not isinstance(raw, dict):
            raise RuntimeError("Invalid FSM storage format.")

        return raw

    def _write_sync(self, data: dict[str, Any]) -> None:
        temporary_path = self.path.with_suffix(".tmp")

        temporary_path.write_text(
            json.dumps(
                data,
                indent=4,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        temporary_path.replace(self.path)

    @staticmethod
    def _normalize_state(
        state: StateType,
    ) -> str | None:
        if state is None:
            return None

        if isinstance(state, State):
            return state.state

        if isinstance(state, str):
            return state

        raise TypeError(
            f"Unsupported state type: {type(state).__name__}"
        )

    async def set_state(
        self,
        key: StorageKey,
        state: StateType = None,
    ) -> None:
        normalized_state = self._normalize_state(state)

        async with self._lock:
            storage = self._read_sync()
            entry = storage.setdefault(
                self._key(key),
                {},
            )

            entry["state"] = normalized_state
            self._write_sync(storage)

    async def get_state(
        self,
        key: StorageKey,
    ) -> str | None:
        async with self._lock:
            storage = self._read_sync()
            entry = storage.get(self._key(key), {})

            if not isinstance(entry, dict):
                return None

            state = entry.get("state")

            return state if isinstance(state, str) else None

    async def set_data(
        self,
        key: StorageKey,
        data: Mapping[str, Any],
    ) -> None:
        async with self._lock:
            storage = self._read_sync()
            entry = storage.setdefault(
                self._key(key),
                {},
            )

            entry["data"] = dict(data)
            self._write_sync(storage)

    async def get_data(
        self,
        key: StorageKey,
    ) -> dict[str, Any]:
        async with self._lock:
            storage = self._read_sync()
            entry = storage.get(self._key(key), {})

            if not isinstance(entry, dict):
                return {}

            data = entry.get("data", {})

            if not isinstance(data, dict):
                return {}

            return dict(data)

    async def delete_user(self, user_id: int) -> bool:
        """Delete FSM entries whose StorageKey belongs to this Telegram user only."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid Telegram user ID.")

        target_user_id = str(user_id)
        async with self._lock:
            storage = self._read_sync()
            removed = False
            for storage_key in list(storage):
                if not isinstance(storage_key, str):
                    continue
                # _key() serializes StorageKey as bot_id:chat_id:user_id:...
                parts = storage_key.split(":", 5)
                if len(parts) >= 3 and parts[2] == target_user_id:
                    del storage[storage_key]
                    removed = True
            if removed:
                self._write_sync(storage)
            return removed


    async def close(self) -> None:
        return None