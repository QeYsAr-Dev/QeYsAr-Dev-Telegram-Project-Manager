from bot.services.handler_registration import register_persistence_handler


def test_persistence_handler_registration() -> None:
    assert callable(register_persistence_handler)
