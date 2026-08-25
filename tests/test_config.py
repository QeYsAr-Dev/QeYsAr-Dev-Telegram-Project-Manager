from bot.config import Settings, get_settings


def test_proxy_is_optional(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("CHANNEL_ID", "@QeYsAr_Dev")
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)

    settings = get_settings()

    assert isinstance(settings, Settings)
    assert settings.telegram_proxy is None


def test_proxy_is_loaded(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("CHANNEL_ID", "@QeYsAr_Dev")
    monkeypatch.setenv(
        "TELEGRAM_PROXY",
        "http://proxy.example:8080",
    )

    settings = get_settings()

    assert settings.telegram_proxy == "http://proxy.example:8080"
