from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.states import ProjectFlowStates

router = Router()


@router.message(CommandStart())
async def start_handler(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await state.set_state(
        ProjectFlowStates.waiting_for_post
    )

    await message.answer(
        "👋 <b>سلام! خوش اومدی 🌟</b>\n\n"
        "🚀 برای شروع ثبت پروژه، "
        "<b>لینک پست Telegram</b> پروژه رو ارسال کن.\n\n"
        "💡 <i>لطفاً لینک مستقیم همان پست را بفرست.</i>",
        parse_mode="HTML",
    )


@router.message(Command("cancel"))
async def cancel_handler(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()

    await message.answer(
        "❌ <b>فرایند لغو شد.</b>\n\n"
        "برای شروع دوباره، "
        "<code>/start</code> را ارسال کن.",
        parse_mode="HTML",
    )
