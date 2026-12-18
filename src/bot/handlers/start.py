from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.handlers.dashboard import show_dashboard
from bot.services.language_service import LanguageService

router = Router()


async def _open_dashboard(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None:
        return

    await state.clear()

    language = (
        LanguageService().get_language(message.from_user.id)
        or "fa"
    )

    await show_dashboard(message, language)


# RICH_FORM_STAGE04_INTEGRATION: Telegram deep links open forms in private chat.
@router.message(CommandStart(deep_link=True))
async def form_deep_link_start(
    message: Message,
    state: FSMContext,
    command: CommandObject,
) -> None:
    payload = (command.args or "").strip()
    if payload.startswith("form_"):
        from bot.features.form_builder import start_form_from_deep_link

        await start_form_from_deep_link(message, state, payload[5:])
        return
    await _open_dashboard(message, state)


@router.message(CommandStart())
async def start_handler(
    message: Message,
    state: FSMContext,
) -> None:
    await _open_dashboard(message, state)


@router.message(Command("dashboard"))
async def dashboard_command(
    message: Message,
    state: FSMContext,
) -> None:
    await _open_dashboard(message, state)


@router.message(Command("cancel"))
async def cancel_handler(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()

    await message.answer(
        "❌ <b>فرایند لغو شد.</b>\n\n"
        "برای بازکردن پنل، <code>/dashboard</code> را ارسال کن.",
        parse_mode="HTML",
    )
