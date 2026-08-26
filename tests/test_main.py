from bot.main import build_dispatcher
from bot.database import PersistentFileStorage


def test_build_dispatcher(tmp_path) -> None:
    storage = PersistentFileStorage(
        tmp_path / "fsm.json"
    )

    dispatcher = build_dispatcher(storage)

    assert dispatcher is not None
