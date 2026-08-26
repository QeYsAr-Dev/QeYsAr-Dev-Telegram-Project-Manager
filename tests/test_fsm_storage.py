import asyncio
import json

from aiogram.fsm.storage.base import StorageKey

from bot.database import PersistentFileStorage
from bot.states import ProjectFlowStates


def make_key() -> StorageKey:
    return StorageKey(
        bot_id=100,
        chat_id=200,
        user_id=300,
    )


def test_storage_initially_empty(tmp_path) -> None:
    storage = PersistentFileStorage(
        tmp_path / "fsm.json"
    )

    async def scenario() -> None:
        key = make_key()

        assert await storage.get_state(key) is None
        assert await storage.get_data(key) == {}

        await storage.close()

    asyncio.run(scenario())


def test_storage_persists_state(tmp_path) -> None:
    path = tmp_path / "fsm.json"

    first = PersistentFileStorage(path)

    async def write() -> None:
        key = make_key()

        await first.set_state(
            key,
            ProjectFlowStates.waiting_for_github,
        )

        await first.set_data(
            key,
            {
                "post_url": "https://t.me/qeysar_dev/123",
                "github_url": "https://github.com/QeYsAr-Dev/Test",
            },
        )

        await first.close()

    asyncio.run(write())

    second = PersistentFileStorage(path)

    async def read() -> None:
        key = make_key()

        assert await second.get_state(key) == (
            ProjectFlowStates.waiting_for_github.state
        )

        assert await second.get_data(key) == {
            "post_url": "https://t.me/qeysar_dev/123",
            "github_url": "https://github.com/QeYsAr-Dev/Test",
        }

        await second.close()

    asyncio.run(read())


def test_storage_creates_valid_json(tmp_path) -> None:
    path = tmp_path / "fsm.json"

    storage = PersistentFileStorage(path)

    async def scenario() -> None:
        key = make_key()

        await storage.set_state(
            key,
            ProjectFlowStates.waiting_for_readme,
        )

        await storage.set_data(
            key,
            {
                "github_repository": "Test",
            },
        )

        await storage.close()

    asyncio.run(scenario())

    raw = json.loads(
        path.read_text(encoding="utf-8")
    )

    assert isinstance(raw, dict)
    assert len(raw) == 1


def test_storage_accepts_none_state(tmp_path) -> None:
    storage = PersistentFileStorage(
        tmp_path / "fsm.json"
    )

    async def scenario() -> None:
        key = make_key()

        await storage.set_state(
            key,
            None,
        )

        assert await storage.get_state(key) is None

        await storage.close()

    asyncio.run(scenario())


def test_storage_accepts_string_state(tmp_path) -> None:
    storage = PersistentFileStorage(
        tmp_path / "fsm.json"
    )

    async def scenario() -> None:
        key = make_key()

        await storage.set_state(
            key,
            "CUSTOM_STATE",
        )

        assert await storage.get_state(key) == "CUSTOM_STATE"

        await storage.close()

    asyncio.run(scenario())
