from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.features.media_studio import _allowed as media_allowed
from bot.features.media_studio import _assets
from bot.features.rich_media_service import (
    RichMediaAttachmentStore,
    RichMediaLimitError,
    effective_media_limit,
)
from bot.services.rich_message_studio import RichMessageStudioStore

router = Router(name="rich_media_handlers")
logger = logging.getLogger(__name__)


class RichMediaHandlerStates(StatesGroup):
    waiting_for_photo_caption = State()
    waiting_for_photo_credit = State()
    waiting_for_audio_title = State()
    waiting_for_audio_performer = State()


def _manager_keyboard(
    draft_id: str,
    assets: list[dict[str, Any]],
    attached: list[dict[str, Any]],
    *,
    language: str,
    limit: int,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    attached_ids = {item["asset_id"] for item in attached}
    rows: list[list[InlineKeyboardButton]] = []
    for asset in assets:
        asset_id = asset.get("id")
        kind = asset.get("kind")
        if not isinstance(asset_id, str) or asset_id in attached_ids:
            continue
        label = f"➕ {kind} · {asset_id[:8]}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label[:64],
                    callback_data=f"rmi:add:{draft_id}:{asset_id}",
                    style="success",
                )
            ]
        )
    for index, item in enumerate(attached):
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"🗑 حذف {item['kind']} · {index + 1}"
                        if fa
                        else f"🗑 Remove {item['kind']} · {index + 1}"
                    ),
                    callback_data=f"rmi:remove:{draft_id}:{index}",
                    style="danger",
                )
            ]
        )
        kind = item.get("kind")
        if kind in {"photo", "video", "animation", "audio", "voice"}:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="📝 ویرایش توضیح" if fa else "📝 Edit caption",
                        callback_data=f"rmi:caption:{draft_id}:{index}",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text="🏷 ویرایش منبع" if fa else "🏷 Edit credit",
                        callback_data=f"rmi:credit:{draft_id}:{index}",
                        style="primary",
                    ),
                ]
            )
        if kind == "audio":
            rows.append(
                [
                    InlineKeyboardButton(
                        text="🎵 ویرایش عنوان" if fa else "🎵 Edit title",
                        callback_data=f"rmi:title:{draft_id}:{index}",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text="🎤 ویرایش اجراکننده" if fa else "🎤 Edit performer",
                        callback_data=f"rmi:performer:{draft_id}:{index}",
                        style="primary",
                    ),
                ]
            )
        if kind in {"photo", "video", "animation"}:
            spoiler_enabled = item.get("has_spoiler") is True
            rows.append(
                [
                    InlineKeyboardButton(
                        text=(
                            ("🙈 اسپویلر روشن" if fa else "🙈 Spoiler on")
                            if spoiler_enabled
                            else ("👁 اسپویلر خاموش" if fa else "👁 Spoiler off")
                        ),
                        callback_data=f"rmi:spoiler:{draft_id}:{index}",
                        style="success" if spoiler_enabled else "primary",
                    )
                ]
            )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔄 بارگذاری دوباره" if fa else "🔄 Refresh library",
                callback_data=f"studio:media:{draft_id}",
                style="primary",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به پیش‌نویس" if fa else "⬅️ Back to draft",
                callback_data=f"studio:open:{draft_id}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _manager_text(
    language: str,
    attached: list[dict[str, Any]],
    available_count: int,
    limit: int,
) -> str:
    if language == "fa":
        return (
            "🖼 رسانه‌های این پیش‌نویس\n\n"
            f"رسانه متصل‌شده: {len(attached)} از {limit}\n"
            f"رسانه موجود در کتابخانه: {available_count}\n\n"
            "برای افزودن، یک رسانه آزاد انتخاب کن. "
            "برای عکس، ویدئو، GIF، فایل صوتی و پیام صوتی توضیح و منبع داری؛ "
            "برای Audio عنوان و اجراکننده هم قابل تنظیم است. "
            "اسپویلر فقط برای رسانه تصویری فعال است.\n"
            "برای بارگذاری رسانه جدید از /media_add استفاده کن."
        )
    return (
        "🖼 Draft media\n\n"
        f"Attached: {len(attached)} of {limit}\n"
        f"Available in library: {available_count}\n\n"
        "Choose an available asset to attach it. "
        "Photos, videos, GIFs, audio and voice support captions and credits. "
        "Audio also supports title and performer; document handling stays compatible.\n"
        "To upload a new asset first, use /media_add."
    )


async def _render_manager(callback: CallbackQuery, draft_id: str) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    user_id = callback.from_user.id
    language = "fa"
    try:
        from bot.services.language_service import LanguageService

        language = LanguageService().get_language(user_id) or "fa"
        draft = RichMessageStudioStore().get_draft(user_id, draft_id)
        if draft is None:
            await callback.answer(
                "پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True
            )
            return
        if not media_allowed(user_id):
            await callback.answer(
                "Media Studio در پلن فعلی فعال نیست.", show_alert=True
            )
            return
        assets = [item for item in _assets() if item.get("owner_id") == user_id]
        attached = RichMediaAttachmentStore().list_for_draft(user_id, draft_id)
        limit = effective_media_limit(user_id)
        keyboard = _manager_keyboard(
            draft_id,
            assets,
            attached,
            language=language,
            limit=limit,
        )
        await callback.message.edit_text(
            _manager_text(language, attached, len(assets), limit),
            reply_markup=keyboard,
        )
        await callback.answer()
    except (ValueError, OSError):
        logger.exception("Unable to render Rich Message media selector.")
        await callback.answer(
            "امکان بارگذاری کتابخانه رسانه نیست.", show_alert=True
        )


@router.callback_query(F.data.startswith("studio:media:"))
async def open_draft_media(callback: CallbackQuery) -> None:
    draft_id = (callback.data or "").split(":", 2)[2]
    await _render_manager(callback, draft_id)


async def _begin_media_metadata_edit(
    callback: CallbackQuery,
    state: FSMContext,
    *,
    field: str,
    draft_id: str,
    raw_index: str,
) -> None:
    if not raw_index.isdigit() or not media_allowed(callback.from_user.id):
        await callback.answer("درخواست نامعتبر است یا دسترسی ندارید.", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    user_id = callback.from_user.id
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    attachments = RichMediaAttachmentStore().list_for_draft(user_id, draft_id)
    index = int(raw_index)
    if draft is None or index >= len(attachments):
        await callback.answer("رسانه پیدا نشد یا دسترسی ندارید.", show_alert=True)
        return
    kind = attachments[index].get("kind")
    supported: set[str] = set()
    if kind in {"photo", "video", "animation", "audio", "voice"}:
        supported.update({"caption", "credit"})
    if kind == "audio":
        supported.update({"title", "performer"})
    if field not in supported:
        await callback.answer(
            "این تنظیم برای نوع رسانه انتخاب‌شده پشتیبانی نمی‌شود.",
            show_alert=True,
        )
        return

    await state.clear()
    await state.update_data(
        rich_media_draft_id=draft_id,
        rich_media_attachment_index=index,
        rich_media_metadata_field=field,
    )
    fa = _language_for_user(user_id) == "fa"
    prompts = {
        "caption": (
            "توضیح رسانه را بفرست (حداکثر ۱۰۲۴ نویسه). برای پاک‌کردن، - بفرست.",
            "Send the media caption (up to 1024 characters). Send - to clear it.",
            RichMediaHandlerStates.waiting_for_photo_caption,
        ),
        "credit": (
            "نام منبع یا اعتبار رسانه را بفرست (حداکثر ۱۲۰ نویسه). برای پاک‌کردن، - بفرست.",
            "Send the media credit (up to 120 characters). Send - to clear it.",
            RichMediaHandlerStates.waiting_for_photo_credit,
        ),
        "title": (
            "عنوان فایل صوتی را بفرست (حداکثر ۶۴ نویسه). برای پاک‌کردن، - بفرست.",
            "Send the audio title (up to 64 characters). Send - to clear it.",
            RichMediaHandlerStates.waiting_for_audio_title,
        ),
        "performer": (
            "نام اجراکننده را بفرست (حداکثر ۶۴ نویسه). برای پاک‌کردن، - بفرست.",
            "Send the performer name (up to 64 characters). Send - to clear it.",
            RichMediaHandlerStates.waiting_for_audio_performer,
        ),
    }
    fa_prompt, en_prompt, target_state = prompts[field]
    await state.set_state(target_state)
    await callback.message.answer(fa_prompt if fa else en_prompt)
    await callback.answer()


def _language_for_user(user_id: int) -> str:
    from bot.services.language_service import LanguageService

    return LanguageService().get_language(user_id) or "fa"


@router.callback_query(F.data.startswith("rmi:caption:"))
async def edit_photo_caption(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    await _begin_media_metadata_edit(
        callback, state, field="caption", draft_id=parts[2], raw_index=parts[3]
    )


@router.callback_query(F.data.startswith("rmi:credit:"))
async def edit_photo_credit(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    await _begin_media_metadata_edit(
        callback, state, field="credit", draft_id=parts[2], raw_index=parts[3]
    )


@router.callback_query(F.data.startswith("rmi:title:"))
async def edit_audio_title(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    await _begin_media_metadata_edit(
        callback, state, field="title", draft_id=parts[2], raw_index=parts[3]
    )


@router.callback_query(F.data.startswith("rmi:performer:"))
async def edit_audio_performer(callback: CallbackQuery, state: FSMContext) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    await _begin_media_metadata_edit(
        callback, state, field="performer", draft_id=parts[2], raw_index=parts[3]
    )


@router.callback_query(F.data.startswith("rmi:spoiler:"))
async def toggle_media_spoiler(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or not parts[3].isdigit():
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    user_id = callback.from_user.id
    draft_id = parts[2]
    if not media_allowed(user_id):
        await callback.answer(
            "Media Studio در پلن فعلی فعال نیست.", show_alert=True
        )
        return
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    attachments = RichMediaAttachmentStore().list_for_draft(user_id, draft_id)
    index = int(parts[3])
    if (
        draft is None
        or index >= len(attachments)
        or attachments[index].get("kind") not in {"photo", "video", "animation"}
    ):
        await callback.answer(
            "رسانه تصویری پیدا نشد یا دسترسی ندارید.",
            show_alert=True,
        )
        return
    try:
        enabled = attachments[index].get("has_spoiler") is not True
        RichMediaAttachmentStore().update_media_metadata(
            user_id, draft_id, index, has_spoiler=enabled
        )
        await _render_manager(callback, draft_id)
    except (IndexError, ValueError, OSError):
        logger.exception("Unable to update media spoiler setting.")
        await callback.answer(
            "تغییر وضعیت اسپویلر انجام نشد.", show_alert=True
        )


async def _send_manager_to_message(
    message: Message,
    user_id: int,
    draft_id: str,
) -> None:
    language = _language_for_user(user_id)
    assets = [item for item in _assets() if item.get("owner_id") == user_id]
    attached = RichMediaAttachmentStore().list_for_draft(user_id, draft_id)
    limit = effective_media_limit(user_id)
    await message.answer(
        _manager_text(language, attached, len(assets), limit),
        reply_markup=_manager_keyboard(
            draft_id,
            assets,
            attached,
            language=language,
            limit=limit,
        ),
    )


async def _save_media_text_metadata(
    message: Message,
    state: FSMContext,
    *,
    field: str,
) -> None:
    if message.from_user is None:
        return
    user_id = message.from_user.id
    data = await state.get_data()
    draft_id = data.get("rich_media_draft_id")
    index = data.get("rich_media_attachment_index")
    if (
        not isinstance(draft_id, str)
        or isinstance(index, bool)
        or not isinstance(index, int)
        or index < 0
        or not media_allowed(user_id)
    ):
        await state.clear()
        await message.answer(
            "درخواست ویرایش رسانه معتبر نیست "
            "یا دسترسی ندارید."
        )
        return
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    if draft is None:
        await state.clear()
        await message.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.")
        return
    if not isinstance(message.text, str):
        prompt = (
            "لطفاً متن ساده ارسال کن؛ "
            "برای پاک‌کردن، - بفرست."
        )
        await message.answer(prompt)
        return
    raw_value = message.text.strip()
    if raw_value == "-":
        value = ""
    elif raw_value:
        value = raw_value
    else:
        await message.answer(
            "متن خالی معتبر نیست. برای پاک‌کردن، - بفرست."
        )
        return
    maximum = {"caption": 1024, "credit": 120, "title": 64, "performer": 64}[field]
    if len(value) > maximum:
        await message.answer(
            f"حداکثر طول مجاز {maximum} نویسه است. "
            "لطفاً متن کوتاه‌تری بفرست."
        )
        return
    try:
        kwargs = {field: value}
        attachments = RichMediaAttachmentStore().list_for_draft(user_id, draft_id)
        if index >= len(attachments):
            raise IndexError("Media attachment not found.")
        RichMediaAttachmentStore().update_media_metadata(
            user_id, draft_id, index, **kwargs
        )
    except (IndexError, ValueError, OSError):
        logger.exception("Unable to update media %s metadata.", field)
        await state.clear()
        await message.answer("ذخیره تنظیمات رسانه انجام نشد.")
        return
    await state.clear()
    try:
        await _send_manager_to_message(message, user_id, draft_id)
    except (ValueError, OSError):
        logger.exception("Unable to refresh photo media manager after metadata update.")
        await message.answer(
            "تنظیمات رسانه ذخیره شد، "
            "اما بازخوانی منو انجام نشد."
        )


@router.message(RichMediaHandlerStates.waiting_for_photo_caption)
async def save_photo_caption(message: Message, state: FSMContext) -> None:
    await _save_media_text_metadata(message, state, field="caption")


@router.message(RichMediaHandlerStates.waiting_for_photo_credit)
async def save_photo_credit(message: Message, state: FSMContext) -> None:
    await _save_media_text_metadata(message, state, field="credit")


@router.message(RichMediaHandlerStates.waiting_for_audio_title)
async def save_audio_title(message: Message, state: FSMContext) -> None:
    await _save_media_text_metadata(message, state, field="title")


@router.message(RichMediaHandlerStates.waiting_for_audio_performer)
async def save_audio_performer(message: Message, state: FSMContext) -> None:
    await _save_media_text_metadata(message, state, field="performer")


@router.callback_query(F.data.startswith("rmi:add:"))
async def attach_library_asset(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    _, _, draft_id, asset_id = parts
    user_id = callback.from_user.id
    if not media_allowed(user_id):
        await callback.answer(
            "Media Studio در پلن فعلی فعال نیست.", show_alert=True
        )
        return
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    if draft is None:
        await callback.answer(
            "پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True
        )
        return
    asset = next(
        (
            item
            for item in _assets()
            if item.get("id") == asset_id and item.get("owner_id") == user_id
        ),
        None,
    )
    if asset is None:
        await callback.answer(
            "رسانه پیدا نشد یا متعلق به شما نیست.", show_alert=True
        )
        return
    try:
        RichMediaAttachmentStore().attach(
            user_id,
            draft_id,
            asset,
            limit=effective_media_limit(user_id),
        )
        await _render_manager(callback, draft_id)
    except RichMediaLimitError as exc:
        await callback.answer(str(exc), show_alert=True)
    except (ValueError, OSError):
        logger.exception("Unable to attach media asset to Rich Message draft.")
        await callback.answer("افزودن رسانه انجام نشد.", show_alert=True)


@router.callback_query(F.data.startswith("rmi:remove:"))
async def remove_draft_media(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or not parts[3].isdigit():
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    _, _, draft_id, raw_index = parts
    user_id = callback.from_user.id
    if RichMessageStudioStore().get_draft(user_id, draft_id) is None:
        await callback.answer(
            "پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True
        )
        return
    try:
        RichMediaAttachmentStore().remove(user_id, draft_id, int(raw_index))
        await _render_manager(callback, draft_id)
    except (IndexError, ValueError, OSError):
        logger.exception("Unable to remove media asset from Rich Message draft.")
        await callback.answer("حذف رسانه انجام نشد.", show_alert=True)
