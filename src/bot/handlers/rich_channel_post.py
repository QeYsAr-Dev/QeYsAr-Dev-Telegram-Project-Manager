from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.language_service import LanguageService
from bot.services.plan_service import is_qdiamond_active
from bot.services.rich_html_media import (
    MAX_RICH_HTML_ATTACHMENTS,
    extract_rich_html_media,
    send_rich_html_media,
)
from bot.services.rich_html_validation import (
    validate_rich_html,
)
from bot.services.rich_message_service import build_rich_message
from bot.services.rich_published_posts import RichPublishedPostError, RichPublishedPostStore
from bot.states import RichChannelPostStates

router = Router()
logger = logging.getLogger(__name__)


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _has_rich_html_access(user_id: int) -> bool:
    """The configured Q BUTTON owner can test HTML without a paid subscription."""
    from bot.services.qdiamond_tiers import is_owner

    return is_owner(user_id) or is_qdiamond_active(user_id)


def _locked_text(language: str) -> str:
    return (
        "🔒 انتشار HTML پیشرفته به اشتراک فعال Q Diamond نیاز دارد."
        if language == "fa"
        else "🔒 Advanced HTML publishing requires an active Q Diamond subscription."
    )


def _is_private(message: Message) -> bool:
    return getattr(message.chat.type, "value", message.chat.type) == "private"


def _channel_keyboard(channels: list[dict], language: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in channels[:80]:
        chat_id = item.get("chat_id")
        if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id >= 0:
            continue
        label = str(item.get("title") or chat_id).replace("\n", " ")[:48]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📢 {label}",
                    callback_data=f"richpost:channel:{chat_id}",
                    style="primary",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به داشبورد" if language == "fa" else "⬅️ Back to dashboard",
                callback_data="dashboard:home",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _draft_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ تأیید و انتشار" if language == "fa" else "✅ Confirm and publish",
                    callback_data="richpost:confirm",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📎 افزودن رسانه" if language == "fa" else "📎 Attach media",
                    callback_data="richpost:media:add",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✏️ ویرایش HTML" if language == "fa" else "✏️ Edit HTML",
                    callback_data="richpost:edit",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="❌ لغو" if language == "fa" else "❌ Cancel",
                    callback_data="richpost:cancel",
                    style="danger",
                ),
            ],
        ]
    )


def _cancel_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ لغو عملیات" if language == "fa" else "❌ Cancel",
                    callback_data="richpost:cancel",
                    style="danger",
                )
            ]
        ]
    )


def _format_help(language: str) -> str:
    tags = (
        "h1-h6, p, b/strong, i/em, u/ins, s/strike/del, tg-spoiler, mark, "
        "sub, sup, a, code, pre, blockquote, expandable blockquote, aside/cite, "
        "details/summary, hr, br, ul/ol/li و table/thead/tbody/tr/th/td"
    )
    sample = (
        "&lt;h2&gt;عنوان پیام&lt;/h2&gt;\n"
        "&lt;p&gt;متن با &lt;b&gt;تأکید&lt;/b&gt; و "
        "&lt;tg-spoiler&gt;بخش مخفی&lt;/tg-spoiler&gt;.&lt;/p&gt;\n"
        "&lt;blockquote expandable&gt;نقل‌قول بازشونده&lt;/blockquote&gt;\n"
        '&lt;pre&gt;&lt;code class="language-python"&gt;'
        "print('QeYsAr')&lt;/code&gt;&lt;/pre&gt;\n"
        '&lt;a href="https://t.me/QeYsAr_Dev"&gt;کانال سازنده&lt;/a&gt;'
    )
    if language == "fa":
        return (
            "<h2>✍️ نویسنده پیام HTML</h2>"
            "<p>کد HTML پیام را در یک پیام متنی ارسال کن. ابتدا پیش‌نمایش ساخته می‌شود؛ "
            "تا وقتی «تأیید و انتشار» را نزنی، چیزی در کانال منتشر نمی‌شود.</p>"
            f"<blockquote><p><b>قالب‌بندی‌های قابل استفاده:</b> {tags}</p></blockquote>"
            "<p><b>نمونه:</b></p>"
            f"<pre>{sample}</pre>"
            "<p>تگ‌ها باید درست بسته شوند. ویژگی‌های HTML و لینک‌های نامعتبر رد می‌شوند. "
            "حداکثر حجم ورودی ۳۲۷۶۸ بایت است. "
            "برای مدیریت پست‌های منتشرشده /richposts را اجرا کن.</p>"
        )
    return (
        "<h2>✍️ HTML message composer</h2>"
        "<p>Send the HTML source as one text message. A preview is shown first; "
        "nothing is published until you press Confirm and publish.</p>"
        f"<blockquote><p><b>Available formatting:</b> {tags}</p></blockquote>"
        "<p><b>Example:</b></p>"
        f"<pre>{sample}</pre>"
        "<p>Tags must be balanced. Unsupported HTML attributes and unsafe links are rejected. "
        "Maximum input size is 32768 bytes.</p>"
    )


async def _begin_picker(
    message: Message,
    state: FSMContext,
    user_id: int,
    language: str,
    *,
    edit: bool,
) -> None:
    if not _is_private(message):
        await message.answer(
            "این ابزار را در گفتگوی خصوصی ربات اجرا کن."
            if language == "fa"
            else "Please use this tool in the bot's private chat."
        )
        return
    if not _has_rich_html_access(user_id):
        await message.answer(_locked_text(language))
        return

    await state.clear()
    channels = ChannelOwnershipStore().list_for_user(user_id)
    if not channels:
        text = (
            "ابتدا کانال را با حساب Creator از مسیر ساخت دکمه جدید در Q BUTTON ثبت کن."
            if language == "fa"
            else "First register the channel as its Telegram Creator through Create New Buttons."
        )
        if edit:
            await message.edit_text(text)
        else:
            await message.answer(text)
        return

    heading = (
        "<h2>انتخاب کانال مقصد</h2><p>پیام HTML در کدام کانال منتشر شود؟</p>"
        if language == "fa"
        else "<h2>Choose destination channel</h2><p>Where should the HTML message be published?</p>"
    )
    markup = _channel_keyboard(channels, language)
    rich_message = build_rich_message(heading, language)
    if edit:
        await message.edit_text(rich_message=rich_message, reply_markup=markup)
    else:
        await message.answer_rich(rich_message=rich_message, reply_markup=markup)


@router.message(Command("richpost"))
async def rich_post_command(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    await _begin_picker(
        message,
        state,
        message.from_user.id,
        _language(message.from_user.id),
        edit=False,
    )


@router.callback_query(F.data == "richpost:begin")
async def begin_rich_post(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    user_id = callback.from_user.id
    await _begin_picker(
        callback.message,
        state,
        user_id,
        _language(user_id),
        edit=True,
    )


@router.callback_query(F.data.startswith("richpost:channel:"))
async def choose_rich_post_channel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    user_id = callback.from_user.id
    language = _language(user_id)
    if not _is_private(callback.message):
        await callback.message.answer(
            "این ابزار فقط در گفتگوی خصوصی قابل استفاده است."
            if language == "fa"
            else "This tool is available only in a private chat."
        )
        return
    if not _has_rich_html_access(user_id):
        await callback.message.answer(_locked_text(language))
        return

    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
        channels = ChannelOwnershipStore().list_for_user(user_id)
        if not any(item.get("chat_id") == chat_id for item in channels):
            raise ChannelAccessDenied("This channel is not assigned to this Q BUTTON user.")
        await ChannelAccessService().verify_can_post(callback.bot, chat_id, user_id)
    except (ValueError, ChannelAccessDenied) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return

    await state.clear()
    await state.update_data(chat_id=chat_id)
    await state.set_state(RichChannelPostStates.waiting_for_html)
    try:
        await callback.message.edit_text(
            rich_message=build_rich_message(_format_help(language), language),
            reply_markup=_cancel_keyboard(language),
        )
    except (TelegramAPIError, ValueError, TypeError):
        logger.exception("Unable to show the rich HTML composer prompt.")
        await callback.message.answer(
            "نمایش راهنمای HTML انجام نشد. دوباره /richpost را اجرا کن."
            if language == "fa"
            else "Could not display the HTML guide. Start again with /richpost."
        )
        await state.clear()


@router.message(RichChannelPostStates.waiting_for_html)
async def receive_rich_post_html(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not message.text or not _is_private(message):
        return
    user_id = message.from_user.id
    language = _language(user_id)
    if not _has_rich_html_access(user_id):
        await state.clear()
        await message.answer(_locked_text(language))
        return

    data = await state.get_data()
    chat_id = data.get("chat_id")
    if isinstance(chat_id, bool) or not isinstance(chat_id, int) or chat_id >= 0:
        await state.clear()
        await message.answer(
            "درخواست منقضی شده است. دوباره /richpost را اجرا کن."
            if language == "fa"
            else "The request expired. Start again with /richpost."
        )
        return

    try:
        html_content = validate_rich_html(message.text)
        await ChannelAccessService().verify_can_post(message.bot, chat_id, user_id)
        preview = build_rich_message(html_content, language)
        await message.answer_rich(
            rich_message=preview,
            reply_markup=_draft_keyboard(language),
        )
    except (ValueError, TypeError) as exc:
        await message.answer(
            (f"HTML قابل قبول نیست: {exc}\n\nکد را اصلاح و دوباره ارسال کن.")
            if language == "fa"
            else f"HTML is not valid: {exc}\n\nPlease revise and send it again."
        )
        return
    except ChannelAccessDenied as exc:
        await message.answer(f"⛔ {exc}")
        await state.clear()
        return
    except TelegramAPIError:
        logger.exception("Telegram rejected the rich HTML preview.")
        await message.answer(
            "تلگرام نتوانست این HTML را نمایش دهد. تگ‌های پشتیبانی‌شده را بررسی کن."
            if language == "fa"
            else "Telegram could not render this HTML. Check the supported tags."
        )
        return

    current_data = await state.get_data()
    media_items = current_data.get("media_items", [])
    if not isinstance(media_items, list):
        media_items = []
    await state.update_data(html_content=html_content, media_items=media_items)
    await state.set_state(RichChannelPostStates.waiting_for_confirmation)




async def _clear_media_preview(bot, chat_id: int, message_ids: list) -> None:
    """Remove temporary media preview messages from the private composer chat."""
    for message_id in message_ids:
        if isinstance(message_id, bool) or not isinstance(message_id, int):
            continue
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except TelegramAPIError:
            logger.debug("Unable to remove temporary rich media preview %s.", message_id)

def _media_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ پایان افزودن رسانه" if language == "fa" else "✅ Done attaching media",
                    callback_data="richpost:media:done",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ لغو" if language == "fa" else "❌ Cancel",
                    callback_data="richpost:cancel",
                    style="danger",
                )
            ],
        ]
    )


@router.callback_query(
    RichChannelPostStates.waiting_for_confirmation,
    F.data == "richpost:media:add",
)
async def begin_rich_post_media(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    if not _has_rich_html_access(callback.from_user.id):
        await state.clear()
        await callback.message.answer(_locked_text(language))
        return
    await state.set_state(RichChannelPostStates.waiting_for_media)
    prompt = (
        "عکس، ویدئو، GIF، فایل صوتی، ویس یا سند را ارسال کن. "
        "حداکثر ۱۰ رسانه؛ سپس «پایان افزودن رسانه» را بزن."
        if language == "fa"
        else (
            "Send photos, videos, GIFs, audio, voice messages or documents "
            "(up to 10), then press Done."
        )
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(f"<p>{prompt}</p>", language),
        reply_markup=_media_keyboard(language),
    )


@router.message(RichChannelPostStates.waiting_for_media)
async def receive_rich_post_media(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not _is_private(message):
        return
    language = _language(message.from_user.id)
    item = extract_rich_html_media(message)
    if item is None:
        await message.answer(
            (
                "این نوع فایل پشتیبانی نمی‌شود؛ رسانه را به‌صورت عکس، ویدئو، "
                "GIF، صوت، ویس یا سند بفرست."
            )
            if language == "fa"
            else "Unsupported media. Send a photo, video, GIF, audio, voice message or document."
        )
        return
    data = await state.get_data()
    attachments = data.get("media_items", [])
    if not isinstance(attachments, list):
        attachments = []
    if len(attachments) >= MAX_RICH_HTML_ATTACHMENTS:
        await message.answer(
            f"حداکثر {MAX_RICH_HTML_ATTACHMENTS} رسانه قابل افزودن است."
            if language == "fa"
            else f"You can attach up to {MAX_RICH_HTML_ATTACHMENTS} media items."
        )
        return
    attachments.append(item)
    await state.update_data(media_items=attachments)
    await message.answer(
        (
            f"رسانه {len(attachments)} از {MAX_RICH_HTML_ATTACHMENTS} اضافه شد. "
            "برای ادامه، رسانه بعدی را بفرست یا «پایان افزودن رسانه» را بزن."
        )
        if language == "fa"
        else (
            f"Media {len(attachments)} of {MAX_RICH_HTML_ATTACHMENTS} attached. "
            "Send another item or press Done."
        )
    )


@router.callback_query(
    RichChannelPostStates.waiting_for_media,
    F.data == "richpost:media:done",
)
async def finish_rich_post_media(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    data = await state.get_data()
    html_content = data.get("html_content")
    attachments = data.get("media_items", [])
    if not isinstance(html_content, str) or not html_content.strip():
        await state.clear()
        await callback.message.answer(
            "پیش‌نویس HTML پیدا نشد؛ دوباره /richpost را اجرا کن."
            if language == "fa"
            else "HTML draft not found. Start /richpost again."
        )
        return
    await state.set_state(RichChannelPostStates.waiting_for_confirmation)
    count = len(attachments) if isinstance(attachments, list) else 0
    suffix = (
        f"\n<p>📎 رسانه‌های پیوست‌شده: {count}</p>"
        if language == "fa"
        else f"\n<p>📎 Attached media: {count}</p>"
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(html_content + suffix, language),
        reply_markup=_draft_keyboard(language),
    )

    previous_preview_ids = data.get("media_preview_message_ids", [])
    if isinstance(previous_preview_ids, list):
        await _clear_media_preview(
            callback.bot,
            callback.message.chat.id,
            previous_preview_ids,
        )

    preview_ids = []
    if isinstance(attachments, list) and attachments:
        try:
            preview_messages = await send_rich_html_media(
                callback.bot,
                callback.message.chat.id,
                attachments,
                return_all=True,
            )
            preview_ids = [
                item.message_id
                for item in preview_messages
                if isinstance(getattr(item, "message_id", None), int)
                and not isinstance(item.message_id, bool)
            ]
        except (TelegramAPIError, ValueError, TypeError):
            logger.exception("Unable to display rich media draft preview.")
            await callback.message.answer(
                "پیش‌نمایش رسانه‌ها نمایش داده نشد؛ می‌توانی دوباره تلاش کنی یا انتشار را ادامه بدهی."
                if language == "fa"
                else "Media preview could not be displayed. You can retry or continue publishing."
            )

    await state.update_data(media_preview_message_ids=preview_ids)


@router.callback_query(
    RichChannelPostStates.waiting_for_confirmation,
    F.data == "richpost:edit",
)
async def edit_rich_post(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    if not _has_rich_html_access(callback.from_user.id):
        await state.clear()
        await callback.message.answer(_locked_text(language))
        return
    await state.set_state(RichChannelPostStates.waiting_for_html)
    prompt = (
        "نسخه اصلاح‌شده HTML را بفرست؛ تا تأیید نهایی چیزی منتشر نمی‌شود."
        if language == "fa"
        else "Send the revised HTML. Nothing is published until you confirm."
    )
    await callback.message.edit_text(
        rich_message=build_rich_message(f"<p>{prompt}</p>", language),
        reply_markup=_cancel_keyboard(language),
    )


@router.callback_query(F.data == "richpost:cancel")
async def cancel_rich_post(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    if isinstance(callback.message, Message):
        preview_ids = data.get("media_preview_message_ids", [])
        if isinstance(preview_ids, list):
            await _clear_media_preview(
                callback.bot,
                callback.message.chat.id,
                preview_ids,
            )
    await state.clear()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    text = "انتشار پیام لغو شد." if language == "fa" else "HTML publishing was cancelled."
    await callback.message.edit_text(
        rich_message=build_rich_message(f"<p>{text}</p>", language),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=(
                            "✍️ ساخت پیام HTML جدید"
                            if language == "fa"
                            else "✍️ Compose another HTML post"
                        ),
                        callback_data="richpost:begin",
                        style="primary",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="بازگشت به داشبورد" if language == "fa" else "Back to dashboard",
                        callback_data="dashboard:home",
                        style="danger",
                    )
                ],
            ]
        ),
    )


@router.callback_query(
    RichChannelPostStates.waiting_for_confirmation,
    F.data == "richpost:confirm",
)
async def confirm_rich_post(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    user_id = callback.from_user.id
    language = _language(user_id)
    if not _has_rich_html_access(user_id):
        await state.clear()
        await callback.message.answer(_locked_text(language))
        return

    data = await state.get_data()
    chat_id = data.get("chat_id")
    html_content = data.get("html_content")
    if (
        isinstance(chat_id, bool)
        or not isinstance(chat_id, int)
        or chat_id >= 0
        or not isinstance(html_content, str)
        or not html_content.strip()
    ):
        await state.clear()
        await callback.message.answer(
            "پیش‌نویس پیدا نشد. دوباره /richpost را اجرا کن."
            if language == "fa"
            else "Draft not found. Start again with /richpost."
        )
        return

    preview_ids = data.get("media_preview_message_ids", [])
    if isinstance(preview_ids, list):
        await _clear_media_preview(
            callback.bot,
            callback.message.chat.id,
            preview_ids,
        )

    try:
        html_content = validate_rich_html(html_content)
        record = await ChannelAccessService().verify_can_post(
            callback.bot,
            chat_id,
            user_id,
        )
        sent = await callback.bot.send_rich_message(
            chat_id=chat_id,
            rich_message=build_rich_message(html_content, language),
        )
        attachments = data.get("media_items", [])
        published_message_ids = []
        main_message_id = getattr(sent, "message_id", None)
        if isinstance(main_message_id, int) and not isinstance(main_message_id, bool):
            published_message_ids.append(main_message_id)
        if attachments:
            if not isinstance(attachments, list):
                raise ValueError("Invalid media attachment list.")
            media_messages = await send_rich_html_media(
                callback.bot, chat_id, attachments, return_all=True
            )
            published_message_ids.extend(
                item.message_id
                for item in media_messages
                if isinstance(getattr(item, "message_id", None), int)
                and not isinstance(item.message_id, bool)
            )
        if isinstance(main_message_id, int) and not isinstance(main_message_id, bool):
            RichPublishedPostStore().save(
                chat_id=chat_id,
                message_id=main_message_id,
                author_user_id=user_id,
                html_content=html_content,
                message_ids=published_message_ids or [main_message_id],
                attachments=attachments if isinstance(attachments, list) else [],
                channel_title=str(record.get("title") or ""),
                channel_username=record.get("username"),
            )
    except (ChannelAccessDenied, RichPublishedPostError, ValueError, TypeError) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    except TelegramAPIError:
        logger.exception("Unable to publish Q Diamond rich channel message.")
        await callback.message.answer(
            "انتشار انجام نشد. مجوز can_post_messages ربات و سازگاری HTML را بررسی کن."
            if language == "fa"
            else "Publishing failed. Check the bot's can_post_messages right and the HTML."
        )
        return

    await state.clear()
    message_id = getattr(sent, "message_id", None)
    username = record.get("username") if isinstance(record, dict) else None
    if isinstance(message_id, int):
        post_reference = (
            f"<p>شناسه پیام: <code>{message_id}</code></p>"
            if language == "fa"
            else (f"<p>Message ID: <code>{message_id}</code></p>")
        )
    else:
        post_reference = ""
    if isinstance(username, str) and username and isinstance(message_id, int):
        post_reference += (
            f'<p><a href="https://t.me/{username}/{message_id}">مشاهده پست منتشرشده</a></p>'
            if language == "fa"
            else f'<p><a href="https://t.me/{username}/{message_id}">Open published post</a></p>'
        )
    result = (
        "<h2>✅ پیام HTML در کانال منتشر شد.</h2>"
        if language == "fa"
        else "<h2>✅ HTML message published to the channel.</h2>"
    ) + post_reference
    await callback.message.edit_text(
        rich_message=build_rich_message(result, language),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=(
                            "✍️ ساخت پیام HTML جدید"
                            if language == "fa"
                            else "✍️ Compose another HTML post"
                        ),
                        callback_data="richpost:begin",
                        style="primary",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="بازگشت به داشبورد" if language == "fa" else "Back to dashboard",
                        callback_data="dashboard:home",
                        style="danger",
                    )
                ],
            ]
        ),
    )


__all__ = ["router"]
