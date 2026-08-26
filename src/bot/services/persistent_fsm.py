from __future__ import annotations

from bot.database import StateStorage


class PersistentFSM:
    def __init__(self, storage: StateStorage | None = None) -> None:
        self.storage = storage or StateStorage()

    @staticmethod
    def _key(user_id: int, chat_id: int | None = None) -> str:
        if chat_id is None:
            return f"user:{user_id}"

        return f"chat:{chat_id}:user:{user_id}"

    def get(
        self,
        user_id: int,
        chat_id: int | None = None,
    ) -> dict:
        return self.storage.get(self._key(user_id, chat_id))

    def set(
        self,
        user_id: int,
        data: dict,
        chat_id: int | None = None,
    ) -> None:
        self.storage.set(
            self._key(user_id, chat_id),
            data,
        )

    def update(
        self,
        user_id: int,
        data: dict,
        chat_id: int | None = None,
    ) -> None:
        self.storage.update(
            self._key(user_id, chat_id),
            data,
        )

    def delete(
        self,
        user_id: int,
        chat_id: int | None = None,
    ) -> None:
        self.storage.delete(
            self._key(user_id, chat_id),
        )
