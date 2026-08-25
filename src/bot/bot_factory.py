from __future__ import annotations

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession

from bot.config import get_settings


def create_bot() -> Bot:
    settings = get_settings()

    session = AiohttpSession(
        proxy=settings.telegram_proxy,
    )

    return Bot(
        token=settings.bot_token,
        session=session,
    )
