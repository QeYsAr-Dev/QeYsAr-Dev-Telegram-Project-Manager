from bot.middlewares import PersistentFSMDataMiddleware


def test_persistent_fsm_middleware_exists() -> None:
    middleware = PersistentFSMDataMiddleware()

    assert middleware is not None
    assert middleware.fsm is not None
