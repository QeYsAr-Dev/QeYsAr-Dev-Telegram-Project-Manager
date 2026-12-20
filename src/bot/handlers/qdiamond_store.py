from __future__ import annotations

import html
import logging
from datetime import UTC, datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from bot.services.channel_ownership import ChannelOwnershipStore
from bot.services.language_service import LanguageService
from bot.services.qdiamond_commerce import (
    QDiamondOrderError,
    QDiamondPurchaseOrderStore,
)
from bot.services.qdiamond_tiers import (
    TIER_ORDER,
    QDiamondTierService,
    is_owner,
)
from bot.services.rich_message_service import build_rich_message

CREATOR_CHANNEL_URL = "https://t.me/QeYsAr_Dev"

router = Router()
logger = logging.getLogger(__name__)

TIERS = ("diamond_1", "diamond_2", "diamond_3")

TIER_LABELS = {
    "diamond_1": ("Diamond I", "الماس یک"),
    "diamond_2": ("Diamond II", "الماس دو"),
    "diamond_3": ("Diamond III", "الماس سه"),
}

TIER_FEATURES = {
    "diamond_1": ("واکنش‌ها، پیام پایه، متن، دکمه و پیش‌نمایش"),
    "diamond_2": ("تمام امکانات سطح یک، بلوک‌های پیشرفته، رسانه، قالب و فرم"),
    "diamond_3": ("تمام قابلیت‌های فعال Q BUTTON و بالاترین محدودیت‌ها"),
}


class QDiamondAdminStates(StatesGroup):
    waiting_for_price = State()
    waiting_for_duration = State()
    waiting_for_channels_limit = State()
    waiting_for_buttons_limit = State()
    waiting_for_media_limit = State()


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _tier_label(tier: str, language: str) -> str:
    english, persian = TIER_LABELS[tier]
    return persian if language == "fa" else english


def _text(language: str, fa: str, en: str) -> str:
    return fa if language == "fa" else en


def build_qdiamond_store_message(
    language: str,
    *,
    owner_access: bool,
    subscription: dict | None,
    plans: dict,
    channel_usage: tuple[int, int | None] | None = None,
):
    """Build the Q Diamond page with a native in-message creator button."""
    from aiogram.types import (
        InputRichBlockButtons,
        InputRichBlockDivider,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichMessage,
        RichMessageButton,
    )

    fa = language == "fa"
    title = "Q Diamond" if owner_access else ("فروشگاه Q Diamond" if fa else "Q Diamond Store")
    blocks = [
        InputRichBlockSectionHeading(text=title, size=1),
    ]

    if owner_access:
        blocks.append(
            InputRichBlockParagraph(
                text=(
                    "دسترسی مالک به‌صورت دائمی و بدون پرداخت فعال است."
                    if fa
                    else "Owner access is permanent and requires no payment."
                )
            )
        )
    else:
        blocks.extend(
            [
                InputRichBlockParagraph(
                    text=(
                        "سه سطح اشتراک برای امکانات مختلف Q BUTTON."
                        if fa
                        else "Three subscription levels for Q BUTTON features."
                    )
                ),
                InputRichBlockParagraph(
                    text=(
                        "پرداخت اشتراک دیجیتال از طریق Telegram Stars انجام می‌شود."
                        if fa
                        else "Digital subscription payments use Telegram Stars."
                    )
                ),
                InputRichBlockParagraph(
                    text=(
                        "سقف رسانه هر پیام از کمترین مقدارِ سهمیه پلن، تنظیمات Media Studio "
                        "و محدودیت فنی ۱۰ رسانه‌ای آلبوم تلگرام محاسبه می‌شود. "
                        "سقف فنی استودیوی پیام برای دکمه‌ها ۵۰ عدد است."
                        if fa
                        else "The effective media allowance is the lowest of the plan quota, "
                        "the Media Studio setting, and Telegram's 10-item album limit. "
                        "The Rich Message Studio has a hard maximum of 50 buttons per message."
                    )
                ),
            ]
        )

        if subscription:
            expiry_text = subscription.get("expires_at")
            label = _tier_label(str(subscription.get("tier", "free")), language)
            if isinstance(expiry_text, str):
                expiry = datetime.fromisoformat(expiry_text).astimezone(UTC)
                suffix = (
                    f" · انقضا UTC: {expiry:%Y-%m-%d %H:%M}"
                    if fa
                    else f" · Expires UTC: {expiry:%Y-%m-%d %H:%M}"
                )
            else:
                suffix = ""
            blocks.append(
                InputRichBlockParagraph(
                    text=(
                        f"اشتراک فعال: {label}{suffix}"
                        if fa
                        else f"Active subscription: {label}{suffix}"
                    )
                )
            )
        else:
            blocks.append(
                InputRichBlockParagraph(text="وضعیت فعلی: رایگان" if fa else "Current status: Free")
            )

        descriptions = {
            "diamond_1": (
                "واکنش‌ها، پیام پایه، متن، دکمه و پیش‌نمایش"
                if fa
                else "Reactions, basic rich messages, text, buttons and preview."
            ),
            "diamond_2": (
                "تمام امکانات سطح یک، بلوک‌های پیشرفته، رسانه، قالب و فرم"
                if fa
                else "Tier I plus advanced blocks, media, templates and forms."
            ),
            "diamond_3": (
                "تمام قابلیت‌های فعال Q BUTTON و بالاترین محدودیت‌ها"
                if fa
                else "All enabled Q BUTTON features and highest limits."
            ),
        }

        any_purchase_option = False
        for tier in TIERS:
            plan = plans.get(tier, {})
            if not isinstance(plan, dict):
                continue

            label = _tier_label(tier, language)
            price = plan.get("price")
            duration = plan.get("duration_days", 30)
            enabled = plan.get("enabled") is True
            valid_price = isinstance(price, int) and not isinstance(price, bool) and price > 0
            any_purchase_option = any_purchase_option or (enabled and valid_price)

            tier_limits = plan.get("limits", {})
            if not isinstance(tier_limits, dict):
                tier_limits = {}
            tier_channel_limit = tier_limits.get("channels")
            tier_button_limit = tier_limits.get("buttons_per_message", 0)
            tier_media_limit = tier_limits.get("media_per_message", 0)
            channel_text = "نامحدود" if tier_channel_limit is None else str(tier_channel_limit)
            button_text = "نامحدود" if tier_button_limit is None else str(tier_button_limit)
            media_text = "نامحدود" if tier_media_limit is None else str(tier_media_limit)
            if fa:
                price_text = f"{price} ستاره ⭐" if valid_price else "قیمت هنوز تنظیم نشده"
                status = "فعال" if enabled else "غیرفعال"
                detail = (
                    f"{duration} روز · {descriptions[tier]} · "
                    f"کانال: {channel_text} · دکمه هر پیام: {button_text} · "
                    f"سقف پلن رسانه: {media_text} · قیمت: {price_text} · فروش: {status}"
                )
            else:
                price_text = f"{price} Stars ⭐" if valid_price else "Price not configured"
                status = "Enabled" if enabled else "Disabled"
                detail = (
                    f"{duration} days · {descriptions[tier]} · Channels: {channel_text} · "
                    f"Buttons/message: {button_text} · Plan media quota: {media_text} · "
                    f"Price: {price_text} · Sale: {status}"
                )

            blocks.extend(
                [
                    InputRichBlockDivider(),
                    InputRichBlockSectionHeading(text=label, size=2),
                    InputRichBlockParagraph(text=detail),
                ]
            )

        if not any_purchase_option:
            blocks.append(
                InputRichBlockParagraph(
                    text=(
                        "فروش پلن‌ها هنوز توسط مالک قیمت‌گذاری و فعال نشده است."
                        if fa
                        else "Plan prices and sales have not been configured by the owner yet."
                    )
                )
            )

    if channel_usage is not None:
        channel_count, channel_limit = channel_usage
        limit_text = "نامحدود" if channel_limit is None else str(channel_limit)
        limit_text_en = "Unlimited" if channel_limit is None else str(channel_limit)
        usage_text = (
            f"کانال‌های ثبت‌شده: {channel_count} از {limit_text}"
            if fa
            else f"Registered channels: {channel_count} of {limit_text_en}"
        )
        blocks.append(InputRichBlockParagraph(text=usage_text))

    blocks.extend(
        [
            InputRichBlockDivider(),
            InputRichBlockParagraph(
                text=(
                    "برای دریافت اطلاعیه‌ها و آخرین به‌روزرسانی‌ها، کانال سازنده را دنبال کن."
                    if fa
                    else "Follow the creator channel for announcements and updates."
                )
            ),
            InputRichBlockButtons(
                buttons=[
                    RichMessageButton(
                        text="📢 کانال سازنده" if fa else "📢 Creator Channel",
                        url=CREATOR_CHANNEL_URL,
                        style="success",
                    )
                ],
                align="center",
            ),
        ]
    )
    return InputRichMessage(blocks=blocks, is_rtl=fa)


async def show_store_page(
    message: Message, language: str, *, edit: bool = False
) -> None:
    if message.from_user is None:
        return

    user_id = message.from_user.id
    tiers = QDiamondTierService()
    plans = tiers.get_plans()["plans"]
    subscription = tiers.get_subscription(user_id)
    channel_count = len(ChannelOwnershipStore().list_for_owner(user_id))
    channel_limit = tiers.get_limit(user_id, "channels")

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="🔙 بازگشت به داشبورد" if language == "fa" else "🔙 Dashboard",
                callback_data="dashboard:home",
                style="primary",
            )
        ]
    ]

    owner_access = is_owner(user_id)
    current_rank = TIER_ORDER.get(str(subscription.get("tier")), 0) if subscription else 0

    if not owner_access:
        for tier in TIERS:
            plan = plans.get(tier, {})
            if not isinstance(plan, dict):
                continue
            price = plan.get("price")
            enabled = plan.get("enabled") is True
            if (
                enabled
                and isinstance(price, int)
                and not isinstance(price, bool)
                and price > 0
                and TIER_ORDER[tier] >= current_rank
            ):
                label = _tier_label(tier, language)
                rows.append(
                    [
                        InlineKeyboardButton(
                            text=(
                                f"💎 خرید {label} · {price} ⭐"
                                if language == "fa"
                                else f"💎 Buy {label} · {price} ⭐"
                            )[:64],
                            callback_data=f"qds:buy:{tier}",
                            style="success",
                        )
                    ]
                )

    rows.append(
        [
            InlineKeyboardButton(
                text=("📡 مدیریت کانال‌های من" if language == "fa" else "📡 Manage my channels"),
                callback_data="channels:list",
                style="primary",
            )
        ]
    )

    rows.append(
        [
            InlineKeyboardButton(
                text=(
                    "✍️ انتشار پیام HTML پیشرفته"
                    if language == "fa"
                    else "✍️ Advanced HTML channel post"
                ),
                callback_data="richpost:begin",
                style="success",
            )
        ]
    )

    rows.append(
        [
            InlineKeyboardButton(
                text=("📘 راهنمای HTML" if language == "fa" else "📘 HTML guide"),
                callback_data="htmlcap:help",
                style="primary",
            ),
            InlineKeyboardButton(
                text=("🧩 قالب‌های HTML" if language == "fa" else "🧩 HTML templates"),
                callback_data="htmlcap:templates",
                style="primary",
            ),
        ]
    )

    rich_message = build_qdiamond_store_message(
        language,
        owner_access=owner_access,
        subscription=subscription,
        plans=plans,
        channel_usage=(channel_count, channel_limit),
    )
    markup = InlineKeyboardMarkup(inline_keyboard=rows)
    if edit:
        await message.edit_text(rich_message=rich_message, reply_markup=markup)
    else:
        await message.answer_rich(rich_message=rich_message, reply_markup=markup)


@router.callback_query(F.data == "qds:home")
async def qdiamond_home_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await callback.answer()
    await state.clear()
    await show_store_page(
        callback.message,
        _language(callback.from_user.id),
        edit=True,
    )


@router.callback_query(F.data.startswith("qds:buy:"))
async def buy_qdiamond(callback: CallbackQuery) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    if callback.message.chat.type != "private":
        await callback.answer(
            "Open the bot in a private chat to purchase.",
            show_alert=True,
        )
        return

    await callback.answer()

    tier = (callback.data or "").rsplit(":", 1)[-1]

    if tier not in TIERS:
        return

    language = _language(callback.from_user.id)

    try:
        order = QDiamondPurchaseOrderStore().create_order(
            callback.from_user.id,
            tier,
        )
    except (ValueError, QDiamondOrderError) as exc:
        await callback.message.answer(str(exc))
        return
    except Exception:
        logger.exception("Unable to create Q Diamond order.")
        await callback.message.answer(
            "ساخت سفارش انجام نشد. دوباره تلاش کن."
            if language == "fa"
            else "Unable to create the order. Please try again."
        )
        return

    label = _tier_label(tier, language)

    await callback.message.answer_invoice(
        title=f"Q Diamond {tier[-1]}",
        description=f"{label} subscription for {order['duration_days']} days.",
        payload=f"qd:{order['order_id']}",
        provider_token="",
        currency="XTR",
        prices=[
            LabeledPrice(
                label=f"Q Diamond {tier[-1]}",
                amount=order["stars_amount"],
            )
        ],
    )


@router.pre_checkout_query()
async def qdiamond_pre_checkout(query: PreCheckoutQuery) -> None:
    payload = query.invoice_payload or ""

    if not payload.startswith("qd:"):
        await query.answer(
            ok=False,
            error_message="This invoice is not a valid Q Diamond order.",
        )
        return

    order_id = payload[3:]

    try:
        valid = QDiamondPurchaseOrderStore().validate_pre_checkout(
            order_id,
            query.from_user.id,
            query.total_amount,
            query.currency,
        )
    except Exception:
        logger.exception("Q Diamond pre-checkout validation failed.")
        valid = False

    if not valid:
        await query.answer(
            ok=False,
            error_message="This Q Diamond invoice is invalid or expired. Create a new order.",
        )
        return

    await query.answer(ok=True)


@router.message(F.successful_payment)
async def qdiamond_successful_payment(message: Message) -> None:
    if message.from_user is None or message.successful_payment is None:
        return

    payment = message.successful_payment
    payload = payment.invoice_payload or ""

    if not payload.startswith("qd:"):
        return

    order_id = payload[3:]
    tiers = QDiamondTierService()
    orders = QDiamondPurchaseOrderStore(tiers=tiers)
    order = orders.get_order(order_id)

    if (
        not order
        or order.get("user_id") != message.from_user.id
        or order.get("currency") != payment.currency
        or payment.currency != "XTR"
        or order.get("stars_amount") != payment.total_amount
    ):
        logger.error(
            "Unmatched Q Diamond successful payment: order=%s user=%s",
            order_id,
            message.from_user.id,
        )
        await message.answer(
            "پرداخت دریافت شده اما سفارش تطبیق ندارد. به پشتیبانی پیام بده و دوباره پرداخت نکن."
            if _language(message.from_user.id) == "fa"
            else (
                "Payment received but the order could not be matched. "
                "Contact support and do not pay again."
            )
        )
        return

    try:
        # First record the received charge. A retry will be idempotent.
        orders.mark_paid(
            order_id,
            message.from_user.id,
            payment.total_amount,
            payment.telegram_payment_charge_id,
        )

        # Then grant the exact tier using a unique Telegram charge reference.
        expiry = tiers.activate_paid_subscription(
            message.from_user.id,
            str(order["tier"]),
            payment_reference=payment.telegram_payment_charge_id,
            order_id=order_id,
            stars_amount=payment.total_amount,
            duration_days=int(order["duration_days"]),
        )

        orders.mark_fulfilled(order_id)

    except Exception:
        logger.exception("Q Diamond payment fulfillment needs reconciliation.")
        await message.answer(
            (
                "پرداخت ثبت شده اما فعال‌سازی کامل نشده است. "
                "سفارش برای بررسی مدیر ذخیره شده؛ دوباره پرداخت نکن."
            )
            if _language(message.from_user.id) == "fa"
            else (
                "Payment was recorded but activation is incomplete. "
                "The order is saved for admin reconciliation. Do not pay again."
            )
        )
        return

    language = _language(message.from_user.id)
    label = _tier_label(str(order["tier"]), language)

    receipt = (
        f"<h2>پرداخت موفق بود ✅</h2>"
        f"<p>اشتراک {html.escape(label)} فعال شد.</p>"
        f"<p>مبلغ: {payment.total_amount} ستاره</p>"
        f"<p>انقضا UTC: {expiry:%Y-%m-%d %H:%M}</p>"
        if language == "fa"
        else f"<h2>Payment successful ✅</h2>"
        f"<p>{html.escape(label)} is active.</p>"
        f"<p>Paid: {payment.total_amount} Stars</p>"
        f"<p>Expires UTC: {expiry:%Y-%m-%d %H:%M}</p>"
    )

    await message.answer_rich(rich_message=build_rich_message(receipt, language))


@router.message(Command("paysupport"))
async def qdiamond_payment_support(message: Message) -> None:
    if _language(message.from_user.id if message.from_user else 0) == "fa":
        await message.answer(
            "پشتیبانی پرداخت Q Diamond\n\n"
            "برای پیگیری مشکل پرداخت، شناسه سفارش و رسید تلگرام را به "
            "@QeYsAr_Dev ارسال کن.\n"
            "تا بررسی سفارش، پرداخت را تکرار نکن."
        )
    else:
        await message.answer(
            "Q Diamond Payment Support\n\n"
            "For payment issues, send your order ID and Telegram receipt to "
            "@QeYsAr_Dev.\n"
            "Do not repeat a payment while your order is being reviewed."
        )


# ============================================================
# OWNER ADMIN PANEL
# ============================================================


def _admin_keyboard(plans: dict) -> InlineKeyboardMarkup:
    rows = []

    for tier in TIERS:
        plan = plans.get(tier, {})

        if not isinstance(plan, dict):
            continue

        price = plan.get("price")
        duration = plan.get("duration_days", 30)
        enabled = plan.get("enabled") is True

        label = TIER_LABELS[tier][0]
        price_label = f"💰 {label}: {price} ⭐" if price else f"💰 {label}: بدون قیمت"
        duration_label = f"🗓 {duration} روز"

        rows.append(
            [
                InlineKeyboardButton(
                    text=price_label[:64],
                    callback_data=f"qdm:price:{tier}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text=duration_label,
                    callback_data=f"qdm:duration:{tier}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🟢 فعال" if enabled else "🔴 غیرفعال",
                    callback_data=f"qdm:toggle:{tier}",
                    style="success" if enabled else "danger",
                ),
            ]
        )
        channel_limit = plan.get("limits", {}).get("channels")
        channel_label = "نامحدود" if channel_limit is None else str(channel_limit)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📡 کانال‌های {label}: {channel_label}"[:64],
                    callback_data=f"qdm:channels:{tier}",
                    style="primary",
                )
            ]
        )
        limits = plan.get("limits", {})
        if not isinstance(limits, dict):
            limits = {}
        button_limit = limits.get("buttons_per_message", 0)
        media_limit = limits.get("media_per_message", 0)
        button_label = "∞" if button_limit is None else str(button_limit)
        media_label = "∞" if media_limit is None else str(media_limit)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🔘 دکمه پیام {label}: {button_label}"[:64],
                    callback_data=f"qdm:buttons:{tier}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text=f"🖼 رسانه {label}: {media_label}"[:64],
                    callback_data=f"qdm:media:{tier}",
                    style="primary",
                ),
            ]
        )

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="👥 اشتراک‌های فعال",
                    callback_data="qdm:subs",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📊 گزارش تراکنش‌ها",
                    callback_data="qdm:report",
                    style="primary",
                )
            ],
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_admin_panel(message: Message) -> None:
    tiers = QDiamondTierService()
    plans = tiers.get_plans()["plans"]
    active_count = len(tiers.list_active_subscriptions())

    body = (
        "<h2>مدیریت Q Diamond</h2>"
        f"<p>اشتراک‌های فعال: <b>{active_count}</b></p>"
        "<p>قیمت‌ها برحسب Telegram Stars هستند.</p>"
        "<p>برای حذف قیمت، مقدار صفر را وارد کن.</p>"
    )

    for tier in TIERS:
        plan = plans.get(tier, {})

        if not isinstance(plan, dict):
            continue

        price = plan.get("price")
        duration = plan.get("duration_days", 30)
        enabled = plan.get("enabled") is True
        limits = plan.get("limits", {})
        if not isinstance(limits, dict):
            limits = {}
        channel_limit = limits.get("channels")
        button_limit = limits.get("buttons_per_message", 0)
        media_limit = limits.get("media_per_message", 0)
        channel_label = "نامحدود" if channel_limit is None else str(channel_limit)
        button_label = "نامحدود" if button_limit is None else str(button_limit)
        media_label = "نامحدود" if media_limit is None else str(media_limit)

        body += (
            f"<p><b>{TIER_LABELS[tier][0]}</b>"
            f" · {duration} روز"
            f" · {price if price else 'بدون قیمت'} ⭐"
            f" · کانال: {channel_label}"
            f" · دکمه/پیام: {button_label}"
            f" · رسانه/پیام: {media_label}"
            f" · {'فعال' if enabled else 'غیرفعال'}</p>"
        )

    await message.answer_rich(
        rich_message=build_rich_message(body, "fa"),
        reply_markup=_admin_keyboard(plans),
    )


async def _send_admin_subscriptions(message: Message) -> None:
    tiers = QDiamondTierService()
    subscriptions = tiers.list_active_subscriptions()
    lines = ["<h2>اشتراک‌های فعال Q Diamond</h2>"]
    rows = []

    for record in subscriptions[:15]:
        user_id = int(record["user_id"])
        tier = str(record["tier"])
        expiry = datetime.fromisoformat(record["expires_at"]).astimezone(UTC)

        lines.append(
            f"<p>کاربر: <code>{user_id}</code>"
            f"<br/>پلن: {html.escape(tier)}"
            f"<br/>انقضا UTC: {expiry:%Y-%m-%d %H:%M}</p>"
        )

        rows.append(
            [
                InlineKeyboardButton(
                    text=f"لغو اشتراک {user_id}"[:64],
                    callback_data=f"qdm:revoke:{user_id}",
                    style="danger",
                )
            ]
        )

    if not subscriptions:
        lines.append("<p>اشتراک فعالی وجود ندارد.</p>")

    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 پنل مدیریت",
                callback_data="qdm:home",
                style="primary",
            )
        ]
    )

    await message.answer_rich(
        rich_message=build_rich_message("\n".join(lines), "fa"),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


async def _send_admin_report(message: Message) -> None:
    tiers = QDiamondTierService()
    orders_store = QDiamondPurchaseOrderStore(tiers=tiers)

    transactions = tiers.get_transactions(100)
    orders = orders_store.list_orders(100)
    active = tiers.list_active_subscriptions()

    total_stars = sum(
        int(item.get("stars_amount", 0))
        for item in transactions
        if item.get("currency") == "XTR" and not item.get("redacted")
    )

    pending_fulfillment = [order for order in orders if order.get("status") == "paid"]

    lines = [
        "<h2>گزارش Q Diamond</h2>",
        f"<p>اشتراک فعال: <b>{len(active)}</b></p>",
        f"<p>تراکنش‌های آخرین ۱۰۰ پرداخت: <b>{len(transactions)}</b></p>",
        f"<p>مجموع Stars در این گزارش: <b>{total_stars} ⭐</b></p>",
        f"<p>سفارش‌های نیازمند تکمیل فعال‌سازی: <b>{len(pending_fulfillment)}</b></p>",
    ]

    for item in transactions[:15]:
        user_id = item.get("user_id")
        user_text = "حذف‌شده" if user_id is None else str(user_id)

        lines.append(
            "<p>"
            f"کاربر: <code>{html.escape(user_text)}</code>"
            f"<br/>پلن: {html.escape(str(item.get('tier', '—')))}"
            f"<br/>مبلغ: {item.get('stars_amount', 0)} ⭐"
            f"<br/>تاریخ: {html.escape(str(item.get('created_at', '—')))}"
            "</p>"
        )

    rows = []

    for order in pending_fulfillment[:10]:
        order_id = str(order.get("order_id", ""))

        rows.append(
            [
                InlineKeyboardButton(
                    text=f"تکمیل سفارش {order_id[:10]}",
                    callback_data=f"qdm:reconcile:{order_id}",
                    style="success",
                )
            ]
        )

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="👥 اشتراک‌های فعال",
                    callback_data="qdm:subs",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 پنل مدیریت",
                    callback_data="qdm:home",
                    style="primary",
                )
            ],
        ]
    )

    await message.answer_rich(
        rich_message=build_rich_message("\n".join(lines), "fa"),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.message(Command("qdiamond_admin"))
async def qdiamond_admin_command(message: Message) -> None:
    if message.from_user is None:
        return
    if not is_owner(message.from_user.id):
        await message.answer(
            "این دستور فقط برای مالک تنظیم‌شده ربات است. "
            "شناسه عددی مالک را در متغیر QBUTTON_OWNER_ID فایل .env ثبت و ربات را Restart کن."
            if _language(message.from_user.id) == "fa"
            else (
                "This command is restricted to the configured bot owner. "
                "Set the owner's numeric ID in QBUTTON_OWNER_ID in .env and restart the bot."
            )
        )
        return

    await _send_admin_panel(message)


@router.callback_query(F.data.startswith("qdm:"))
async def qdiamond_admin_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not is_owner(callback.from_user.id):
        await callback.answer("دسترسی مجاز نیست.", show_alert=True)
        return

    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    parts = (callback.data or "").split(":")
    if len(parts) < 2:
        await callback.answer()
        return

    action = parts[1]
    await callback.answer()

    if action == "home":
        await state.clear()
        await _send_admin_panel(callback.message)
        return

    if action == "report":
        await state.clear()
        await _send_admin_report(callback.message)
        return

    if action == "subs":
        await state.clear()
        await _send_admin_subscriptions(callback.message)
        return

    if action == "revoke" and len(parts) == 3:
        raw_user_id = parts[2]

        if not raw_user_id.isascii() or not raw_user_id.isdigit():
            return

        QDiamondTierService().delete_subscription(int(raw_user_id))
        await _send_admin_subscriptions(callback.message)
        return

    if action == "reconcile" and len(parts) == 3:
        order_id = parts[2]
        tiers = QDiamondTierService()
        orders = QDiamondPurchaseOrderStore(tiers=tiers)
        order = orders.get_order(order_id)

        if (
            not order
            or order.get("status") != "paid"
            or not isinstance(order.get("telegram_payment_charge_id"), str)
        ):
            await callback.message.answer("سفارش قابل بازیابی نیست.")
            return

        try:
            tiers.activate_paid_subscription(
                int(order["user_id"]),
                str(order["tier"]),
                payment_reference=order["telegram_payment_charge_id"],
                order_id=order_id,
                stars_amount=int(order["stars_amount"]),
                duration_days=int(order["duration_days"]),
            )
            orders.mark_fulfilled(order_id)
        except Exception:
            logger.exception("Q Diamond order reconciliation failed.")
            await callback.message.answer("تکمیل سفارش انجام نشد؛ گزارش خطا ثبت شد.")
            return

        await callback.message.answer("فعال‌سازی سفارش با موفقیت تکمیل شد.")
        await _send_admin_report(callback.message)
        return

    if len(parts) == 3 and action in {"channels", "buttons", "media"}:
        tier = parts[2]
        if tier not in TIERS:
            return
        limit_name = {
            "channels": "channels",
            "buttons": "buttons_per_message",
            "media": "media_per_message",
        }[action]
        plan = QDiamondTierService().get_plans()["plans"].get(tier, {})
        if not isinstance(plan, dict):
            return
        limits = plan.get("limits", {})
        if not isinstance(limits, dict):
            return
        current_limit = limits.get(limit_name)
        current_text = "نامحدود" if current_limit is None else str(current_limit)
        state_for_limit = {
            "channels": QDiamondAdminStates.waiting_for_channels_limit,
            "buttons": QDiamondAdminStates.waiting_for_buttons_limit,
            "media": QDiamondAdminStates.waiting_for_media_limit,
        }[action]
        if action == "channels":
            prompt = (
                f"حد کانال‌های {TIER_LABELS[tier][0]} فعلی: {current_text}\n\n"
                "عدد ۰ تا ۱۰۰۰ را ارسال کن. برای نامحدود بودن، ‎-1‎ را بفرست."
            )
        elif action == "buttons":
            prompt = (
                f"سقف دکمه هر پیام {TIER_LABELS[tier][0]} فعلی: {current_text}\n\n"
                "عدد ۰ تا ۵۰ را ارسال کن. صفر یعنی غیرفعال و ‎-1‎ یعنی نامحدود."
            )
        else:
            prompt = (
                f"سقف رسانه هر پیام {TIER_LABELS[tier][0]} فعلی: {current_text}\n\n"
                "عدد ۰ تا ۵۰ را ارسال کن. صفر یعنی غیرفعال و ‎-1‎ یعنی نامحدود. "
                "محدودیت فنی آلبوم تلگرام حداکثر ۱۰ رسانه است."
            )
        await state.clear()
        await state.set_state(state_for_limit)
        await state.update_data(tier=tier, limit_name=limit_name)
        await callback.message.answer(prompt)
        return

    if len(parts) != 3:
        return

    tier = parts[2]

    if tier not in TIERS:
        return

    tiers = QDiamondTierService()
    plan = tiers.get_plans()["plans"].get(tier, {})

    if not isinstance(plan, dict):
        return

    if action == "price":
        await state.clear()
        await state.set_state(QDiamondAdminStates.waiting_for_price)
        await state.update_data(tier=tier)
        await callback.message.answer(
            f"قیمت جدید {TIER_LABELS[tier][0]} را برحسب Stars وارد کن. صفر یعنی حذف قیمت."
        )
        return

    if action == "duration":
        await state.clear()
        await state.set_state(QDiamondAdminStates.waiting_for_duration)
        await state.update_data(tier=tier)
        await callback.message.answer(
            f"مدت اشتراک {TIER_LABELS[tier][0]} را به روز وارد کن؛ مقدار مجاز ۱ تا ۳۶۵۰."
        )
        return

    if action == "toggle":
        tiers.update_plan(
            tier,
            price=plan.get("price"),
            enabled=plan.get("enabled") is not True,
        )
        await _send_admin_panel(callback.message)


@router.message(QDiamondAdminStates.waiting_for_price, F.text)
async def qdiamond_admin_set_price(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None or not is_owner(message.from_user.id):
        await state.clear()
        return

    value = (message.text or "").strip()

    if not value.isascii() or not value.isdigit():
        await message.answer("فقط عدد صحیح Stars را وارد کن؛ صفر برای حذف قیمت.")
        return

    amount = int(value)

    if amount > 2_000_000_000:
        await message.answer("مبلغ واردشده بیش از حد مجاز است.")
        return

    data = await state.get_data()
    tier = data.get("tier")

    if tier not in TIERS:
        await state.clear()
        await message.answer("پلن انتخاب‌شده معتبر نیست.")
        return

    tiers = QDiamondTierService()
    plan = tiers.get_plans()["plans"].get(tier, {})

    if not isinstance(plan, dict):
        await state.clear()
        await message.answer("تنظیمات پلن پیدا نشد.")
        return

    tiers.update_plan(
        tier,
        price=amount if amount > 0 else None,
        enabled=plan.get("enabled") is True,
    )

    await state.clear()
    await message.answer("قیمت پلن به‌روزرسانی شد.")
    await _send_admin_panel(message)


@router.message(QDiamondAdminStates.waiting_for_duration, F.text)
async def qdiamond_admin_set_duration(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None or not is_owner(message.from_user.id):
        await state.clear()
        return

    value = (message.text or "").strip()

    if not value.isascii() or not value.isdigit():
        await message.answer("مدت را با عدد انگلیسی وارد کن.")
        return

    duration = int(value)

    if not 1 <= duration <= 3650:
        await message.answer("مدت باید بین ۱ تا ۳۶۵۰ روز باشد.")
        return

    data = await state.get_data()
    tier = data.get("tier")

    if tier not in TIERS:
        await state.clear()
        await message.answer("پلن انتخاب‌شده معتبر نیست.")
        return

    tiers = QDiamondTierService()
    plan = tiers.get_plans()["plans"].get(tier, {})

    if not isinstance(plan, dict):
        await state.clear()
        await message.answer("تنظیمات پلن پیدا نشد.")
        return

    tiers.update_plan(
        tier,
        price=plan.get("price"),
        enabled=plan.get("enabled") is True,
        duration_days=duration,
    )

    await state.clear()
    await message.answer("مدت اشتراک به‌روزرسانی شد.")
    await _send_admin_panel(message)


async def _save_qdiamond_quota_limit(message: Message, state: FSMContext) -> None:
    if message.from_user is None or not is_owner(message.from_user.id):
        await state.clear()
        return

    data = await state.get_data()
    tier = data.get("tier")
    limit_name = data.get("limit_name")
    if tier not in TIERS or limit_name not in {"buttons_per_message", "media_per_message"}:
        await state.clear()
        await message.answer("پلن یا نوع سهمیه انتخاب‌شده معتبر نیست.")
        return

    raw = (message.text or "").strip()
    if raw in {"-1", "نامحدود", "unlimited"}:
        limit = None
    elif raw.isascii() and raw.isdigit() and 0 <= int(raw) <= 50:
        limit = int(raw)
    else:
        await message.answer("عدد مجاز ۰ تا ۵۰ است؛ برای نامحدود بودن ‎-1‎ را ارسال کن.")
        return

    QDiamondTierService().update_plan_limit(tier, limit_name, limit)
    await state.clear()
    await message.answer("✅ سهمیه پلن با موفقیت به‌روزرسانی شد.")
    await _send_admin_panel(message)


@router.message(QDiamondAdminStates.waiting_for_buttons_limit, F.text)
async def qdiamond_admin_set_buttons_limit(message: Message, state: FSMContext) -> None:
    await _save_qdiamond_quota_limit(message, state)


@router.message(QDiamondAdminStates.waiting_for_media_limit, F.text)
async def qdiamond_admin_set_media_limit(message: Message, state: FSMContext) -> None:
    await _save_qdiamond_quota_limit(message, state)


@router.message(QDiamondAdminStates.waiting_for_channels_limit, F.text)
async def qdiamond_admin_set_channels_limit(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None or not is_owner(message.from_user.id):
        await state.clear()
        return

    raw = (message.text or "").strip()
    if raw in {"-1", "نامحدود", "unlimited"}:
        limit = None
    elif raw.isascii() and raw.isdigit() and 0 <= int(raw) <= 1000:
        limit = int(raw)
    else:
        await message.answer("عدد مجاز ۰ تا ۱۰۰۰ است؛ برای نامحدود بودن ‎-1‎ را ارسال کن.")
        return

    data = await state.get_data()
    tier = data.get("tier")
    if tier not in TIERS:
        await state.clear()
        await message.answer("پلن انتخاب‌شده معتبر نیست.")
        return

    QDiamondTierService().update_channel_limit(tier, limit)
    await state.clear()
    await message.answer("✅ محدودیت تعداد کانال‌های پلن به‌روزرسانی شد.")
    await _send_admin_panel(message)
