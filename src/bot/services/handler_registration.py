from __future__ import annotations

from aiogram import Dispatcher

from bot.features import (
    discussion_handlers,
    feature_settings_panel,
    form_builder,
    media_studio,
    qcoin_handlers,
    qcoin_shop_handlers,
    rich_form_handlers,
    rich_media_handlers,
    telegram_modes_handlers,
)
from bot.handlers import (
    button_builder,
    channel_management,
    dashboard,
    errors,
    github,
    persistence,
    persistent_data,
    post,
    project_management,
    q_reactions,
    qdiamond_store,
    readme,
    rich_channel_post,
    rich_html_catalog,
    rich_message_studio,
    start,
)


def register_handlers(
    dispatcher: Dispatcher,
) -> None:
    # Main Q BUTTON experience and its channel-scoped extensions.
    dispatcher.include_router(start.router)
    dispatcher.include_router(dashboard.router)
    dispatcher.include_router(qdiamond_store.router)
    dispatcher.include_router(button_builder.router)
    dispatcher.include_router(project_management.router)
    dispatcher.include_router(channel_management.router)
    dispatcher.include_router(q_reactions.router)
    dispatcher.include_router(rich_media_handlers.router)
    dispatcher.include_router(rich_form_handlers.router)
    dispatcher.include_router(discussion_handlers.router)
    dispatcher.include_router(telegram_modes_handlers.router)
    dispatcher.include_router(qcoin_handlers.router)
    dispatcher.include_router(qcoin_shop_handlers.router)
    dispatcher.include_router(rich_message_studio.router)
    dispatcher.include_router(media_studio.router)
    dispatcher.include_router(form_builder.router)
    dispatcher.include_router(feature_settings_panel.router)
    dispatcher.include_router(rich_channel_post.router)
    dispatcher.include_router(rich_html_catalog.router)

    # Keep the existing project-registration workflow available.
    dispatcher.include_router(post.router)
    dispatcher.include_router(github.router)
    dispatcher.include_router(readme.router)
    dispatcher.include_router(persistence.router)
    dispatcher.include_router(persistent_data.router)
    dispatcher.include_router(errors.router)


def register_persistence_handler(
    dispatcher: Dispatcher,
) -> None:
    dispatcher.include_router(persistence.router)


def register_persistent_data_router(
    dispatcher: Dispatcher,
) -> None:
    dispatcher.include_router(persistent_data.router)


__all__ = [
    "register_handlers",
    "register_persistence_handler",
    "register_persistent_data_router",
]

# TELEGRAM_MODES_STAGE08

# QCOIN_WALLET_STAGE09

# QCOIN_BUTTON_PACK_STAGE10
