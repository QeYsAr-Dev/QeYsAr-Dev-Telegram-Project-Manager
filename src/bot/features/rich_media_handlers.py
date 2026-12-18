from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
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


def _manager_keyboard(
    draft_id: str,
    assets: list[dict[str, Any]],
    attached: list[dict[str, str]],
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
    attached: list[dict[str, str]],
    available_count: int,
    limit: int,
) -> str:
    if language == "fa":
        return (
            "🖼 رسانه‌های این پیش‌نویس\n\n"
            f"رسانه متصل‌شده: {len(attached)} از {limit}\n"
            f"رسانه موجود در کتابخانه: {available_count}\n\n"
            "برای افزودن، یکی از رسانه‌های آزاد را انتخاب کن. "
            "برای حذف، دکمه حذف همان مورد را بزن.\n"
            "برای بارگذاری رسانه جدید ابتدا از دستور /media_add استفاده کن."
        )
    return (
        "🖼 Draft media\n\n"
        f"Attached: {len(attached)} of {limit}\n"
        f"Available in library: {available_count}\n\n"
        "Choose an available asset to attach it. Remove an item using its own delete button.\n"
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
            await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
            return
        if not media_allowed(user_id):
            await callback.answer("Media Studio در پلن فعلی فعال نیست.", show_alert=True)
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
        await callback.answer("امکان بارگذاری کتابخانه رسانه نیست.", show_alert=True)


@router.callback_query(F.data.startswith("studio:media:"))
async def open_draft_media(callback: CallbackQuery) -> None:
    draft_id = (callback.data or "").split(":", 2)[2]
    await _render_manager(callback, draft_id)


@router.callback_query(F.data.startswith("rmi:add:"))
async def attach_library_asset(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    _, _, draft_id, asset_id = parts
    user_id = callback.from_user.id
    if not media_allowed(user_id):
        await callback.answer("Media Studio در پلن فعلی فعال نیست.", show_alert=True)
        return
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    if draft is None:
        await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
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
        await callback.answer("رسانه پیدا نشد یا متعلق به شما نیست.", show_alert=True)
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
        await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
        return
    try:
        RichMediaAttachmentStore().remove(user_id, draft_id, int(raw_index))
        await _render_manager(callback, draft_id)
    except (IndexError, ValueError, OSError):
        logger.exception("Unable to remove media asset from Rich Message draft.")
        await callback.answer("حذف رسانه انجام نشد.", show_alert=True)
