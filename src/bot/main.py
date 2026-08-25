from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher

from bot.config import get_settings
from bot.handlers import (
    errors_router,
    github_router,
    post_router,
    readme_router,
    start_router,
)


async def run() -> None:
    settings = get_settings()

    bot = Bot(token=settings.bot_token)
    dispatcher = Dispatcher()

    dispatcher.include_router(start_router)
    dispatcher.include_router(post_router)
    dispatcher.include_router(github_router)
    dispatcher.include_router(readme_router)
    dispatcher.include_router(errors_router)

    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
