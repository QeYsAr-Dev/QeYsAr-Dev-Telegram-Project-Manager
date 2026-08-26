from __future__ import annotations

from aiogram import Dispatcher

from bot.handlers import (
    errors,
    github,
    persistence,
    persistent_data,
    post,
    readme,
    start,
)


def register_handlers(
    dispatcher: Dispatcher,
) -> None:
    dispatcher.include_router(start.router)
    dispatcher.include_router(post.router)
    dispatcher.include_router(github.router)
    dispatcher.include_router(readme.router)
    dispatcher.include_router(persistence.router)
    dispatcher.include_router(persistent_data.router)
    dispatcher.include_router(errors.router)


def register_persistence_handler(
    dispatcher: Dispatcher,
) -> None:
    dispatcher.include_router(
        persistence.router,
    )


def register_persistent_data_router(
    dispatcher: Dispatcher,
) -> None:
    dispatcher.include_router(
        persistent_data.router,
    )


__all__ = [
    "register_handlers",
    "register_persistence_handler",
    "register_persistent_data_router",
]
