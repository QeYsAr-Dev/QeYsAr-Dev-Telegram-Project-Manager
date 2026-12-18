from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.button_project_service import ButtonProjectNotFoundError, ButtonProjectStore
from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService
from bot.services.plan_service import is_qdiamond_active
from bot.services.q_reactions_service import (
    REACTION_GRID_COLUMNS,
    REACTION_OPTIONS,
    REACTION_PAGE_SIZE,
    QReactionError,
    QReactionStorage,
    build_project_keyboard,
)

router = Router()


def _page_count() -> int:
    return max(1, (len(REACTION_OPTIONS) + REACTION_PAGE_SIZE - 1) // REACTION_PAGE_SIZE)


def _settings_keyboard(
    project_id: str,
    record: dict,
    page: int = 0,
) -> InlineKeyboardMarkup:
    options = list(REACTION_OPTIONS.items())
    page = max(0, min(page, _page_count() - 1))
    start = page * REACTION_PAGE_SIZE
    visible = options[start : start + REACTION_PAGE_SIZE]
    choices = record.get("choices", {})
    rows: list[list[InlineKeyboardButton]] = []

    for offset in range(0, len(visible), REACTION_GRID_COLUMNS):
        row: list[InlineKeyboardButton] = []
        for key, emoji in visible[offset : offset + REACTION_GRID_COLUMNS]:
            enabled = key in choices
            row.append(
                InlineKeyboardButton(
                    text=f"✅ {emoji}" if enabled else emoji,
                    callback_data=f"qrx:toggle:{project_id}:{key}:{page}",
                    style="success" if enabled else "primary",
                )
            )
        rows.append(row)

    previous_page = max(0, page - 1)
    next_page = min(_page_count() - 1, page + 1)
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️",
                callback_data=f"qrx:page:{project_id}:{previous_page}",
            ),
            InlineKeyboardButton(
                text=f"{page + 1} / {_page_count()}",
                callback_data=f"qrx:page:{project_id}:{page}",
            ),
            InlineKeyboardButton(
                text="➡️",
                callback_data=f"qrx:page:{project_id}:{next_page}",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="🎨 تنظیم رنگ واکنش‌های فعال",
                callback_data=f"qrx:colors:{project_id}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✅ اعمال روی پست / Apply to post",
                callback_data=f"qrx:apply:{project_id}",
                style="success",
            ),
            InlineKeyboardButton(
                text="⬅️ بازگشت / Back",
                callback_data=f"projects:open:{project_id}",
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _colors_keyboard(project_id: str, record: dict) -> InlineKeyboardMarkup:
    choices = record.get("choices", {})
    rows: list[list[InlineKeyboardButton]] = []
    active = [
        (key, REACTION_OPTIONS[key])
        for key in REACTION_OPTIONS
        if key in choices
    ]
    for offset in range(0, len(active), 3):
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🎨 {emoji}",
                    callback_data=f"qrx:color:{project_id}:{key}",
                )
                for key, emoji in active[offset : offset + 3]
            ]
        )
    if not active:
        rows.append(
            [
                InlineKeyboardButton(
                    text="هنوز واکنشی فعال نشده / No active reactions",
                    callback_data=f"qrx:manage:{project_id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به فهرست واکنش‌ها / Back",
                callback_data=f"qrx:manage:{project_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _style_keyboard(project_id: str, reaction_key: str) -> InlineKeyboardMarkup:
    styles = (
        ("default", None, "⚪ شفاف / Default"),
        ("primary", "primary", "🔵 آبی / Blue"),
        ("success", "success", "🟢 سبز / Green"),
        ("danger", "danger", "🔴 قرمز / Red"),
    )
    rows = [
        [
            InlineKeyboardButton(
                text=label,
                callback_data=f"qrx:color-set:{project_id}:{reaction_key}:{key}",
                style=style,
            )
        ]
        for key, style, label in styles
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت / Back",
                callback_data=f"qrx:colors:{project_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _load_authorized_project(callback: CallbackQuery, project_id: str) -> dict:
    project = ButtonProjectStore().find_by_id(project_id)
    if not isinstance(project, dict):
        raise ButtonProjectNotFoundError("Project not found.")
    await ChannelAccessService().verify_and_authorize(
        callback.bot,
        int(project["chat_id"]),
        callback.from_user.id,
    )
    return project


async def _show_settings(
    callback: CallbackQuery,
    project_id: str,
    page: int = 0,
) -> None:
    if not isinstance(callback.message, Message):
        return
    record = QReactionStorage().get(project_id)
    page = max(0, min(page, _page_count() - 1))
    enabled = len(record.get("choices", {}))
    await callback.message.edit_text(
        "💎 **Q Reactions**\n\n"
        "واکنش‌ها را از فهرست انتخاب کن. با انتخاب دوباره، واکنش غیرفعال می‌شود.\n"
        "علامت ✅ یعنی واکنش برای این پست فعال است.\n\n"
        f"صفحه {page + 1} از {_page_count()}  |  واکنش فعال: {enabled} از {len(REACTION_OPTIONS)}",
        reply_markup=_settings_keyboard(project_id, record, page),
        parse_mode="Markdown",
    )


async def _show_colors(callback: CallbackQuery, project_id: str) -> None:
    if not isinstance(callback.message, Message):
        return
    record = QReactionStorage().get(project_id)
    await callback.message.edit_text(
        "🎨 **رنگ واکنش‌ها**\n\n"
        "یک واکنش فعال را انتخاب کن و رنگ آن را تغییر بده.",
        reply_markup=_colors_keyboard(project_id, record),
        parse_mode="Markdown",
    )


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


@router.callback_query(F.data.startswith("qrx:page:"))
async def change_reaction_page(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        return
    project_id = parts[2]
    try:
        page = int(parts[3])
        await _load_authorized_project(callback, project_id)
    except (ValueError, KeyError, ChannelAccessDenied, ButtonProjectNotFoundError):
        return
    await _show_settings(callback, project_id, page)


@router.callback_query(F.data.startswith("qrx:colors:"))
async def manage_reaction_colors(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    project_id = (callback.data or "").split(":", 2)[2]
    try:
        await _load_authorized_project(callback, project_id)
    except (KeyError, ValueError, ChannelAccessDenied, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ دسترسی مدیریت این کانال تأیید نشد.")
        return
    await _show_colors(callback, project_id)


@router.callback_query(F.data.startswith("qrx:toggle:"))
async def toggle_reaction(callback: CallbackQuery) -> None:
    await callback.answer()
    if not is_qdiamond_active(callback.from_user.id):
        return
    parts = (callback.data or "").split(":")
    if len(parts) not in {4, 5}:
        return
    _, _, project_id, reaction_key, *page_parts = parts
    try:
        page = int(page_parts[0]) if page_parts else 0
        project = await _load_authorized_project(callback, project_id)
        QReactionStorage().set_enabled(
            project_id,
            int(project["chat_id"]),
            int(project["message_id"]),
            reaction_key,
            reaction_key not in QReactionStorage().get(project_id).get("choices", {}),
        )
    except (KeyError, ValueError, ChannelAccessDenied, QReactionError, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ تغییر واکنش انجام نشد. دوباره تلاش کن.")
        return
    await _show_settings(callback, project_id, page)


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
        record = QReactionStorage().get(project_id)
        if reaction_key not in record.get("choices", {}):
            raise QReactionError("Reaction is not enabled.")
    except (KeyError, ValueError, ChannelAccessDenied, QReactionError, ButtonProjectNotFoundError):
        if isinstance(callback.message, Message):
            await callback.message.answer("⛔ این واکنش فعال نیست یا دسترسی شما تأیید نشد.")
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
    style_map = {
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }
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
    await _show_colors(callback, project_id)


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
        await callback.answer(
            "Q Reactions فقط برای کاربران Q Diamond فعال است.",
            show_alert=True,
        )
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
