from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardMarkup, Message

from bot.features.discussion_service import (
    DiscussionError,
    DiscussionStore,
    append_comments_button,
)
from bot.features.feature_settings_store import FeatureSettingsStore
from bot.services.button_project_service import ButtonProjectStore
from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService
from bot.services.language_service import LanguageService
from bot.services.q_reactions_service import build_project_keyboard

router = Router(name="discussion_handlers")
logger = logging.getLogger(__name__)


def _settings() -> dict[str, bool]:
    values = FeatureSettingsStore().get("channel_access")
    return {
        "enabled": bool(values.get("discussion_comments_enabled", True)),
        "auto_attach": bool(values.get("auto_attach_comments_button", True)),
    }


def _chat_type(chat: Any) -> str:
    value = getattr(chat, "type", None)
    return str(getattr(value, "value", value))


def _member_status(member: Any) -> str:
    value = getattr(member, "status", None)
    return str(getattr(value, "value", value))


async def _require_private(message: Message) -> bool:
    if _chat_type(message.chat) == "private":
        return True
    await message.answer("برای مدیریت Discussion، دستور را در گفتگوی خصوصی ربات اجرا کن.")
    return False


def _studio_keyboard(record: dict[str, Any]) -> InlineKeyboardMarkup | None:
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    buttons = record.get("buttons", [])
    if not isinstance(buttons, list):
        return None
    rows = []
    for item in buttons:
        if not isinstance(item, dict):
            continue
        title, url = item.get("text"), item.get("url")
        style = item.get("style")
        if not isinstance(title, str) or not isinstance(url, str):
            continue
        if style not in (None, "primary", "success", "danger"):
            style = None
        rows.append([InlineKeyboardButton(text=title[:64], url=url, style=style)])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def attach_comments_if_ready(
    bot: Any,
    channel_id: int,
    post_message_id: int,
    owner_id: int | None = None,
) -> bool:
    """Attach the discussion permalink only to posts owned by QeYsAr features."""
    settings = _settings()
    if not settings["enabled"] or not settings["auto_attach"]:
        return False
    store = DiscussionStore()
    link = store.get_comments_link(channel_id, post_message_id)
    if not link:
        return False

    project = ButtonProjectStore().get_by_telegram_post(channel_id, post_message_id)
    if project is not None:
        base_markup = build_project_keyboard(project)
        effective_owner_id = owner_id or project.get("owner_id")
    else:
        managed = store.get_managed_post(channel_id, post_message_id)
        if managed is None or (owner_id is not None and managed.get("owner_id") != owner_id):
            return False
        base_markup = _studio_keyboard(managed)
        effective_owner_id = managed.get("owner_id")

    language = "fa"
    if isinstance(effective_owner_id, int) and effective_owner_id > 0:
        language = LanguageService().get_language(effective_owner_id) or "fa"
    markup = append_comments_button(base_markup, link, language)
    try:
        await bot.edit_message_reply_markup(
            chat_id=channel_id,
            message_id=post_message_id,
            reply_markup=markup,
        )
        return True
    except TelegramAPIError:
        logger.exception(
            "Unable to attach discussion button to channel %s post %s",
            channel_id,
            post_message_id,
        )
        return False


@router.message(Command("discussion_setup"))
async def discussion_setup(message: Message, command: CommandObject) -> None:
    if not await _require_private(message):
        return
    user_id = message.from_user.id if message.from_user else 0
    channel_ref = (command.args or "").strip()
    if not channel_ref:
        await message.answer(
            "روش استفاده: <code>/discussion_setup @channel</code>",
            parse_mode="HTML",
        )
        return
    if not _settings()["enabled"]:
        await message.answer("مدیریت دیدگاه‌ها در تنظیمات کانال غیرفعال است.")
        return
    try:
        channel = await message.bot.get_chat(channel_ref)
        if _chat_type(channel) != "channel" or not isinstance(channel.id, int):
            raise ChannelAccessDenied("شناسه واردشده متعلق به کانال نیست.")
        access = await ChannelAccessService().verify_and_authorize(
            message.bot,
            channel.id,
            user_id,
        )
        linked_chat_id = getattr(channel, "linked_chat_id", None)
        if not isinstance(linked_chat_id, int) or linked_chat_id >= 0:
            await message.answer(
                "برای فعال‌کردن دیدگاه‌ها، ابتدا در تنظیمات کانال یک گروه Discussion متصل کن؛ "
                "سپس این دستور را دوباره اجرا کن."
            )
            return
        discussion = await message.bot.get_chat(linked_chat_id)
        if _chat_type(discussion) != "supergroup":
            raise ChannelAccessDenied("گروه متصل‌شده از نوع سوپرگروه معتبر نیست.")
        bot_info = await message.bot.get_me()
        bot_member = await message.bot.get_chat_member(
            chat_id=linked_chat_id,
            user_id=bot_info.id,
        )
        if _member_status(bot_member) not in {"creator", "administrator"}:
            await message.answer(
                "برای دریافت پیام‌های انتقال خودکار، ربات باید در گروه Discussion ادمین باشد."
            )
            return
        owner_id = access.get("owner_user_id", user_id)
        if isinstance(owner_id, bool) or not isinstance(owner_id, int) or owner_id <= 0:
            raise ChannelAccessDenied("مالک ثبت‌شده کانال معتبر نیست.")
        DiscussionStore().register_channel(
            channel_id=channel.id,
            discussion_group_id=linked_chat_id,
            owner_id=owner_id,
            registered_by_user_id=user_id,
            channel_title=str(getattr(channel, "title", None) or channel_ref),
            channel_username=getattr(channel, "username", None),
            discussion_group_title=str(getattr(discussion, "title", None) or linked_chat_id),
            discussion_group_username=getattr(discussion, "username", None),
        )
    except (ChannelAccessDenied, DiscussionError, TelegramAPIError, ValueError) as exc:
        await message.answer(f"راه‌اندازی دیدگاه‌ها انجام نشد: {exc}")
        return
    await message.answer(
        "✅ گروه Discussion تأیید و ثبت شد.\n\n"
        "برای پست‌های مدیریت‌شدهٔ جدید، پس از دریافت پیام انتقال خودکار تلگرام، "
        "دکمهٔ «دیدگاه‌ها» به کیبورد پست اضافه می‌شود.\n\n"
        "ربات باید در کانال مجوز ویرایش پیام و در گروه Discussion دسترسی ادمین داشته باشد."
    )


@router.message(Command("discussion_status"))
async def discussion_status(message: Message) -> None:
    if not await _require_private(message):
        return
    user_id = message.from_user.id if message.from_user else 0
    records = DiscussionStore().list_for_user(user_id)
    if not records:
        await message.answer(
            "هیچ گروه Discussion برای حساب شما ثبت نشده است.\n"
            "/discussion_setup @channel"
        )
        return
    lines = ["<b>گروه‌های Discussion ثبت‌شده</b>"]
    for item in records:
        channel = (
            item.get("channel_username")
            or item.get("channel_title")
            or item.get("channel_id")
        )
        group = item.get("discussion_group_username") or item.get("discussion_group_title")
        lines.append(f"• <b>{channel}</b> ↔ {group}")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("discussion_remove"))
async def discussion_remove(message: Message, command: CommandObject) -> None:
    if not await _require_private(message):
        return
    user_id = message.from_user.id if message.from_user else 0
    channel_ref = (command.args or "").strip()
    if not channel_ref:
        await message.answer(
            "روش استفاده: <code>/discussion_remove @channel</code>",
            parse_mode="HTML",
        )
        return
    try:
        channel = await message.bot.get_chat(channel_ref)
        if _chat_type(channel) != "channel" or not isinstance(channel.id, int):
            raise ChannelAccessDenied("شناسه واردشده متعلق به کانال نیست.")
        await ChannelAccessService().verify_and_authorize(message.bot, channel.id, user_id)
        removed = DiscussionStore().remove_channel(channel.id, user_id)
    except (ChannelAccessDenied, TelegramAPIError, ValueError) as exc:
        await message.answer(f"حذف ثبت محلی انجام نشد: {exc}")
        return
    await message.answer(
        "ثبت محلی گروه Discussion حذف شد. اتصال گروه به کانال در تنظیمات تلگرام تغییر نکرد."
        if removed
        else "برای این کانال تنظیمات Discussion ثبت‌شده‌ای پیدا نشد."
    )


@router.message(F.is_automatic_forward)
async def handle_automatic_discussion_forward(message: Message) -> None:
    if not _settings()["enabled"] or not _settings()["auto_attach"]:
        return
    origin = getattr(message, "forward_origin", None)
    source_chat = getattr(origin, "chat", None)
    channel_id = getattr(source_chat, "id", None)
    channel_message_id = getattr(origin, "message_id", None)
    discussion_group_id = getattr(getattr(message, "chat", None), "id", None)
    if not all(
        isinstance(value, int)
        for value in (channel_id, channel_message_id, discussion_group_id)
    ):
        return
    try:
        matched = DiscussionStore().record_automatic_forward(
            channel_id=channel_id,
            channel_message_id=channel_message_id,
            discussion_group_id=discussion_group_id,
            discussion_message_id=message.message_id,
        )
        if not matched:
            return
        project = ButtonProjectStore().get_by_telegram_post(channel_id, channel_message_id)
        if project is not None:
            await attach_comments_if_ready(message.bot, channel_id, channel_message_id)
            return
        managed = DiscussionStore().get_managed_post(channel_id, channel_message_id)
        if managed is not None:
            await attach_comments_if_ready(
                message.bot,
                channel_id,
                channel_message_id,
                int(managed.get("owner_id", 0)),
            )
    except Exception:
        logger.exception("Failed to process an automatic channel-to-discussion forward.")


__all__ = ["router", "attach_comments_if_ready"]
