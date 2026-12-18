from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    channel_id: str
    github_api_url: str
    telegram_proxy: str | None
    telegram_relay_url: str | None = None
    telegram_relay_key: str | None = None
    owner_id: int | None = None


def get_settings() -> Settings:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    channel_id = os.getenv("CHANNEL_ID", "").strip()
    github_api_url = os.getenv(
        "GITHUB_API_URL",
        "https://api.github.com",
    ).strip()

    owner_raw = os.getenv("QBUTTON_OWNER_ID", "").strip()
    owner_id: int | None = None
    if owner_raw:
        if not owner_raw.isascii() or not owner_raw.isdigit() or int(owner_raw) <= 0:
            raise ValueError("QBUTTON_OWNER_ID must be a positive numeric Telegram user ID.")
        owner_id = int(owner_raw)

    telegram_proxy = (
        os.getenv("TELEGRAM_PROXY", "").strip()
        or None
    )

    telegram_relay_url = (
        os.getenv("TELEGRAM_RELAY_URL", "").strip()
        or None
    )

    telegram_relay_key = (
        os.getenv("TELEGRAM_RELAY_KEY", "").strip()
        or None
    )

    if not bot_token:
        raise ValueError("BOT_TOKEN is not configured.")

    if not channel_id:
        raise ValueError("CHANNEL_ID is not configured.")

    if bool(telegram_relay_url) != bool(telegram_relay_key):
        raise ValueError(
            "TELEGRAM_RELAY_URL and TELEGRAM_RELAY_KEY "
            "must be configured together."
        )

    return Settings(
        bot_token=bot_token,
        channel_id=channel_id,
        github_api_url=github_api_url,
        telegram_proxy=telegram_proxy,
        owner_id=owner_id,
        telegram_relay_url=telegram_relay_url,
        telegram_relay_key=telegram_relay_key,
    )
