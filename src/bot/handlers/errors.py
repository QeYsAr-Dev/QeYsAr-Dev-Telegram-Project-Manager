from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.models import Project
from bot.services.channel_ownership import ChannelOwnershipStore
from bot.services.keyboard_service import (
    build_project_keyboard,
)
from bot.services.post_service import (
    TelegramService,
    TelegramServiceError,
)
from bot.services.registry_service import (
    ProjectNotFoundError,
    ProjectRegistry,
)
from bot.states import BotState, ProjectFlowStates

router = Router()

_CONFIRM_WORDS = {
    "تایید",
    "تأیید",
    "تایید است",
    "تأیید است",
    "بله",
    "yes",
    "confirm",
}

_CANCEL_WORDS = {
    "لغو",
    "خیر",
    "no",
    "cancel",
}


def normalize_confirmation(value: str) -> str:
    return " ".join(
        value.strip().lower().split()
    )


async def _safe_remove_confirmation_keyboard(
    message: Message,
) -> None:
    try:
        await message.edit_reply_markup(
            reply_markup=None
        )
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(
            exc
        ).lower():
            raise


async def _cancel_confirmation(
    message: Message,
    state: FSMContext,
) -> None:
    await _safe_remove_confirmation_keyboard(
        message
    )

    await state.clear()

    await message.answer(
        "❌ <b>عملیات لغو شد.</b>\n\n"
        "برای شروع دوباره "
        "<code>/start</code> را ارسال کن.",
        parse_mode="HTML",
    )


async def _resolve_chat_id(
    message: Message,
    raw_chat_id: object,
) -> int:
    if isinstance(raw_chat_id, int):
        return raw_chat_id

    if isinstance(raw_chat_id, str):
        chat = await message.bot.get_chat(
            chat_id=raw_chat_id
        )
        return chat.id

    raise ValueError(
        "Invalid Telegram chat ID."
    )


async def _confirm_project(
    message: Message,
    state: FSMContext,
) -> None:
    data = await state.get_data()

    try:
        chat_id = await _resolve_chat_id(
            message,
            data["chat_id"],
        )

        channel_record = ChannelOwnershipStore().get(chat_id)
        verified_owner_id = (
            channel_record.get("owner_user_id")
            if isinstance(channel_record, dict)
            else data.get("channel_owner_user_id")
        )
        if not isinstance(verified_owner_id, int):
            raise ValueError("Verified channel owner is unavailable.")

        project = Project(
            name=data["project_name"],
            post_url=data["post_url"],
            github_url=data["github_url"],
            readme_url=data["readme_url"],
            chat_id=chat_id,
            message_id=data["message_id"],
            owner_user_id=verified_owner_id,
            created_at=None,
            updated_at=datetime.now(UTC).isoformat(),
        )
    except Exception:
        await message.answer(
            "⚠️ <b>اطلاعات پروژه کامل نیست.</b>\n\n"
            "لطفاً دوباره از "
            "<code>/start</code> شروع کن.",
            parse_mode="HTML",
        )
        await state.clear()
        return

    await state.update_data(
        status=BotState.UPDATING_POST.value
    )

    telegram_service = TelegramService(
        message.bot
    )
    registry = ProjectRegistry()

    project_keyboard = build_project_keyboard(
        project
    )

    try:
        post_reference = (
            telegram_service.parse_post_url(
                data["post_url"]
            )
        )

        await telegram_service.update_post_keyboard(
            post=post_reference,
            reply_markup=project_keyboard,
        )

        existing = registry.get_by_post(
            data["post_url"]
        )

        if existing:
            registry.update(project)
        else:
            registry.add(project)

    except ProjectNotFoundError:
        await message.answer(
            "⚠️ <b>پروژه برای به‌روزرسانی پیدا نشد.</b>",
            parse_mode="HTML",
        )
        await state.clear()
        return

    except TelegramServiceError:
        await message.answer(
            "🚫 <b>تغییر پست Telegram انجام نشد.</b>\n\n"
            "دسترسی ربات و امکان ویرایش پست را بررسی کن.",
            parse_mode="HTML",
        )
        await state.clear()
        return

    except Exception:
        await message.answer(
            "❌ <b>عملیات با خطای غیرمنتظره متوقف شد.</b>",
            parse_mode="HTML",
        )
        await state.clear()
        return

    await state.update_data(
        status=BotState.COMPLETED.value
    )

    with contextlib.suppress(TelegramBadRequest):
        await _safe_remove_confirmation_keyboard(
            message
        )

    await message.answer(
        "🎉 <b>پروژه با موفقیت ثبت شد!</b>\n\n"
        "✅ اطلاعات ذخیره شد.\n"
        "🔗 دکمه‌های <b>GitHub Repository</b> و "
        "<b>README</b> روی همان پست قرار گرفتند.\n\n"
        "🚀 همه‌چیز آماده است.",
        parse_mode="HTML",
    )

    await state.clear()


@router.callback_query(
    ProjectFlowStates.waiting_for_confirmation
)
async def confirmation_callback_handler(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if callback.message is None:
        return

    if callback.data == "project_cancel":
        await _cancel_confirmation(
            callback.message,
            state,
        )
        return

    if callback.data == "project_confirm":
        await _confirm_project(
            callback.message,
            state,
        )


@router.message(
    ProjectFlowStates.waiting_for_confirmation
)
async def confirmation_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = normalize_confirmation(
        message.text or ""
    )

    if value in _CANCEL_WORDS:
        await _cancel_confirmation(
            message,
            state,
        )
        return

    if value in _CONFIRM_WORDS:
        await _confirm_project(
            message,
            state,
        )
        return

    await message.answer(
        "👆 <b>از دکمه‌های زیر استفاده کن:</b>\n\n"
        "✅ <b>تأیید</b>\n"
        "❌ <b>لغو</b>",
        parse_mode="HTML",
    )
