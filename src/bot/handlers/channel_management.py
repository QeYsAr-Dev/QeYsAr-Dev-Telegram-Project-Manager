from __future__ import annotations

import re
from urllib.parse import urlparse

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelLimitReached,
    ChannelOwnershipStore,
)
from bot.services.qdiamond_tiers import QDiamondTierService
from bot.states import ChannelManagementStates

router = Router()


def _channel_keyboard(
    channels: list[dict],
    *,
    current_count: int,
    channel_limit: int | None,
) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=str(item.get("title") or item.get("chat_id"))[:60],
            callback_data=f"channels:open:{item['chat_id']}",
        )]
        for item in channels
    ]
    if channel_limit is None or current_count < channel_limit:
        rows.append([
            InlineKeyboardButton(
                text="➕ ثبت کانال جدید / Add channel",
                callback_data="channels:add",
                style="success",
            )
        ])
    else:
        rows.append([
            InlineKeyboardButton(
                text="💎 ارتقای Q Diamond / Upgrade",
                callback_data="qds:home",
                style="success",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            text="💎 بازگشت به Q Diamond / Q Diamond",
            callback_data="qds:home",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _limit_label(value: int | None) -> str:
    return "نامحدود / Unlimited" if value is None else str(value)


async def _show_channels(message: Message, user_id: int, *, edit: bool = False) -> None:
    channels = ChannelOwnershipStore().list_for_owner(user_id)
    channel_limit = QDiamondTierService().get_limit(user_id, "channels")
    count_text = f"{len(channels)} / {_limit_label(channel_limit)}"
    if not channels:
        text = (
            "📡 **کانال‌های من در Q Diamond**\n\n"
            f"کانال ثبت‌شده: {count_text}\n\n"
            "برای ثبت کانال، دکمه افزودن را بزن. باید Creator واقعی کانال باشی و ربات "
            "مجوز مدیریت/ویرایش پیام‌های کانال را داشته باشد.\n\n"
            "No channel is registered yet. Add a channel here as its Telegram creator."
        )
    else:
        text = (
            "📡 **مدیریت کانال‌ها در Q Diamond**\n\n"
            f"کانال‌های ثبت‌شده: {count_text}\n"
            "کانال را برای مدیریت مدیران یا حذف همان کانال انتخاب کن."
        )
    markup = _channel_keyboard(
        channels,
        current_count=len(channels),
        channel_limit=channel_limit,
    )
    if edit:
        await message.edit_text(text, reply_markup=markup, parse_mode="Markdown")
    else:
        await message.answer(text, reply_markup=markup, parse_mode="Markdown")


def _parse_channel_reference(value: str) -> str | int:
    raw = value.strip()
    if not raw:
        raise ValueError("Send a channel username, channel ID, or public t.me link.")
    if raw.startswith(("https://", "http://", "t.me/", "www.t.me/")):
        candidate = raw if "://" in raw else f"https://{raw}"
        parsed = urlparse(candidate)
        if parsed.netloc.lower().removeprefix("www.") not in {"t.me", "telegram.me"}:
            raise ValueError("Only Telegram channel links are accepted.")
        parts = [part for part in parsed.path.split("/") if part]
        if not parts or parts[0].startswith("+") or parts[0] in {"joinchat", "share"}:
            raise ValueError(
                "Invite links cannot identify a channel. Send its username or numeric ID."
            )
        if parts[0] == "c" and len(parts) >= 2 and parts[1].isdigit():
            return int(f"-100{parts[1]}")
        username = parts[0]
        if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            raise ValueError("The Telegram channel link is invalid.")
        return f"@{username}"
    if raw.startswith("@"):
        username = raw[1:]
        if re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            return raw
        raise ValueError("The channel username is invalid.")
    if raw.isascii() and raw.lstrip("-").isdigit():
        channel_id = int(raw)
        if channel_id < 0:
            return channel_id
        raise ValueError("Use a negative Telegram channel ID, or its @username.")
    if re.fullmatch(r"[A-Za-z0-9_]{5,32}", raw):
        return f"@{raw}"
    raise ValueError("Send a valid @username, public t.me link, or negative channel ID.")


@router.message(Command("channels"))
async def channels_command(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    await state.clear()
    await _show_channels(message, message.from_user.id)


@router.callback_query(F.data == "channels:add")
async def begin_add_channel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    await state.clear()
    await state.set_state(ChannelManagementStates.waiting_for_channel_reference)
    await callback.message.answer(
        "لینک عمومی کانال، @username یا شناسه منفی کانال را ارسال کن.\n\n"
        "Only the current Telegram channel creator can register it. The bot must be an "
        "administrator with permission to edit channel posts. "
        "Private invite links are not supported."
    )


@router.message(ChannelManagementStates.waiting_for_channel_reference)
async def receive_channel_reference(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.bot is None:
        return
    try:
        reference = _parse_channel_reference(message.text or "")
        chat = await message.bot.get_chat(chat_id=reference)
        chat_type = getattr(chat.type, "value", chat.type)
        if chat_type != "channel":
            raise ValueError("The supplied reference does not identify a Telegram channel.")
        record = await ChannelAccessService().verify_and_authorize(
            message.bot,
            int(chat.id),
            message.from_user.id,
            allow_registration=True,
        )
        if record.get("owner_user_id") != message.from_user.id:
            raise ChannelAccessDenied("Only the registered channel creator can add it here.")
    except ChannelLimitReached as exc:
        await message.answer(f"💎 {exc}")
        return
    except (ChannelAccessDenied, ValueError) as exc:
        await message.answer(f"⛔ {exc}")
        return
    except Exception:
        await message.answer(
            "Telegram نتوانست کانال را بررسی کند. نام کاربری یا دسترسی ربات را بررسی کن."
        )
        return
    await state.clear()
    await message.answer("✅ کانال با موفقیت در Q Diamond ثبت شد.")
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
        [InlineKeyboardButton(
            text="🗑 حذف این کانال / Remove channel",
            callback_data=f"channels:remove_channel:{chat_id}",
            style="danger",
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


@router.callback_query(F.data.startswith("channels:remove_channel:"))
async def prompt_remove_channel(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
        record = ChannelOwnershipStore().get(chat_id)
        if not isinstance(record, dict) or record.get("owner_user_id") != callback.from_user.id:
            raise ChannelAccessDenied("Only the registered channel owner can remove it.")
        await ChannelAccessService().verify_and_authorize(
            callback.bot, chat_id, callback.from_user.id
        )
    except (ValueError, ChannelAccessDenied) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    rows = [
        [InlineKeyboardButton(
            text="🗑 بله، همین کانال حذف شود / Confirm",
            callback_data=f"channels:confirm_remove:{chat_id}",
            style="danger",
        )],
        [InlineKeyboardButton(
            text="لغو / Cancel",
            callback_data=f"channels:open:{chat_id}",
        )],
    ]
    await callback.message.edit_text(
        f"حذف ثبت Q BUTTON برای «{record.get('title', chat_id)}»؟\n\n"
        "این کار فقط همین کانال و دسترسی مدیران Q BUTTON آن را حذف می‌کند؛ "
        "کانال تلگرام یا پیام‌های آن حذف نمی‌شوند.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("channels:confirm_remove:"))
async def confirm_remove_channel(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
        record = await ChannelAccessService().verify_and_authorize(
            callback.bot, chat_id, callback.from_user.id
        )
        if record.get("owner_user_id") != callback.from_user.id:
            raise ChannelAccessDenied("Only the registered channel owner can remove it.")
        ChannelOwnershipStore().remove_channel(chat_id, callback.from_user.id)
    except (ValueError, ChannelAccessDenied) as exc:
        await callback.message.answer(f"⛔ {exc}")
        return
    await callback.message.answer("✅ ثبت همین کانال و دسترسی‌های آن حذف شد.")
    await _show_channels(callback.message, callback.from_user.id)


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
