from __future__ import annotations

import asyncio
from contextlib import suppress

from aiogram import Dispatcher

from bot.bot_factory import create_bot
from bot.database import PersistentFileStorage
from bot.services.activity_middleware import ActivityTrackingMiddleware
from bot.services.force_join import ForceJoinMiddleware
from bot.services.handler_registration import register_handlers
from bot.services.inactivity_cleanup import run_inactivity_cleanup
from bot.services.project_access import ProjectChannelAccessMiddleware
from bot.services.worker_poller import run_poller


def build_dispatcher(
    storage: PersistentFileStorage,
) -> Dispatcher:
    dispatcher = Dispatcher(storage=storage)

    register_handlers(dispatcher)

    # Track activity, require channel membership and re-check ownership on
    # every project/builder operation. Each middleware instance is shared by
    # messages and callbacks to keep its state consistent.
    activity = ActivityTrackingMiddleware()
    force_join = ForceJoinMiddleware()
    project_access = ProjectChannelAccessMiddleware()
    for observer in (dispatcher.message, dispatcher.callback_query):
        observer.outer_middleware(force_join)
        observer.outer_middleware(project_access)
        observer.outer_middleware(activity)

    return dispatcher


async def run() -> None:
    from bot.config import get_settings

    settings = get_settings()
    bot = create_bot()

    storage = PersistentFileStorage(
        "data/fsm.json",
    )

    dispatcher = build_dispatcher(storage)
    cleanup_task = asyncio.create_task(run_inactivity_cleanup(storage=storage))

    try:
        await run_poller(
            bot=bot,
            dispatcher=dispatcher,
            relay_url=settings.telegram_relay_url,
            relay_key=settings.telegram_relay_key,
        )
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task
        await storage.close()
        await bot.session.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
