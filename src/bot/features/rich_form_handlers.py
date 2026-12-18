from __future__ import annotations

import html
import logging
from typing import Any

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.features.form_builder import FORMS_FILE, _owned, _read
from bot.features.form_builder import _allowed as form_allowed
from bot.features.rich_form_service import RichFormAttachmentStore
from bot.services.language_service import LanguageService
from bot.services.rich_message_studio import RichMessageStudioStore

router = Router(name="rich_form_handlers")
logger = logging.getLogger(__name__)


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _manager_keyboard(
    draft_id: str,
    forms: list[dict[str, Any]],
    linked_form_id: str | None,
    *,
    language: str,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    if linked_form_id:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🗑 جداسازی فرم" if fa else "🗑 Detach form",
                    callback_data=f"rfi:detach:{draft_id}",
                    style="danger",
                )
            ]
        )
    for form in forms[-20:]:
        form_id = form.get("id")
        title = str(form.get("title") or "Form")
        fields = form.get("fields")
        if not isinstance(form_id, str) or not isinstance(fields, list) or not fields:
            continue
        if form_id == linked_form_id:
            continue
        rows.append(
            [
                InlineKeyboardButton(
                    text=(f"➕ اتصال: {title}" if fa else f"➕ Attach: {title}")[:64],
                    callback_data=f"rfi:attach:{draft_id}:{form_id}",
                    style="success",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="➕ ساخت فرم جدید" if fa else "➕ Create a form",
                callback_data="form:new",
                style="primary",
            ),
            InlineKeyboardButton(
                text="📋 مدیریت فرم‌ها" if fa else "📋 Manage forms",
                callback_data="form:list",
                style="primary",
            ),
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


def _manager_text(language: str, linked: dict[str, Any] | None, forms: list[dict[str, Any]]) -> str:
    if language == "fa":
        if linked:
            title = html.escape(str(linked.get("title", "بدون عنوان")))
            count = len(linked.get("fields", []))
            current = f"فرم متصل: {title} · {count} سؤال"
        else:
            current = "هنوز فرمی به این پیش‌نویس متصل نشده است."
        ready = sum(1 for form in forms if isinstance(form.get("fields"), list) and form["fields"])
        return (
            "<b>فرم‌های این پیش‌نویس</b>\n\n"
            f"{current}\n"
            f"فرم‌های آماده اتصال: {ready}\n\n"
            "یک فرم آماده را انتخاب کن. بعد از انتشار پست، دکمه فرم کاربران را به "
            "گفتگوی خصوصی ربات هدایت می‌کند."
        )
    current = (
        f"Attached form: {html.escape(str(linked.get('title', 'Untitled')))} · "
        f"{len(linked.get('fields', []))} questions"
        if linked
        else "No form is attached to this draft yet."
    )
    ready = sum(1 for form in forms if isinstance(form.get("fields"), list) and form["fields"])
    return (
        "<b>Forms for this draft</b>\n\n"
        f"{current}\nReady forms: {ready}\n\n"
        "Choose a form. After publishing, the post button opens the bot's private chat "
        "for responses."
    )


async def _render_manager(callback: CallbackQuery, draft_id: str) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    user_id = callback.from_user.id
    language = _language(user_id)
    draft = RichMessageStudioStore().get_draft(user_id, draft_id)
    if draft is None:
        await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
        return
    if not form_allowed(user_id):
        await callback.answer("Form Builder در پلن فعلی فعال نیست.", show_alert=True)
        return
    forms = [form for form in _read(FORMS_FILE) if form.get("owner_id") == user_id]
    linked_id = RichFormAttachmentStore().get_form_id(user_id, draft_id)
    linked = _owned(linked_id, user_id) if linked_id else None
    await callback.message.edit_text(
        _manager_text(language, linked, forms),
        reply_markup=_manager_keyboard(draft_id, forms, linked_id, language=language),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("studio:forms:"))
async def open_draft_forms(callback: CallbackQuery) -> None:
    draft_id = (callback.data or "").split(":", 2)[2]
    await _render_manager(callback, draft_id)


@router.callback_query(F.data.startswith("rfi:attach:"))
async def attach_form_to_draft(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    _, _, draft_id, form_id = parts
    owner_id = callback.from_user.id
    if RichMessageStudioStore().get_draft(owner_id, draft_id) is None:
        await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
        return
    if not form_allowed(owner_id):
        await callback.answer("Form Builder در پلن فعلی فعال نیست.", show_alert=True)
        return
    form = _owned(form_id, owner_id)
    if form is None or not isinstance(form.get("fields"), list) or not form["fields"]:
        await callback.answer("فرم متعلق به شما نیست یا هنوز سؤال ندارد.", show_alert=True)
        return
    try:
        RichFormAttachmentStore().attach(owner_id, draft_id, form_id)
        await _render_manager(callback, draft_id)
    except (ValueError, OSError):
        logger.exception("Unable to attach Form Builder form to Rich Message draft.")
        await callback.answer("اتصال فرم انجام نشد.", show_alert=True)


@router.callback_query(F.data.startswith("rfi:detach:"))
async def detach_form_from_draft(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    draft_id = parts[2]
    owner_id = callback.from_user.id
    if RichMessageStudioStore().get_draft(owner_id, draft_id) is None:
        await callback.answer("پیش‌نویس پیدا نشد یا دسترسی ندارید.", show_alert=True)
        return
    try:
        RichFormAttachmentStore().detach(owner_id, draft_id)
        await _render_manager(callback, draft_id)
    except (ValueError, OSError):
        logger.exception("Unable to detach Form Builder form from Rich Message draft.")
        await callback.answer("جداسازی فرم انجام نشد.", show_alert=True)
