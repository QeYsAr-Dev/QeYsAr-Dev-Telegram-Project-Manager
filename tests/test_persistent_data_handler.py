from bot.services.handler_registration import register_persistent_data_router


def test_persistent_data_router_registration() -> None:
    assert callable(register_persistent_data_router)
