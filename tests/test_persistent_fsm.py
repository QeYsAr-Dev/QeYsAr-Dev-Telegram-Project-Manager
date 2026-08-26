from bot.database import StateStorage
from bot.services.persistent_fsm import PersistentFSM


def test_state_storage_starts_empty(tmp_path) -> None:
    storage = StateStorage(tmp_path / "states.json")

    assert storage.get("test-user") == {}


def test_state_storage_set_and_get(tmp_path) -> None:
    storage = StateStorage(tmp_path / "states.json")

    data = {
        "state": "WAITING_FOR_GITHUB",
        "post_url": "https://t.me/qeysar_dev/123",
    }

    storage.set("user:1", data)

    assert storage.get("user:1") == data


def test_state_storage_update(tmp_path) -> None:
    storage = StateStorage(tmp_path / "states.json")

    storage.set(
        "user:1",
        {
            "state": "WAITING_FOR_POST",
        },
    )

    storage.update(
        "user:1",
        {
            "post_url": "https://t.me/qeysar_dev/123",
        },
    )

    assert storage.get("user:1") == {
        "state": "WAITING_FOR_POST",
        "post_url": "https://t.me/qeysar_dev/123",
    }


def test_state_storage_delete(tmp_path) -> None:
    storage = StateStorage(tmp_path / "states.json")

    storage.set(
        "user:1",
        {
            "state": "WAITING_FOR_POST",
        },
    )

    storage.delete("user:1")

    assert storage.get("user:1") == {}


def test_state_storage_persists_to_disk(tmp_path) -> None:
    path = tmp_path / "states.json"

    first = StateStorage(path)

    first.set(
        "user:1",
        {
            "state": "WAITING_FOR_README",
            "github_url": "https://github.com/QeYsAr-Dev/Test",
        },
    )

    second = StateStorage(path)

    assert second.get("user:1") == {
        "state": "WAITING_FOR_README",
        "github_url": "https://github.com/QeYsAr-Dev/Test",
    }


def test_persistent_fsm(tmp_path) -> None:
    storage = StateStorage(tmp_path / "states.json")
    fsm = PersistentFSM(storage)

    fsm.set(
        user_id=123,
        chat_id=456,
        data={
            "state": "WAITING_FOR_GITHUB",
            "post_url": "https://t.me/qeysar_dev/123",
        },
    )

    assert fsm.get(
        user_id=123,
        chat_id=456,
    ) == {
        "state": "WAITING_FOR_GITHUB",
        "post_url": "https://t.me/qeysar_dev/123",
    }

    fsm.update(
        user_id=123,
        chat_id=456,
        data={
            "github_url": "https://github.com/QeYsAr-Dev/Test",
        },
    )

    assert fsm.get(
        user_id=123,
        chat_id=456,
    )["github_url"] == (
        "https://github.com/QeYsAr-Dev/Test"
    )

    fsm.delete(
        user_id=123,
        chat_id=456,
    )

    assert fsm.get(
        user_id=123,
        chat_id=456,
    ) == {}
