from __future__ import annotations

import html
import logging
from typing import Any

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import (
    BusinessConnection,
    BusinessMessagesDeleted,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Message,
)

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.telegram_modes_service import (
    TelegramModesStorage,
    business_reply_allowed,
    filter_inline_projects,
)
from bot.services.button_project_service import ButtonProjectStore
from bot.services.qdiamond_tiers import is_owner

router = Router(name="telegram_modes_handlers")
logger = logging.getLogger(__name__)


def _settings() -> dict[str, Any]:
    return FeatureSettingsStore().get("advanced_modes")


def _owner(user_id: int) -> bool:
    try:
        return is_owner(user_id)
    except (TypeError, ValueError):
        logger.exception("Q BUTTON owner configuration is invalid.")
        return False


def _rights_dict(connection: BusinessConnection) -> dict[str, bool]:
    rights = connection.rights
    if rights is None:
        return {}
    if hasattr(rights, "model_dump"):
        raw = rights.model_dump(exclude_none=True)
    elif hasattr(rights, "dict"):
        raw = rights.dict(exclude_none=True)
    else:
        raw = {}
    return {
        key: value
        for key, value in raw.items()
        if isinstance(key, str) and type(value) is bool
    }


def _inline_result(project: dict[str, Any]) -> InlineQueryResultArticle:
    project_id = str(project["id"])
    post_url = str(project["post_url"])
    buttons = project.get("buttons", [])
    rows: list[list[InlineKeyboardButton]] = []
    for button in buttons:
        if not isinstance(button, dict):
            continue
        title = button.get("title") or button.get("text")
        url = button.get("url")
        if (
            isinstance(title, str)
            and isinstance(url, str)
            and url.startswith(("https://", "http://", "tg://"))
        ):
            rows.append([InlineKeyboardButton(text=title[:64], url=url)])

    keyboard = InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
    count = len(rows)
    title = f"Q BUTTON · {count} button{'s' if count != 1 else ''}"
    message_text = (
        "<b>Q BUTTON project</b>\n"
        f'<a href="{html.escape(post_url, quote=True)}">Open original Telegram post</a>'
    )
    return InlineQueryResultArticle(
        id=project_id[:64],
        title=title[:128],
        description=post_url[:255],
        input_message_content=InputTextMessageContent(
            message_text=message_text,
            parse_mode="HTML",
        ),
        reply_markup=keyboard,
    )


@router.inline_query()
async def inline_project_search(inline_query: InlineQuery) -> None:
    try:
        settings = _settings()
        if settings.get("inline_mode_enabled") is not True:
            await inline_query.answer([], cache_time=10, is_personal=True)
            return
        projects = ButtonProjectStore().list_for_user(inline_query.from_user.id)
        matches = filter_inline_projects(
            projects,
            inline_query.query or "",
            limit=int(settings.get("inline_results_limit", 10)),
        )
        results = [_inline_result(project) for project in matches]
    except Exception:
        logger.exception("Inline project search failed for user %s", inline_query.from_user.id)
        results = []
    await inline_query.answer(results, cache_time=10, is_personal=True)


@router.business_connection()
async def business_connection_changed(connection: BusinessConnection) -> None:
    if not _owner(connection.user.id):
        return
    try:
        TelegramModesStorage().upsert_connection(
            connection.id,
            connection.user.id,
            is_enabled=connection.is_enabled,
            rights=_rights_dict(connection),
            user_chat_id=connection.user_chat_id,
        )
    except Exception:
        logger.exception("Unable to persist Telegram Business connection state.")


async def _process_business_message(message: Message, *, edited: bool = False) -> None:
    connection_id = message.business_connection_id
    if not connection_id or message.chat.type != "private":
        return
    try:
        settings = _settings()
        if settings.get("business_mode_enabled") is not True:
            return
        storage = TelegramModesStorage()
        connection = storage.get_connection(connection_id)
        if not isinstance(connection, dict) or not _owner(int(connection.get("owner_user_id", 0))):
            return
        sender_id = message.from_user.id if message.from_user else None
        recorded = storage.record_business_message(
            connection_id,
            message.chat.id,
            message.message_id,
            sender_id=sender_id,
            message_date=int(message.date.timestamp()),
            edited=edited,
        )
        if not recorded or edited:
            return
        chat_type = (
            message.chat.type.value
            if hasattr(message.chat.type, "value")
            else str(message.chat.type)
        )
        if not business_reply_allowed(
            connection,
            settings,
            chat_type=chat_type,
            sender_id=sender_id,
        ):
            return
        text = str(settings["secretary_auto_reply_text"]).strip()
        await message.bot.send_message(
            chat_id=message.chat.id,
            text=text,
            business_connection_id=connection_id,
        )
    except TelegramAPIError:
        logger.warning(
            "Business auto-reply was rejected by Telegram for connection %s.",
            connection_id,
            exc_info=True,
        )
    except Exception:
        logger.exception("Business message processing failed.")


@router.business_message()
async def business_message_received(message: Message) -> None:
    await _process_business_message(message)


@router.edited_business_message()
async def business_message_edited(message: Message) -> None:
    await _process_business_message(message, edited=True)


@router.deleted_business_messages()
async def business_messages_deleted(event: BusinessMessagesDeleted) -> None:
    try:
        settings = _settings()
        if settings.get("business_mode_enabled") is not True:
            return
        connection = TelegramModesStorage().get_connection(event.business_connection_id)
        if not isinstance(connection, dict) or not _owner(int(connection.get("owner_user_id", 0))):
            return
        TelegramModesStorage().record_deleted_messages(
            event.business_connection_id,
            event.chat.id,
            list(event.message_ids),
        )
    except Exception:
        logger.exception("Unable to update Business inbox deletion counters.")


@router.message(Command("inline_help"))
async def inline_help(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _owner(user_id):
        await message.answer("This command is available to the bot owner only.")
        return
    settings = _settings()
    if settings.get("inline_mode_enabled") is not True:
        await message.answer(
            "Inline Mode is disabled. Enable it in /feature_settings -> Advanced Telegram Modes, "
            "then enable Inline Mode in @BotFather with /setinline."
        )
        return
    bot = await message.bot.get_me()
    username = bot.username or "your_bot"
    await message.answer(
        f"Inline Mode is enabled. In any chat, type @{username} followed by a search term "
        "to find one of your saved Q BUTTON projects.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Try Inline Search",
                        switch_inline_query_current_chat="",
                    )
                ]
            ]
        ),
    )


@router.message(Command("business_status"))
async def business_status(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _owner(user_id):
        await message.answer("This command is available to the bot owner only.")
        return
    settings = _settings()
    connections = TelegramModesStorage().list_connections(user_id)
    lines = [
        "<b>Telegram Business / Secretary Status</b>",
        f"Business Mode: {'ON' if settings.get('business_mode_enabled') else 'OFF'}",
        f"Secretary Mode: {'ON' if settings.get('secretary_mode_enabled') else 'OFF'}",
        f"Active connections: {sum(bool(item.get('is_enabled')) for item in connections)}",
    ]
    for index, item in enumerate(connections[:10], start=1):
        rights = item.get("rights", {})
        lines.append(
            f"{index}. <code>{html.escape(str(item.get('connection_id', ''))[:24])}</code> · "
            f"reply={'yes' if rights.get('can_reply') else 'no'} · "
            f"active={'yes' if item.get('is_enabled') else 'no'}"
        )
    if not connections:
        lines.append("No Business account is connected yet.")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("business_inbox"))
async def business_inbox(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _owner(user_id):
        await message.answer("This command is available to the bot owner only.")
        return
    settings = _settings()
    if settings.get("business_mode_enabled") is not True:
        await message.answer("Enable Business Mode in /feature_settings first.")
        return
    storage = TelegramModesStorage()
    connections = storage.list_connections(user_id)
    lines = ["<b>Business inbox summary</b>"]
    shown = 0
    max_entries = int(settings.get("inbox_page_size", 20))
    for connection in connections:
        if not connection.get("is_enabled"):
            continue
        for record in storage.list_inbox(
            str(connection["connection_id"]),
            limit=max_entries,
        ):
            lines.append(
                f"Chat <code>{record['chat_id']}</code> · "
                f"{record.get('message_count', 0)} received · "
                f"{record.get('edit_count', 0)} edits · "
                f"{record.get('deleted_message_count', 0)} deleted"
            )
            shown += 1
            if shown >= max_entries:
                break
        if shown >= max_entries:
            break
    if shown == 0:
        lines.append("No Business inbox activity has been recorded yet.")
    lines.append(
        "<i>Message text is not stored by this module; only activity metadata is kept.</i>"
    )
    await message.answer("\n".join(lines), parse_mode="HTML")
