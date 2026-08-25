from __future__ import annotations

from datetime import UTC, datetime

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.models import Project
from bot.services.keyboard_service import build_project_keyboard
from bot.services.post_service import TelegramService, TelegramServiceError
from bot.services.registry_service import ProjectRegistry, ProjectNotFoundError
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
    return " ".join(value.strip().lower().split())


@router.message(ProjectFlowStates.waiting_for_confirmation)
async def confirmation_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = normalize_confirmation(message.text or "")

    if value in _CANCEL_WORDS:
        await state.clear()

        await message.answer(
            "عملیات لغو شد.\n"
            "برای شروع دوباره /start را ارسال کنید."
        )
        return

    if value not in _CONFIRM_WORDS:
        await message.answer(
            "لطفاً «تأیید» یا «لغو» را ارسال کنید."
        )
        return

    data = await state.get_data()

    await state.update_data(status=BotState.UPDATING_POST.value)

    project = Project(
        name=data["project_name"],
        post_url=data["post_url"],
        github_url=data["github_url"],
        readme_url=data["readme_url"],
        chat_id=data["chat_id"],
        message_id=data["message_id"],
        created_at=None,
        updated_at=datetime.now(UTC).isoformat(),
    )

    telegram_service = TelegramService(message.bot)
    registry = ProjectRegistry()
    keyboard = build_project_keyboard(project)

    try:
        post_reference = telegram_service.parse_post_url(data["post_url"])

        await telegram_service.update_post_keyboard(
            post=post_reference,
            reply_markup=keyboard,
        )

        existing = registry.get_by_post(data["post_url"])

        if existing:
            registry.update(project)
        else:
            registry.add(project)

    except ProjectNotFoundError:
        await message.answer(
            "پروژه موجود برای Update پیدا نشد."
        )
        await state.clear()
        return

    except TelegramServiceError:
        await message.answer(
            "تغییر پست Telegram انجام نشد.\n"
            "دسترسی ربات و امکان ویرایش پست را بررسی کنید."
        )
        await state.clear()
        return

    except Exception:
        await message.answer(
            "عملیات با خطای غیرمنتظره متوقف شد."
        )
        await state.clear()
        return

    await state.update_data(status=BotState.COMPLETED.value)

    await message.answer(
        "عملیات با موفقیت انجام شد.\n\n"
        "دو دکمه GitHub Repository و README "
        "روی همان پست قرار گرفتند."
    )

    await state.clear()
