from __future__ import annotations

import html
import logging
from typing import Any

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.qcoin_service import (
    QCoinError,
    QCoinWalletService,
)
from bot.services.language_service import LanguageService
from bot.services.qdiamond_tiers import is_owner

router = Router(name="qcoin_handlers")
logger = logging.getLogger(__name__)


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _settings() -> dict[str, Any]:
    return FeatureSettingsStore().get("qcoin")


def _enabled() -> bool:
    try:
        return _settings().get("enabled") is True
    except Exception:
        logger.exception("Q Coin settings are unavailable.")
        return False


def _wallet() -> QCoinWalletService:
    return QCoinWalletService()


def _operation_key(message: Message, operation: str) -> str:
    user_id = message.from_user.id if message.from_user else 0
    return f"tg:{operation}:{user_id}:{message.chat.id}:{message.message_id}"


def _is_owner(user_id: int) -> bool:
    try:
        return is_owner(user_id)
    except (TypeError, ValueError):
        logger.exception("Q Coin owner configuration is invalid.")
        return False


_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def _digits(value: str) -> str:
    return value.translate(_DIGITS)


def _private_chat(message: Message) -> bool:
    chat_type = getattr(message.chat.type, "value", message.chat.type)
    return chat_type == "private"


def _amount(value: str) -> int:
    value = _digits(value)
    if not value.isascii() or not value.isdigit():
        raise ValueError("Amount must be a positive whole number.")
    number = int(value)
    if number <= 0:
        raise ValueError("Amount must be a positive whole number.")
    return number


@router.message(Command("qcoin", "wallet"))
async def qcoin_balance(message: Message) -> None:
    if message.from_user is None:
        return
    if not _private_chat(message):
        await message.answer("برای حفظ حریم خصوصی، کیف پول را در گفتگوی خصوصی ربات باز کن.")
        return
    if not _enabled():
        await message.answer("Q Coin is disabled. The owner can enable it in /feature_settings.")
        return
    balance = _wallet().balance(message.from_user.id)
    unit = html.escape(str(_settings().get("unit_name", "Q Coin")))
    if _language(message.from_user.id) == "fa":
        await message.answer(
            f"<b>کیف پول Q Coin</b>\n\nموجودی: <b>{balance:,} {unit}</b>"
            "\n\nبرای سوابق: /qcoin_history"
        )
    else:
        await message.answer(
            f"<b>Q Coin Wallet</b>\n\nBalance: <b>{balance:,} {unit}</b>"
            "\n\nHistory: /qcoin_history"
        )


@router.message(Command("qcoin_history"))
async def qcoin_history(message: Message, command: CommandObject) -> None:
    if message.from_user is None:
        return
    if not _private_chat(message):
        await message.answer("برای حفظ حریم خصوصی، تاریخچه را در گفتگوی خصوصی ربات ببین.")
        return
    if not _enabled():
        await message.answer("Q Coin is disabled. The owner can enable it in /feature_settings.")
        return
    try:
        raw = _digits((command.args or "").strip())
        limit = int(raw) if raw else int(_settings().get("history_page_size", 10))
        records = _wallet().history(message.from_user.id, limit=limit)
    except (ValueError, QCoinError) as exc:
        await message.answer(html.escape(str(exc)))
        return
    if not records:
        empty_text = (
            "هنوز تراکنشی ثبت نشده است."
            if _language(message.from_user.id) == "fa"
            else "No transactions yet."
        )
        await message.answer(empty_text)
        return
    heading = (
        "<b>تاریخچه Q Coin</b>"
        if _language(message.from_user.id) == "fa"
        else "<b>Q Coin History</b>"
    )
    lines = [heading]
    labels = {
        "admin_credit": "شارژ مالک / Owner credit",
        "admin_debit": "کسر توسط مالک / Owner debit",
        "transfer_in": "دریافت / Received",
        "transfer_out": "انتقال / Sent",
        "spend": "مصرف / Spent",
        "purchase_button_pack_10": "خرید بسته ۱۰ دکمه / 10-button pack",
    }
    for item in records:
        delta = int(item.get("delta", 0))
        sign = "+" if delta > 0 else ""
        label = labels.get(str(item.get("type")), str(item.get("type")))
        reason = html.escape(str(item.get("reason", ""))[:80])
        when = html.escape(str(item.get("created_at", ""))[:16].replace("T", " "))
        lines.append(f"\n• <b>{sign}{delta:,}</b> · {label}\n  {reason}\n  <code>{when}</code>")
    await message.answer("\n".join(lines))


@router.message(Command("qcoin_transfer"))
async def qcoin_transfer(message: Message, command: CommandObject) -> None:
    if message.from_user is None:
        return
    if not _private_chat(message):
        await message.answer("انتقال Q Coin فقط در گفتگوی خصوصی انجام می‌شود.")
        return
    try:
        parts = (command.args or "").split(maxsplit=2)
        target_id = _digits(parts[0]) if parts else ""
        if len(parts) < 2 or not target_id.isascii() or not target_id.isdigit():
            raise ValueError("Usage: /qcoin_transfer USER_ID AMOUNT [NOTE]")
        recipient = int(_digits(parts[0]))
        amount = _amount(parts[1])
        reason = parts[2] if len(parts) > 2 else "User transfer"
        try:
            recipient_chat = await message.bot.get_chat(chat_id=recipient)
        except TelegramAPIError as exc:
            raise ValueError("The recipient must open the bot before receiving Q Coin.") from exc
        recipient_type = getattr(
            recipient_chat.type, "value", recipient_chat.type
        )
        if recipient_type != "private":
            raise ValueError("Q Coin can only be transferred to a private Telegram user.")
        result = _wallet().transfer(
            message.from_user.id,
            recipient,
            amount,
            idempotency_key=_operation_key(message, "transfer"),
            reason=reason,
        )
    except (ValueError, QCoinError) as exc:
        await message.answer(html.escape(str(exc)))
        return
    await message.answer(
        f"✅ انتقال {amount:,} Q Coin به کاربر <code>{recipient}</code> ثبت شد.\n"
        f"شناسه: <code>{html.escape(str(result['transfer_id']))}</code>"
    )


@router.message(Command("qcoin_grant"))
async def qcoin_grant(message: Message, command: CommandObject) -> None:
    if message.from_user is None or not _is_owner(message.from_user.id):
        await message.answer("این فرمان فقط برای مالک ربات است.")
        return
    if not _private_chat(message):
        await message.answer("فرمان‌های مدیریتی Q Coin فقط در گفتگوی خصوصی قابل استفاده‌اند.")
        return
    try:
        parts = (command.args or "").split(maxsplit=2)
        target_id = _digits(parts[0]) if parts else ""
        if len(parts) != 3 or not target_id.isascii() or not target_id.isdigit():
            raise ValueError("Usage: /qcoin_grant USER_ID AMOUNT REASON")
        user_id = int(target_id)
        amount = _amount(parts[1])
        entry = _wallet().credit(
            user_id,
            amount,
            actor_id=message.from_user.id,
            reason=parts[2],
            idempotency_key=_operation_key(message, "grant"),
        )
    except (ValueError, QCoinError) as exc:
        await message.answer(html.escape(str(exc)))
        return
    await message.answer(
        f"✅ {amount:,} Q Coin به <code>{user_id}</code> اضافه شد. موجودی جدید: "
        f"<b>{entry['balance_after']:,}</b>"
    )


@router.message(Command("qcoin_debit"))
async def qcoin_debit(message: Message, command: CommandObject) -> None:
    if message.from_user is None or not _is_owner(message.from_user.id):
        await message.answer("این فرمان فقط برای مالک ربات است.")
        return
    if not _private_chat(message):
        await message.answer("فرمان‌های مدیریتی Q Coin فقط در گفتگوی خصوصی قابل استفاده‌اند.")
        return
    try:
        parts = (command.args or "").split(maxsplit=2)
        target_id = _digits(parts[0]) if parts else ""
        if len(parts) != 3 or not target_id.isascii() or not target_id.isdigit():
            raise ValueError("Usage: /qcoin_debit USER_ID AMOUNT REASON")
        user_id = int(target_id)
        amount = _amount(parts[1])
        entry = _wallet().debit(
            user_id,
            amount,
            actor_id=message.from_user.id,
            reason=parts[2],
            idempotency_key=_operation_key(message, "debit"),
        )
    except (ValueError, QCoinError) as exc:
        await message.answer(html.escape(str(exc)))
        return
    await message.answer(
        f"✅ {amount:,} Q Coin از <code>{user_id}</code> کسر شد. موجودی جدید: "
        f"<b>{entry['balance_after']:,}</b>"
    )


@router.message(Command("qcoin_balance"))
async def qcoin_admin_balance(message: Message, command: CommandObject) -> None:
    if message.from_user is None or not _is_owner(message.from_user.id):
        await message.answer("این فرمان فقط برای مالک ربات است.")
        return
    if not _private_chat(message):
        await message.answer("فرمان‌های مدیریتی Q Coin فقط در گفتگوی خصوصی قابل استفاده‌اند.")
        return
    raw = _digits((command.args or "").strip())
    if not raw.isascii() or not raw.isdigit() or int(raw) <= 0:
        await message.answer("Usage: /qcoin_balance USER_ID")
        return
    user_id = int(raw)
    try:
        balance = _wallet().balance(user_id)
    except QCoinError as exc:
        await message.answer(html.escape(str(exc)))
        return
    await message.answer(f"موجودی <code>{user_id}</code>: <b>{balance:,} Q Coin</b>")


__all__ = ["router"]

# QCOIN_BUTTON_PACK_HISTORY_STAGE10
