from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.language_service import LanguageService
from bot.services.rich_html_media import send_rich_html_media
from bot.services.rich_html_validation import validate_rich_html
from bot.services.rich_message_service import build_rich_message
from bot.services.rich_published_posts import RichPublishedPostError, RichPublishedPostStore
from bot.states import RichPublishedPostStates

router = Router()
logger = logging.getLogger(__name__)


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _private(message: Message) -> bool:
    return getattr(message.chat.type, "value", message.chat.type) == "private"


def _post_keyboard(chat_id: int, message_id: int, language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ ویرایش پست" if language == "fa" else "✏️ Edit post",
                    callback_data=f"richposts:edit:{chat_id}:{message_id}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🗑 حذف پست" if language == "fa" else "🗑 Delete post",
                    callback_data=f"richposts:delete:{chat_id}:{message_id}",
                    style="danger",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ فهرست پست‌ها" if language == "fa" else "⬅️ Post list",
                    callback_data="richposts:list",
                )
            ],
        ]
    )


def _list_keyboard(records: list[dict], language: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in records[:30]:
        chat_id = item.get("chat_id")
        message_id = item.get("message_id")
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or isinstance(message_id, bool)
            or not isinstance(message_id, int)
        ):
            continue
        label = str(item.get("channel_title") or chat_id).replace("\n", " ")[:32]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📢 {label} · #{message_id}",
                    callback_data=f"richposts:view:{chat_id}:{message_id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ ساخت پست HTML" if language == "fa" else "✍️ New HTML post",
                callback_data="richpost:begin",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _parse_target(data: str | None) -> tuple[int, int]:
    parts = (data or "").split(":")
    if len(parts) != 4:
        raise ValueError("Invalid post reference.")
    chat_id = int(parts[-2])
    message_id = int(parts[-1])
    if chat_id >= 0 or message_id <= 0:
        raise ValueError("Invalid post reference.")
    return chat_id, message_id


async def _authorized_record(bot, user_id: int, chat_id: int, message_id: int) -> dict:
    item = RichPublishedPostStore().get(chat_id, message_id)
    if item is None:
        raise RichPublishedPostError("این پست در فهرست مدیریت پیدا نشد.")
    await ChannelAccessService().verify_and_authorize(bot, chat_id, user_id)
    return item


async def _show_list(message: Message, user_id: int, language: str, *, edit: bool = False) -> None:
    channels = ChannelOwnershipStore().list_for_user(user_id)
    channel_ids = {
        item["chat_id"]
        for item in channels
        if isinstance(item.get("chat_id"), int) and not isinstance(item.get("chat_id"), bool)
    }
    records = RichPublishedPostStore().list_for_channels(channel_ids)
    allowed: list[dict] = []
    for item in records:
        chat_id = item.get("chat_id")
        message_id = item.get("message_id")
        if not isinstance(chat_id, int) or not isinstance(message_id, int):
            continue
        try:
            await ChannelAccessService().verify_and_authorize(
                message.bot, chat_id, user_id
            )
        except ChannelAccessDenied:
            continue
        allowed.append(item)
    if not allowed:
        text = (
            "<h2>هنوز پست HTML قابل مدیریتی ثبت نشده است.</h2>"
            "<p>پست‌هایی که از این پس با /richpost منتشر کنی، در این فهرست ثبت می‌شوند.</p>"
            if language == "fa"
            else "<h2>No manageable HTML posts have been recorded yet.</h2>"
            "<p>Posts published with /richpost from now on will appear here.</p>"
        )
    else:
        text = (
            f"<h2>مدیریت پست‌های HTML</h2><p>{len(allowed)} پست قابل مدیریت پیدا شد.</p>"
            if language == "fa"
            else f"<h2>HTML post manager</h2><p>{len(allowed)} manageable post(s) found.</p>"
        )
    markup = _list_keyboard(allowed, language)
    if edit:
        await message.edit_text(
            rich_message=build_rich_message(text, language), reply_markup=markup
        )
    else:
        await message.answer_rich(
            rich_message=build_rich_message(text, language), reply_markup=markup
        )


@router.message(Command("richposts"))
async def rich_posts_command(message: Message) -> None:
    if message.from_user is None or not _private(message):
        return
    await _show_list(message, message.from_user.id, _language(message.from_user.id))


@router.callback_query(F.data == "richposts:list")
async def rich_posts_list_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    if not isinstance(callback.message, Message):
        return
    if not _private(callback.message):
        return
    await _show_list(
        callback.message, callback.from_user.id, _language(callback.from_user.id), edit=True
    )


@router.callback_query(F.data.startswith("richposts:view:"))
async def rich_posts_view(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    if not _private(callback.message):
        return
    language = _language(callback.from_user.id)
    try:
        chat_id, message_id = _parse_target(callback.data)
        item = await _authorized_record(
            callback.bot, callback.from_user.id, chat_id, message_id
        )
    except (ValueError, ChannelAccessDenied, RichPublishedPostError) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    title = str(item.get("channel_title") or chat_id)
    text = (
        f"<h2>مدیریت پست #{message_id}</h2><p>کانال: {title}</p>"
        f"<p>شناسه پیام: <code>{message_id}</code></p>"
        if language == "fa"
        else f"<h2>Manage post #{message_id}</h2><p>Channel: {title}</p>"
        f"<p>Message ID: <code>{message_id}</code></p>"
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(text, language),
        reply_markup=_post_keyboard(chat_id, message_id, language),
    )


@router.callback_query(F.data.startswith("richposts:edit:"))
async def rich_posts_edit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    if not _private(callback.message):
        return
    language = _language(callback.from_user.id)
    try:
        chat_id, message_id = _parse_target(callback.data)
        await _authorized_record(callback.bot, callback.from_user.id, chat_id, message_id)
    except (ValueError, ChannelAccessDenied, RichPublishedPostError) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    await state.clear()
    await state.update_data(
        rich_posts_chat_id=chat_id,
        rich_posts_message_id=message_id,
    )
    await state.set_state(RichPublishedPostStates.waiting_for_replacement_html)
    prompt = (
        "<h2>ویرایش پست HTML</h2><p>نسخه کامل و جدید HTML را ارسال کن. "
        "پس از انتشار نسخه جدید، نسخه قبلی حذف می‌شود.</p>"
        if language == "fa"
        else "<h2>Edit HTML post</h2><p>Send the complete replacement HTML. "
        "After the new version is published, the previous version will be deleted.</p>"
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(prompt, language),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="❌ لغو" if language == "fa" else "❌ Cancel",
                    callback_data="richposts:list",
                    style="danger",
                )]
            ]
        ),
    )


@router.message(RichPublishedPostStates.waiting_for_replacement_html)
async def receive_rich_posts_replacement(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not message.text or not _private(message):
        return
    language = _language(message.from_user.id)
    data = await state.get_data()
    chat_id = data.get("rich_posts_chat_id")
    old_message_id = data.get("rich_posts_message_id")
    if (
        isinstance(chat_id, bool)
        or not isinstance(chat_id, int)
        or chat_id >= 0
        or isinstance(old_message_id, bool)
        or not isinstance(old_message_id, int)
        or old_message_id <= 0
    ):
        await state.clear()
        await message.answer(
            "درخواست ویرایش منقضی شده است."
            if language == "fa"
            else "Edit request expired."
        )
        return
    try:
        html_content = validate_rich_html(message.text)
        item = await _authorized_record(message.bot, message.from_user.id, chat_id, old_message_id)
        sent = await message.bot.send_rich_message(
            chat_id=chat_id,
            rich_message=build_rich_message(html_content, language),
        )
        new_ids = [sent.message_id] if isinstance(getattr(sent, "message_id", None), int) else []
        attachments = item.get("attachments", [])
        if attachments:
            media_messages = await send_rich_html_media(
                message.bot, chat_id, attachments, return_all=True
            )
            new_ids.extend(
                media.message_id
                for media in media_messages
                if isinstance(getattr(media, "message_id", None), int)
            )
        if not new_ids:
            raise RichPublishedPostError("Telegram did not return the new message ID.")
        old_ids = item.get("message_ids", [old_message_id])
        if not isinstance(old_ids, list):
            old_ids = [old_message_id]
        try:
            for old_id in old_ids:
                if isinstance(old_id, int) and not isinstance(old_id, bool):
                    await message.bot.delete_message(chat_id=chat_id, message_id=old_id)
        except TelegramAPIError:
            logger.exception("Could not remove the previous HTML post after replacement.")
            for new_id in new_ids:
                try:
                    await message.bot.delete_message(chat_id=chat_id, message_id=new_id)
                except TelegramAPIError:
                    logger.exception("Could not roll back a replacement HTML message.")
            raise RichPublishedPostError(
                "نسخه جدید ارسال شد اما حذف نسخه قبلی کامل نشد؛ "
                "برای جلوگیری از ثبت ناقص، دوباره تلاش کن."
            ) from None
        RichPublishedPostStore().replace(
            chat_id,
            old_message_id,
            html_content=html_content,
            message_ids=new_ids,
            attachments=attachments if isinstance(attachments, list) else [],
        )
    except (ValueError, TypeError, ChannelAccessDenied, RichPublishedPostError) as exc:
        await message.answer(f"⛔ {exc}")
        return
    except TelegramAPIError:
        logger.exception("Unable to publish replacement HTML post.")
        await message.answer(
            "ویرایش انجام نشد؛ نسخه قبلی حفظ شد." if language == "fa"
            else "Edit failed; the previous post was kept."
        )
        return
    await state.clear()
    await message.answer(
        "✅ نسخه جدید پست منتشر و نسخه قبلی حذف شد." if language == "fa"
        else "✅ The replacement was published and the previous post was deleted."
    )


@router.callback_query(F.data.startswith("richposts:delete:"))
async def rich_posts_delete_prompt(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    if not _private(callback.message):
        return
    language = _language(callback.from_user.id)
    try:
        chat_id, message_id = _parse_target(callback.data)
        await _authorized_record(callback.bot, callback.from_user.id, chat_id, message_id)
    except (ValueError, ChannelAccessDenied, RichPublishedPostError) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    prompt = (
        "<h2>حذف این پست؟</h2>"
        "<p>این کار پیام اصلی و رسانه‌های پیوست‌شده را از کانال حذف می‌کند.</p>"
        if language == "fa"
        else (
            "<h2>Delete this post?</h2>"
            "<p>This removes the main message and its attached media from the channel.</p>"
        )
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(prompt, language),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="🗑 تأیید حذف" if language == "fa" else "🗑 Confirm delete",
                    callback_data=f"richposts:confirmdelete:{chat_id}:{message_id}",
                    style="danger",
                )],
                [InlineKeyboardButton(
                    text="بازگشت" if language == "fa" else "Back",
                    callback_data=f"richposts:view:{chat_id}:{message_id}",
                )],
            ]
        ),
    )


@router.callback_query(F.data.startswith("richposts:confirmdelete:"))
async def rich_posts_delete_confirm(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    if not _private(callback.message):
        return
    language = _language(callback.from_user.id)
    try:
        chat_id, message_id = _parse_target(callback.data)
        item = await _authorized_record(callback.bot, callback.from_user.id, chat_id, message_id)
        message_ids = item.get("message_ids", [message_id])
        if not isinstance(message_ids, list):
            message_ids = [message_id]
        for target_id in message_ids:
            if isinstance(target_id, int) and not isinstance(target_id, bool):
                await callback.bot.delete_message(chat_id=chat_id, message_id=target_id)
        RichPublishedPostStore().remove(chat_id, message_id)
    except (ValueError, ChannelAccessDenied, RichPublishedPostError) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    except TelegramAPIError:
        logger.exception("Unable to delete all messages belonging to an HTML post.")
        await callback.message.answer(
            "حذف کامل نشد؛ رکورد مدیریت حفظ شد تا دوباره تلاش کنی."
            if language == "fa"
            else "Deletion was incomplete; the management record was kept for retry."
        )
        return
    await callback.message.edit_text(
        rich_message=build_rich_message(
            "<h2>✅ پست حذف شد.</h2>" if language == "fa" else "<h2>✅ Post deleted.</h2>",
            language,
        ),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="فهرست پست‌ها" if language == "fa" else "Post list",
                    callback_data="richposts:list",
                )]
            ]
        ),
    )


__all__ = ["router"]
