from __future__ import annotations

import asyncio

from aiogram import Dispatcher

from bot.bot_factory import create_bot
from bot.database import PersistentFileStorage
from bot.services.handler_registration import register_handlers
from bot.services.worker_poller import run_poller


def build_dispatcher(
    storage: PersistentFileStorage,
) -> Dispatcher:
    dispatcher = Dispatcher(
        storage=storage,
    )

    register_handlers(dispatcher)

    return dispatcher


async def run() -> None:
    from bot.config import get_settings

    settings = get_settings()
    bot = create_bot()

    storage = PersistentFileStorage(
        "data/fsm.json",
    )

    dispatcher = build_dispatcher(storage)

    try:
        await run_poller(
            bot=bot,
            dispatcher=dispatcher,
            relay_url=settings.telegram_relay_url,
            relay_key=settings.telegram_relay_key,
        )
    finally:
        await storage.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
