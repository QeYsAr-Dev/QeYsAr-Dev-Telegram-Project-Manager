from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.services.post_service import TelegramService, TelegramServiceError
from bot.services.registry_service import ProjectRegistry
from bot.states import ProjectFlowStates
from bot.validators.telegram_validator import (
    TelegramPostReferenceError,
    parse_telegram_post_url,
)

router = Router()


@router.message(ProjectFlowStates.waiting_for_post)
async def post_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    try:
        post = parse_telegram_post_url(value)
    except TelegramPostReferenceError:
        await message.answer(
            "لینک پست Telegram معتبر نیست.\n"
            "لطفاً لینک مستقیم همان پست را دوباره ارسال کنید."
        )
        return

    registry = ProjectRegistry()
    existing = registry.get_by_post(value)

    bot = message.bot
    service = TelegramService(bot)

    try:
        await service.verify_chat_access(post.chat_id)
    except TelegramServiceError:
        await message.answer(
            "ربات به این کانال دسترسی لازم ندارد.\n"
            "دسترسی ربات به کانال و امکان مدیریت پست را بررسی کنید."
        )
        return

    await state.update_data(
        post_url=value,
        chat_id=post.chat_id,
        message_id=post.message_id,
    )

    if existing:
        await message.answer(
            "این لینک پست قبلاً ثبت شده است.\n"
            "امکان مدیریت و به‌روزرسانی همین پست وجود دارد.\n\n"
            "حالا لینک GitHub Repository را ارسال کنید."
        )
    else:
        await message.answer(
            "پست Telegram با موفقیت دریافت و تأیید شد.\n\n"
            "حالا لینک GitHub Repository را ارسال کنید."
        )

    await state.set_state(ProjectFlowStates.waiting_for_github)
