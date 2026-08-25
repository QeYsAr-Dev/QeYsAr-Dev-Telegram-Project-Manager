from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.states import ProjectFlowStates

router = Router()


@router.message(CommandStart())
async def start_handler(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(ProjectFlowStates.waiting_for_post)

    await message.answer(
        "سلام.\n\n"
        "لینک پست Telegram پروژه را ارسال کنید."
    )


@router.message(Command("cancel"))
async def cancel_handler(message: Message, state: FSMContext) -> None:
    await state.clear()

    await message.answer(
        "فرایند لغو شد.\n"
        "برای شروع دوباره /start را ارسال کنید."
    )
