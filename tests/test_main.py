from bot.database import PersistentFileStorage
from bot.handlers import (
    button_builder,
    channel_management,
    dashboard,
    project_management,
    q_reactions,
    rich_channel_post,
)
from bot.main import build_dispatcher


def test_build_dispatcher_registers_q_buttons_routers(tmp_path) -> None:
    storage = PersistentFileStorage(tmp_path / "fsm.json")
    dispatcher = build_dispatcher(storage)

    assert dispatcher is not None

    registered = dispatcher.sub_routers

    assert dashboard.router in registered
    assert button_builder.router in registered
    assert project_management.router in registered
    assert channel_management.router in registered
    assert q_reactions.router in registered
    assert rich_channel_post.router in registered
