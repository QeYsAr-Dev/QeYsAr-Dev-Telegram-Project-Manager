from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    channel_id: str
    github_api_url: str
    telegram_proxy: str | None


def get_settings() -> Settings:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    channel_id = os.getenv("CHANNEL_ID", "").strip()
    github_api_url = os.getenv(
        "GITHUB_API_URL",
        "https://api.github.com",
    ).strip()

    telegram_proxy = os.getenv("TELEGRAM_PROXY", "").strip() or None

    if not bot_token:
        raise ValueError("BOT_TOKEN is not configured.")

    if not channel_id:
        raise ValueError("CHANNEL_ID is not configured.")

    return Settings(
        bot_token=bot_token,
        channel_id=channel_id,
        github_api_url=github_api_url,
        telegram_proxy=telegram_proxy,
    )
