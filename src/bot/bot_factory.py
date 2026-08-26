from __future__ import annotations

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer

from bot.config import get_settings
from bot.services.relay_session import RelayAiohttpSession


def create_bot() -> Bot:
    settings = get_settings()

    if (
        settings.telegram_relay_url
        and settings.telegram_relay_key
    ):
        api = TelegramAPIServer.from_base(
            settings.telegram_relay_url.rstrip("/")
        )

        session = RelayAiohttpSession(
            relay_key=settings.telegram_relay_key,
            api=api,
        )

    else:
        session = AiohttpSession(
            proxy=settings.telegram_proxy,
        )

    return Bot(
        token=settings.bot_token,
        session=session,
    )
