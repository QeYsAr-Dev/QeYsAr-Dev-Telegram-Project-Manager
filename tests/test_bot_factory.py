from bot.bot_factory import create_bot


def test_create_bot_without_proxy(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "123456789:TEST_TOKEN")
    monkeypatch.setenv("CHANNEL_ID", "@QeYsAr_Dev")
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)

    bot = create_bot()

    try:
        assert bot is not None
        assert bot.token == "123456789:TEST_TOKEN"
    finally:
        import asyncio
        asyncio.run(bot.session.close())


def test_create_bot_with_proxy(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "123456789:TEST_TOKEN")
    monkeypatch.setenv("CHANNEL_ID", "@QeYsAr_Dev")
    monkeypatch.setenv(
        "TELEGRAM_PROXY",
        "http://proxy.example:8080",
    )

    bot = create_bot()

    try:
        assert bot is not None
        assert bot.token == "123456789:TEST_TOKEN"
    finally:
        import asyncio
        asyncio.run(bot.session.close())
