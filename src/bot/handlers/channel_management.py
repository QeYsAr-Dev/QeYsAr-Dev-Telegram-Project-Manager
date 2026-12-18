from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.states import ChannelManagementStates

router = Router()


def _channel_keyboard(channels: list[dict], language: str = "fa") -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=str(item.get("title") or item.get("chat_id"))[:60],
            callback_data=f"channels:open:{item['chat_id']}",
        )]
        for item in channels
    ]
    rows.append([
        InlineKeyboardButton(
            text="🏠 داشبورد / Dashboard",
            callback_data="dashboard:home",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_channels(message: Message, user_id: int, *, edit: bool = False) -> None:
    channels = ChannelOwnershipStore().list_for_owner(user_id)
    if not channels:
        text = (
            "هنوز کانالی به نام شما در Q BUTTON ثبت نشده است.\n\n"
            "برای ثبت اولیه، لینک یکی از پست‌های کانال را در بخش ساخت دکمه ارسال کن. "
            "ثبت اولیه فقط با حساب Creator تلگرام انجام می‌شود.\n\n"
            "No channel is registered yet. Submit a post link as the Telegram "
            "channel creator first."
        )
        if edit:
            await message.edit_text(text)
        else:
            await message.answer(text)
        return
    text = (
        "📡 **مدیریت دسترسی کانال‌ها**\n\n"
        "کانال را انتخاب کن تا مدیران موردتأیید Q BUTTON را مدیریت کنی."
    )
    if edit:
        await message.edit_text(text, reply_markup=_channel_keyboard(channels))
    else:
        await message.answer(text, reply_markup=_channel_keyboard(channels))


@router.message(Command("channels"))
async def channels_command(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    await state.clear()
    await _show_channels(message, message.from_user.id)


@router.callback_query(F.data.startswith("channels:open:"))
async def open_channel(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
        record = ChannelOwnershipStore().get(chat_id)
        if not isinstance(record, dict) or record.get("owner_user_id") != callback.from_user.id:
            raise ChannelAccessDenied("Only the registered channel owner can manage access.")
        await ChannelAccessService().verify_and_authorize(
            callback.bot, chat_id, callback.from_user.id
        )
    except (ValueError, ChannelAccessDenied) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return

    managers = record.get("manager_user_ids", [])
    rows: list[list[InlineKeyboardButton]] = []
    for manager_id in managers:
        rows.append([
            InlineKeyboardButton(
                text=f"حذف مدیر {manager_id} / Remove",
                callback_data=f"channels:remove:{chat_id}:{manager_id}",
                style="danger",
            )
        ])
    rows.extend([
        [InlineKeyboardButton(
            text="➕ افزودن مدیر / Add manager",
            callback_data=f"channels:add:{chat_id}",
            style="success",
        )],
        [InlineKeyboardButton(text="⬅️ بازگشت / Back", callback_data="channels:list")],
    ])
    await callback.message.edit_text(
        f"📡 {record.get('title', chat_id)}\n\n"
        f"شناسه کانال: `{chat_id}`\n"
        f"مالک Creator: `{callback.from_user.id}`\n"
        f"مدیران تأییدشده: {len(managers)}\n\n"
        "فقط افرادی را اضافه کن که در خود تلگرام ادمین کانال و دارای مجوز ویرایش پیام هستند.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="Markdown",
    )


@router.callback_query(F.data == "channels:list")
async def channels_back(callback: CallbackQuery) -> None:
    await callback.answer()
    if isinstance(callback.message, Message):
        await _show_channels(callback.message, callback.from_user.id, edit=True)


@router.callback_query(F.data.startswith("channels:add:"))
async def begin_add_manager(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
        record = ChannelOwnershipStore().get(chat_id)
        if not isinstance(record, dict) or record.get("owner_user_id") != callback.from_user.id:
            raise ChannelAccessDenied("Only the channel owner can add a manager.")
        await ChannelAccessService().verify_and_authorize(
            callback.bot, chat_id, callback.from_user.id
        )
    except (ValueError, ChannelAccessDenied) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    await state.clear()
    await state.set_state(ChannelManagementStates.waiting_for_manager_id)
    await state.update_data(channel_id=chat_id)
    await callback.message.answer(
        "شناسه عددی تلگرام مدیر را ارسال کن.\n\n"
        "The user must already be a channel administrator with permission to edit messages."
    )


@router.message(ChannelManagementStates.waiting_for_manager_id)
async def receive_manager_id(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("شناسه باید یک عدد مثبت باشد. / Send a positive numeric Telegram ID.")
        return
    data = await state.get_data()
    chat_id = data.get("channel_id")
    if not isinstance(chat_id, int):
        await state.clear()
        await message.answer("درخواست منقضی شده است. دوباره /channels را اجرا کن.")
        return
    manager_id = int(raw)
    try:
        record = ChannelOwnershipStore().get(chat_id)
        if not isinstance(record, dict) or record.get("owner_user_id") != message.from_user.id:
            raise ChannelAccessDenied("Only the registered owner can add managers.")
        await ChannelAccessService().verify_and_authorize(
            message.bot, chat_id, message.from_user.id
        )
        await ChannelAccessService().verify_manager_candidate(
            message.bot, chat_id, message.from_user.id, manager_id
        )
        ChannelOwnershipStore().add_manager(chat_id, message.from_user.id, manager_id)
    except (ChannelAccessDenied, ValueError) as exc:
        await message.answer(f"⛔ {exc}")
        return
    await state.clear()
    await message.answer(f"✅ مدیر {manager_id} به دسترسی Q BUTTON این کانال اضافه شد.")
    await _show_channels(message, message.from_user.id)


@router.callback_query(F.data.startswith("channels:remove:"))
async def remove_manager(callback: CallbackQuery) -> None:
    await callback.answer()
    try:
        _, _, raw_chat_id, raw_manager_id = (callback.data or "").split(":", 3)
        chat_id, manager_id = int(raw_chat_id), int(raw_manager_id)
        record = ChannelOwnershipStore().get(chat_id)
        if not isinstance(record, dict) or record.get("owner_user_id") != callback.from_user.id:
            raise ChannelAccessDenied("Only the channel owner can remove managers.")
        await ChannelAccessService().verify_and_authorize(
            callback.bot, chat_id, callback.from_user.id
        )
        ChannelOwnershipStore().remove_manager(chat_id, callback.from_user.id, manager_id)
    except (ValueError, ChannelAccessDenied) as exc:
        if isinstance(callback.message, Message):
            await callback.message.answer(f"⛔ {exc}")
        return
    if isinstance(callback.message, Message):
        await callback.message.answer(f"✅ دسترسی مدیر {manager_id} لغو شد.")
        await _show_channels(callback.message, callback.from_user.id)
