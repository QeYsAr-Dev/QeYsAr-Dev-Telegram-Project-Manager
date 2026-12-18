from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService
from bot.services.post_service import (
    TelegramAccessError,
    TelegramService,
)
from bot.services.registry_service import ProjectRegistry
from bot.services.telegram_service import (
    TelegramPostReferenceError,
    parse_telegram_post_url,
)
from bot.states import ProjectFlowStates

router = Router()


@router.message(
    ProjectFlowStates.waiting_for_post
)
async def post_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    try:
        post = parse_telegram_post_url(value)
    except TelegramPostReferenceError:
        await message.answer(
            "❌ <b>لینک Telegram معتبر نیست.</b>\n\n"
            "🔗 لطفاً لینک مستقیم همان پست را "
            "دوباره ارسال کن.",
            parse_mode="HTML",
        )
        return

    registry = ProjectRegistry()
    existing = registry.get_by_post(value)

    bot = message.bot
    service = TelegramService(bot)

    try:
        await service.verify_chat_access(
            post.chat_id
        )

        chat = await bot.get_chat(
            chat_id=post.chat_id
        )
    except TelegramAccessError:
        await message.answer(
            "🚫 <b>دسترسی به پست Telegram انجام نشد.</b>\n\n"
            "مطمئن شو ربات به کانال دسترسی لازم را دارد.",
            parse_mode="HTML",
        )
        return
    except Exception:
        await message.answer(
            "⚠️ <b>بررسی پست Telegram انجام نشد.</b>\n\n"
            "لطفاً دوباره تلاش کن.",
            parse_mode="HTML",
        )
        return

    if getattr(chat.type, "value", chat.type) != "channel":
        await message.answer("🚫 این لینک به یک پست کانال تعلق ندارد.")
        return

    try:
        channel_record = await ChannelAccessService().verify_and_authorize(
            bot,
            int(chat.id),
            message.from_user.id,
        )
    except ChannelAccessDenied as exc:
        await message.answer(
            f"🚫 <b>دسترسی کانال تأیید نشد.</b>\n\n{str(exc)}",
            parse_mode="HTML",
        )
        return

    await state.update_data(
        post_url=value,
        chat_id=chat.id,
        message_id=post.message_id,
        channel_owner_user_id=channel_record["owner_user_id"],
    )

    if existing:
        await message.answer(
            "♻️ <b>این پست قبلاً ثبت شده است.</b>\n\n"
            "امکان به‌روزرسانی همین پروژه وجود دارد.\n\n"
            "📦 حالا <b>لینک GitHub Repository</b> را ارسال کن.",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "✅ <b>پست Telegram با موفقیت تأیید شد!</b>\n\n"
            "📦 حالا <b>لینک GitHub Repository</b> "
            "همین پروژه را ارسال کن.",
            parse_mode="HTML",
        )

    await state.set_state(
        ProjectFlowStates.waiting_for_github
    )
