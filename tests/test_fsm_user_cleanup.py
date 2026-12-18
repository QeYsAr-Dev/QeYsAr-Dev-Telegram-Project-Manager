import asyncio

from aiogram.fsm.storage.base import StorageKey

from bot.database import PersistentFileStorage


def _key(user_id: int, chat_id: int) -> StorageKey:
    return StorageKey(bot_id=10, chat_id=chat_id, user_id=user_id)


def test_delete_user_removes_only_that_users_fsm_records(tmp_path) -> None:
    storage = PersistentFileStorage(tmp_path / "fsm.json")

    async def scenario() -> None:
        target_key = _key(101, 1001)
        target_second_chat = _key(101, 1002)
        other_key = _key(202, 2001)

        await storage.set_data(target_key, {"private": "target"})
        await storage.set_state(target_second_chat, "project:waiting")
        await storage.set_data(other_key, {"private": "keep"})

        assert await storage.delete_user(101) is True
        assert await storage.get_data(target_key) == {}
        assert await storage.get_state(target_second_chat) is None
        assert await storage.get_data(other_key) == {"private": "keep"}

        assert await storage.delete_user(101) is False
        await storage.close()

    asyncio.run(scenario())
