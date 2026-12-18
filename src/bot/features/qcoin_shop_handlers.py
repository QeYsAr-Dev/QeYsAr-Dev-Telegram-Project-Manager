from __future__ import annotations

import html
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.qcoin_service import QCoinError, QCoinWalletService
from bot.services.language_service import LanguageService
from bot.services.plan_service import PREMIUM_PLAN, get_user_plan

router = Router(name="qcoin_shop_handlers")
logger = logging.getLogger(__name__)


def _private(message: Message) -> bool:
    chat_type = getattr(message.chat.type, "value", message.chat.type)
    return chat_type == "private"


def _private_callback(callback: CallbackQuery) -> bool:
    message = callback.message
    return isinstance(message, Message) and _private(message)


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _settings() -> dict:
    return FeatureSettingsStore().get("qcoin")


def _wallet() -> QCoinWalletService:
    return QCoinWalletService()


def _available(settings: dict) -> bool:
    return (
        settings.get("enabled") is True
        and settings.get("button_pack_10_enabled") is True
        and type(settings.get("button_pack_10_price")) is int
        and settings["button_pack_10_price"] > 0
    )


def _already_has_ten_button_access(user_id: int, wallet: QCoinWalletService) -> bool:
    return (
        get_user_plan(user_id) == PREMIUM_PLAN
        and not wallet.has_active_button_pack(user_id)
    )


def _shop_keyboard(*, language: str, available: bool) -> InlineKeyboardMarkup:
    rows = []
    if available:
        rows.append(
            [
                InlineKeyboardButton(
                    text="خرید بسته ۱۰ دکمه" if language == "fa" else "Buy 10-button pack",
                    callback_data="qcoinshop:confirm:button_pack_10",
                    style="success",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔄 به‌روزرسانی" if language == "fa" else "🔄 Refresh",
                callback_data="qcoinshop:refresh",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _shop_message(user_id: int, language: str) -> tuple[str, InlineKeyboardMarkup]:
    settings = _settings()
    unit = html.escape(str(settings.get("unit_name", "Q Coin")))
    balance = _wallet().balance(user_id) if settings.get("enabled") is True else 0
    price = int(settings.get("button_pack_10_price", 0))
    days = int(settings.get("button_pack_10_duration_days", 30))
    wallet = _wallet()
    active = wallet.has_active_button_pack(user_id)
    already_included = get_user_plan(user_id) == PREMIUM_PLAN and not active
    available = _available(settings) and not already_included

    if language == "fa":
        status = "فعال ✅" if active else "فعال نیست ◽"
        body = (
            "<h2>فروشگاه Q Coin</h2>"
            "<h3>بسته ۱۰ دکمه</h3>"
            f"<p>با خرید این بسته، سقف ساخت دکمه برای هر پست تا ۱۰ دکمه افزایش پیدا می‌کند.</p>"
            f"<blockquote><p><b>قیمت:</b> <mark>{price:,} {unit}</mark></p>"
            f"<p><b>مدت اعتبار:</b> {days} روز</p>"
            f"<p><b>موجودی شما:</b> {balance:,} {unit}</p>"
            f"<p><b>وضعیت بسته:</b> {status}</p></blockquote>"
        )
        if already_included:
            body += (
                "<p>پلن فعلی شما از قبل امکان ساخت ۱۰ دکمه را دارد؛ "
                "نیازی به خرید این بسته نیست.</p>"
            )
        elif not available:
            body += "<p>فروش این بسته فعلاً توسط مالک غیرفعال است یا قیمت آن تعیین نشده است.</p>"
        if active:
            body += "<p>خرید مجدد، مدت اعتبار باقی‌مانده را تمدید می‌کند.</p>"
    else:
        status = "Active ✅" if active else "Inactive ◽"
        body = (
            "<h2>Q Coin Shop</h2><h3>10-button pack</h3>"
            "<p>Purchase this pack to raise your button limit to 10 buttons per post.</p>"
            f"<blockquote><p><b>Price:</b> <mark>{price:,} {unit}</mark></p>"
            f"<p><b>Duration:</b> {days} days</p>"
            f"<p><b>Your balance:</b> {balance:,} {unit}</p>"
            f"<p><b>Pack status:</b> {status}</p></blockquote>"
        )
        if already_included:
            body += (
                "<p>Your current plan already includes the 10-button limit. "
                "No purchase is needed.</p>"
            )
        elif not available:
            body += (
                "<p>Sales are disabled by the owner or the pack price has not been configured.</p>"
            )
        if active:
            body += "<p>Purchasing again extends the current expiry date.</p>"
    return body, _shop_keyboard(language=language, available=available)


async def _send_shop(message: Message, user_id: int, language: str) -> None:
    settings = _settings()
    if settings.get("enabled") is not True:
        await message.answer("Q Coin is disabled by the bot owner.")
        return
    body, keyboard = await _shop_message(user_id, language)
    await message.answer(body, reply_markup=keyboard, parse_mode="HTML")


@router.message(Command("qcoin_shop"))
async def qcoin_shop(message: Message) -> None:
    if message.from_user is None:
        return
    if not _private(message):
        await message.answer("فروشگاه Q Coin را فقط در گفتگوی خصوصی ربات باز کن.")
        return
    try:
        await _send_shop(message, message.from_user.id, _language(message.from_user.id))
    except QCoinError as exc:
        await message.answer(html.escape(str(exc)))
    except Exception:
        logger.exception("Unable to render Q Coin shop.")
        await message.answer("فروشگاه فعلاً در دسترس نیست. کمی بعد دوباره تلاش کن.")


@router.message(Command("qcoin_buy_buttons10"))
async def qcoin_buy_buttons10(message: Message) -> None:
    if message.from_user is None:
        return
    if not _private(message):
        await message.answer("خرید بسته Q Coin فقط در گفتگوی خصوصی انجام می‌شود.")
        return
    try:
        wallet = _wallet()
        if _already_has_ten_button_access(message.from_user.id, wallet):
            already_text = (
                "پلن فعلی شما از قبل امکان ساخت ۱۰ دکمه را دارد."
                if _language(message.from_user.id) == "fa"
                else "Your current plan already includes the 10-button limit."
            )
            await message.answer(already_text)
            return
        result = wallet.purchase_button_pack_10(
            message.from_user.id,
            idempotency_key=(
                f"qcoin-button-pack-message:{message.chat.id}:{message.message_id}"
            ),
        )
    except (ValueError, QCoinError) as exc:
        await message.answer(html.escape(str(exc)))
        return
    if _language(message.from_user.id) == "fa":
        receipt = (
            "✅ بسته ۱۰ دکمه فعال شد.\n"
            f"مبلغ: <b>{result['price']:,} Q Coin</b>\n"
            f"اعتبار تا: <code>{html.escape(result['expires_at'])}</code>\n"
            f"موجودی جدید: <b>{result['balance_after']:,} Q Coin</b>"
        )
    else:
        receipt = (
            "✅ The 10-button pack is active.\n"
            f"Price: <b>{result['price']:,} Q Coin</b>\n"
            f"Expires: <code>{html.escape(result['expires_at'])}</code>\n"
            f"New balance: <b>{result['balance_after']:,} Q Coin</b>"
        )
    await message.answer(receipt)


@router.callback_query(F.data == "qcoinshop:refresh")
async def refresh_qcoin_shop(callback: CallbackQuery) -> None:
    await callback.answer()
    if not _private_callback(callback):
        return
    message = callback.message
    assert isinstance(message, Message)
    try:
        body, keyboard = await _shop_message(
            callback.from_user.id,
            _language(callback.from_user.id),
        )
        await message.edit_text(body, reply_markup=keyboard, parse_mode="HTML")
    except QCoinError as exc:
        await message.edit_text(html.escape(str(exc)))


@router.callback_query(F.data == "qcoinshop:confirm:button_pack_10")
async def confirm_qcoin_pack(callback: CallbackQuery) -> None:
    await callback.answer()
    if not _private_callback(callback):
        return
    message = callback.message
    assert isinstance(message, Message)
    try:
        settings = _settings()
        wallet = _wallet()
        if _already_has_ten_button_access(callback.from_user.id, wallet):
            already_text = (
                "پلن فعلی شما از قبل امکان ساخت ۱۰ دکمه را دارد."
                if _language(callback.from_user.id) == "fa"
                else "Your current plan already includes the 10-button limit."
            )
            await message.edit_text(already_text)
            return
        if not _available(settings):
            await message.edit_text("فروش بسته در حال حاضر فعال نیست.")
            return
        language = _language(callback.from_user.id)
        price = int(settings["button_pack_10_price"])
        duration = int(settings["button_pack_10_duration_days"])
        unit = html.escape(str(settings.get("unit_name", "Q Coin")))
        text = (
            f"<h2>تأیید خرید بسته ۱۰ دکمه</h2>"
            f"<p>مبلغ <b>{price:,} {unit}</b> از کیف پول کسر شود؟</p>"
            f"<p>اعتبار: {duration} روز</p>"
            if language == "fa"
            else (
                f"<h2>Confirm 10-button pack</h2>"
                f"<p>Spend <b>{price:,} {unit}</b> from your wallet?</p>"
                f"<p>Duration: {duration} days</p>"
            )
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ تأیید خرید" if language == "fa" else "✅ Confirm purchase",
                        callback_data="qcoinshop:buy:button_pack_10",
                        style="success",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="انصراف" if language == "fa" else "Cancel",
                        callback_data="qcoinshop:refresh",
                        style="danger",
                    )
                ],
            ]
        )
        await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except QCoinError as exc:
        await message.edit_text(html.escape(str(exc)))


@router.callback_query(F.data == "qcoinshop:buy:button_pack_10")
async def buy_qcoin_pack(callback: CallbackQuery) -> None:
    await callback.answer()
    if not _private_callback(callback):
        return
    message = callback.message
    assert isinstance(message, Message)
    try:
        wallet = _wallet()
        if _already_has_ten_button_access(callback.from_user.id, wallet):
            already_text = (
                "پلن فعلی شما از قبل امکان ساخت ۱۰ دکمه را دارد."
                if _language(callback.from_user.id) == "fa"
                else "Your current plan already includes the 10-button limit."
            )
            await message.edit_text(already_text)
            return
        result = wallet.purchase_button_pack_10(
            callback.from_user.id,
            idempotency_key=f"qcoin-button-pack-callback:{callback.id}",
        )
    except (ValueError, QCoinError) as exc:
        await message.edit_text(html.escape(str(exc)))
        return
    language = _language(callback.from_user.id)
    if language == "fa":
        text = (
            "<h2>✅ خرید با موفقیت انجام شد</h2>"
            "<p>سقف دکمه‌های شما تا ۱۰ دکمه افزایش یافت.</p>"
            f"<p>اعتبار تا: <code>{html.escape(result['expires_at'])}</code></p>"
            f"<p>موجودی: <b>{result['balance_after']:,} Q Coin</b></p>"
        )
    else:
        text = (
            "<h2>✅ Purchase successful</h2><p>Your button limit is now 10 per post.</p>"
            f"<p>Expires: <code>{html.escape(result['expires_at'])}</code></p>"
            f"<p>Balance: <b>{result['balance_after']:,} Q Coin</b></p>"
        )
    await message.edit_text(text, parse_mode="HTML")


__all__ = ["router"]

# QCOIN_BUTTON_PACK_SHOP_STAGE10
