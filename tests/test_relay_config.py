import os

from bot.config import get_settings


def test_relay_configuration_is_optional(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("CHANNEL_ID", "@test")
    monkeypatch.delenv("TELEGRAM_RELAY_URL", raising=False)
    monkeypatch.delenv("TELEGRAM_RELAY_KEY", raising=False)

    settings = get_settings()

    assert settings.telegram_relay_url is None
    assert settings.telegram_relay_key is None


def test_relay_configuration_is_loaded(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("CHANNEL_ID", "@test")
    monkeypatch.setenv(
        "TELEGRAM_RELAY_URL",
        "https://example.workers.dev",
    )
    monkeypatch.setenv(
        "TELEGRAM_RELAY_KEY",
        "test-relay-key",
    )

    settings = get_settings()

    assert settings.telegram_relay_url == (
        "https://example.workers.dev"
    )
    assert settings.telegram_relay_key == "test-relay-key"
