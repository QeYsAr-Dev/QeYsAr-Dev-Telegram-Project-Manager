from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.activity_service import ActivityService
from bot.services.button_project_service import ButtonProjectNotFoundError, ButtonProjectStore
from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService
from bot.services.language_service import LanguageService
from bot.services.plan_service import is_qdiamond_active
from bot.services.q_reactions_service import (
    REACTION_OPTIONS,
    QReactionError,
    QReactionStorage,
    build_project_keyboard,
)

router = Router()


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _settings_keyboard(project_id: str, record: dict) -> InlineKeyboardMarkup:
    choices = record.get("choices", {})
    rows: list[list[InlineKeyboardButton]] = []
    for key, emoji in REACTION_OPTIONS.items():
        enabled = key in choices
        rows.append([
            InlineKeyboardButton(
                text=f"{emoji} {'✅ فعال' if enabled else '➕ فعال‌سازی'}",
                callback_data=f"qrx:toggle:{project_id}:{key}",
                style="success" if enabled else "primary",
            ),
            InlineKeyboardButton(
                text=f"🎨 رنگ {emoji}",
                callback_data=f"qrx:color:{project_id}:{key}",
            ),
        ])
    rows.append([
        InlineKeyboardButton(
            text="✅ اعمال روی پست / Apply to post",
            callback_data=f"qrx:apply:{project_id}",
            style="success",
        )
    ])
    rows.append([
        InlineKeyboardButton(
            text="⬅️ بازگشت / Back",
            callback_data=f"projects:open:{project_id}",
            style="danger",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _style_keyboard(project_id: str, reaction_key: str) -> InlineKeyboardMarkup:
    styles = (
        ("default", None, "⚪ شفاف / Default"),
        ("primary", "primary", "🔵 آبی / Blue"),
        ("success", "success", "🟢 سبز / Green"),
        ("danger", "danger", "🔴 قرمز / Red"),
    )
    rows = [[InlineKeyboardButton(
        text=label,
        callback_data=f"qrx:color-set:{project_id}:{reaction_key}:{key}",
        style=style,
    )] for key, style, label in styles]
    rows.append([InlineKeyboardButton(
        text="⬅️ بازگشت / Back",
        callback_data=f"qrx:manage:{project_id}",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_settings(callback: CallbackQuery, project_id: str) -> None:
    if not isinstance(callback.message, Message):
        return
    record = QReactionStorage().get(project_id)
    enabled = len(record.get("choices", {}))
    await callback.message.edit_text(
        "💎 **Q Reactions — تنظیم پنل واکنش**\n\n"
        "واکنش‌های دلخواه را فعال کن و برای هرکدام رنگ جداگانه انتخاب کن.\n"
        "هر کاربر فقط یک واکنش فعال برای هر پست دارد؛ انتخاب دوباره آن را حذف می‌کند.\n\n"
        f"واکنش‌های فعال: {enabled}\n"
        "فقط کاربران دارای Q Diamond فعال می‌توانند پنل را مدیریت کنند یا واکنش ثبت کنند.",
        reply_markup=_settings_keyboard(project_id, record),
        parse_mode="Markdown",
    )


def _load_project_record(project_id: str) -> dict:
    project = ButtonProjectStore().find_by_id(project_id)
    if not isinstance(project, dict):
        raise ButtonProjectNotFoundError("Project not found.")
    return project


async def _load_authorized_project(callback: CallbackQuery, project_id: str) -> dict:
    # The live channel check is authoritative. Managers are represented in the
    # channel grant list, while project.owner_id intentionally remains the Creator.
    project = _load_project_record(project_id)
    await ChannelAccessService().verify_and_authorize(
        callback.bot,
        int(project["chat_id"]),
        callback.from_user.id,
    )
    return project


@router.callback_query(F.data.startswith("qrx:manage:"))
async def manage_reactions(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        if isinstance(callback.message, Message):
            await callback.message.answer(
                "🔒 قابلیت Q Reactions فقط برای اشتراک فعال Q Diamond در دسترس است."
            )
        return
    project_id = (callback.data or "").split(":", 2)[2]
    try:
        await _load_authorized_project(callback, project_id)
    except (KeyError, ValueError, ChannelAccessDenied, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ دسترسی مدیریت این کانال تأیید نشد.")
        return
    await _show_settings(callback, project_id)


@router.callback_query(F.data.startswith("qrx:toggle:"))
async def toggle_reaction(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        return
    _, _, project_id, reaction_key = parts
    try:
        project = await _load_authorized_project(callback, project_id)
        chat_id, message_id = int(project["chat_id"]), int(project["message_id"])
        current = QReactionStorage().get(project_id).get("choices", {})
        QReactionStorage().set_enabled(
            project_id, chat_id, message_id, reaction_key, reaction_key not in current
        )
    except (KeyError, ValueError, ChannelAccessDenied, QReactionError, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ تنظیم واکنش انجام نشد. دوباره تلاش کن.")
        return
    await _show_settings(callback, project_id)


@router.callback_query(F.data.startswith("qrx:color:"))
async def choose_reaction_color(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        return
    _, _, project_id, reaction_key = parts
    try:
        await _load_authorized_project(callback, project_id)
    except (KeyError, ValueError, ChannelAccessDenied, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ دسترسی مدیریت این کانال تأیید نشد.")
        return
    if reaction_key not in REACTION_OPTIONS:
        return
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            f"رنگ واکنش {REACTION_OPTIONS[reaction_key]} را انتخاب کن:",
            reply_markup=_style_keyboard(project_id, reaction_key),
        )


@router.callback_query(F.data.startswith("qrx:color-set:"))
async def set_reaction_color(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 5:
        return
    _, _, project_id, reaction_key, style_key = parts
    style_map = {"default": None, "primary": "primary", "success": "success", "danger": "danger"}
    try:
        project = await _load_authorized_project(callback, project_id)
        if style_key not in style_map:
            raise ValueError("Invalid style")
        QReactionStorage().set_style(
            project_id,
            int(project["chat_id"]),
            int(project["message_id"]),
            reaction_key,
            style_map[style_key],
        )
    except (KeyError, ValueError, ChannelAccessDenied, QReactionError, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ رنگ واکنش ذخیره نشد. ابتدا خود واکنش را فعال کن.")
        return
    await _show_settings(callback, project_id)


@router.callback_query(F.data.startswith("qrx:apply:"))
async def apply_reactions(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    project_id = (callback.data or "").split(":", 2)[2]
    try:
        project = await _load_authorized_project(callback, project_id)
        markup = build_project_keyboard(project)
        await callback.bot.edit_message_reply_markup(
            chat_id=int(project["chat_id"]),
            message_id=int(project["message_id"]),
            reply_markup=markup,
        )
    except Exception:
        if isinstance(callback.message, Message):
            await callback.message.answer(
                "⛔ پنل واکنش روی پست اعمال نشد. مجوز ویرایش ربات را بررسی کن."
            )
        return
    if isinstance(callback.message, Message):
        await callback.message.answer("✅ پنل Q Reactions روی پست اعمال شد.")
        await _show_settings(callback, project_id)


@router.callback_query(F.data.startswith("qrx:vote:"))
async def vote_reaction(callback: CallbackQuery) -> None:
    if not is_qdiamond_active(callback.from_user.id):
        await callback.answer("Q Reactions فقط برای کاربران Q Diamond فعال است.", show_alert=True)
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("واکنش نامعتبر است.", show_alert=True)
        return
    _, _, project_id, reaction_key = parts
    message = callback.message
    if message is None or not hasattr(message, "chat") or not hasattr(message, "message_id"):
        await callback.answer("این پست دیگر در دسترس نیست.", show_alert=True)
        return
    project = ButtonProjectStore().find_by_id(project_id)
    if (
        not isinstance(project, dict)
        or int(project.get("chat_id", 0)) != int(message.chat.id)
        or int(project.get("message_id", 0)) != int(message.message_id)
    ):
        await callback.answer("این واکنش متعلق به این پست نیست.", show_alert=True)
        return
    try:
        QReactionStorage().vote(
            project_id,
            int(message.chat.id),
            int(message.message_id),
            callback.from_user.id,
            reaction_key,
        )
        ActivityService().touch(callback.from_user.id)
        markup = build_project_keyboard(project)
        await callback.bot.edit_message_reply_markup(
            chat_id=int(message.chat.id),
            message_id=int(message.message_id),
            reply_markup=markup,
        )
    except Exception:
        await callback.answer("ثبت واکنش انجام نشد. دوباره تلاش کن.", show_alert=True)
        return
    await callback.answer("واکنش شما ثبت شد.")
