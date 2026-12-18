from __future__ import annotations

import json
import logging
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.features.feature_settings_store import (
    FEATURES,
    READ_ONLY_DISABLED,
    FeatureSettingsError,
    FeatureSettingsStore,
)
from bot.services.qdiamond_tiers import is_owner

router = Router(name="feature_settings_panel")
logger = logging.getLogger(__name__)

FIELD_LABELS: dict[str, dict[str, str]] = {
    "language": {
        "default_language": "زبان پیش‌فرض",
        "allow_english": "فعال بودن انگلیسی",
        "preserve_user_choice": "حفظ انتخاب کاربر",
    },
    "force_join": {
        "enabled": "عضویت اجباری",
        "channel": "کانال عضویت",
        "check_callbacks": "بررسی در Callbackها",
    },
    "project_registration": {
        "require_confirmation": "تأیید نهایی",
        "block_duplicate_posts": "جلوگیری از پست تکراری",
        "max_url_length": "حداکثر طول لینک",
    },
    "github_readme": {
        "verify_repository": "اعتبارسنجی Repository",
        "verify_readme": "اعتبارسنجی README",
        "allow_private_repositories": "مخزن خصوصی",
        "timeout_seconds": "Timeout (ثانیه)",
    },
    "button_builder": {
        "free_posts_per_day": "پست رایگان روزانه",
        "free_max_buttons": "حداکثر دکمه رایگان",
        "vip_max_buttons": "حداکثر دکمه VIP",
        "max_title_chars": "حداکثر طول عنوان",
    },
    "button_layout": {
        "allow_horizontal": "چیدمان افقی",
        "allow_vertical": "چیدمان عمودی",
        "allow_mixed": "چیدمان ترکیبی",
        "default_layout": "چیدمان پیش‌فرض",
    },
    "project_management": {
        "allow_edit": "اجازه ویرایش",
        "allow_delete": "اجازه حذف",
        "page_size": "تعداد در هر صفحه",
    },
    "channel_access": {
        "require_creator_registration": "ثبت توسط Creator",
        "recheck_admin_rights": "بررسی مجدد مجوز مدیر",
        "allow_approved_managers": "مدیران تأییدشده",
        "discussion_comments_enabled": "فعال بودن دیدگاه‌های کانال",
        "auto_attach_comments_button": "افزودن خودکار دکمه دیدگاه‌ها",
    },
    "q_reactions": {
        "enabled": "فعال بودن واکنش‌ها",
        "max_reactions_per_post": "حداکثر واکنش هر پست",
        "allow_custom_emoji": "ایموجی سفارشی",
    },
    "rich_message": {
        "enabled": "فعال بودن استودیو",
        "max_blocks": "حداکثر بلوک",
        "max_text_chars": "حداکثر نویسه",
        "templates_enabled": "قالب‌ها",
    },
    "media_studio": {
        "enabled": "فعال بودن Media Studio",
        "enabled_types": "انواع رسانه",
        "max_assets_per_user": "ظرفیت کتابخانه کاربر",
        "max_media_per_message": "رسانه در هر پیام",
    },
    "form_builder": {
        "enabled": "فعال بودن Form Builder",
        "one_response_per_user": "یک پاسخ برای هر کاربر",
        "max_fields": "حداکثر فیلد",
        "max_choice_options": "حداکثر گزینه انتخابی",
    },
    "qdiamond": {
        "enabled": "فعال بودن Q Diamond",
        "default_duration_days": "مدت پیش‌فرض (روز)",
        "allow_tier_1": "Diamond 1",
        "allow_tier_2": "Diamond 2",
        "allow_tier_3": "Diamond 3",
    },
    "qcoin": {
        "enabled": "فعال بودن کیف پول Q Coin",
        "unit_name": "نام واحد",
        "minimum_transfer": "حداقل انتقال",
        "daily_transfer_limit": "سقف انتقال روزانه",
        "transfer_enabled": "اجازه انتقال کاربر به کاربر",
        "max_balance": "حداکثر موجودی هر کیف پول",
        "history_page_size": "تعداد تراکنش در تاریخچه",
        "button_pack_10_enabled": "فروش بسته ۱۰ دکمه با Q Coin",
        "button_pack_10_price": "قیمت بسته ۱۰ دکمه (Q Coin)",
        "button_pack_10_duration_days": "مدت اعتبار بسته ۱۰ دکمه (روز)",
    },
    "advanced_modes": {
        "inline_mode_enabled": "Inline Mode",
        "inline_results_limit": "تعداد نتیجه‌های Inline",
        "business_mode_enabled": "Business Mode",
        "secretary_mode_enabled": "Secretary Mode / پاسخ خودکار",
        "secretary_auto_reply_text": "متن پاسخ خودکار دستیار",
        "inbox_page_size": "تعداد گفتگو در گزارش صندوق",
    },
}


def _authorized(user_id: int) -> bool:
    try:
        return is_owner(user_id)
    except (ValueError, TypeError):
        logger.exception("Feature settings owner configuration is invalid")
        return False


def _store() -> FeatureSettingsStore:
    return FeatureSettingsStore()


def _menu_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"⚙️ {spec['label']}",
            callback_data=f"fc:open:{feature}",
            style="primary",
        )
        for feature, spec in FEATURES.items()
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _display_value(value: Any) -> str:
    if isinstance(value, bool):
        return "فعال ✅" if value else "غیرفعال ◽"
    if isinstance(value, list):
        return "، ".join(str(item) for item in value) or "—"
    return str(value)


def _feature_keyboard(feature: str, values: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    spec = FEATURES[feature]
    for key, value in values.items():
        if key in READ_ONLY_DISABLED.get(feature, frozenset()):
            continue
        label = FIELD_LABELS.get(feature, {}).get(key, key)
        if type(value) is bool:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{label}: {'روشن' if value else 'خاموش'}",
                        callback_data=f"fc:toggle:{feature}:{key}",
                        style="success" if value else "danger",
                    )
                ]
            )
        elif type(value) is int and key in spec.get("ranges", {}):
            rows.append(
                [
                    InlineKeyboardButton(
                        text="−",
                        callback_data=f"fc:step:{feature}:{key}:-1",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text=f"{label}: {value}",
                        callback_data=f"fc:edit:{feature}:{key}",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text="+",
                        callback_data=f"fc:step:{feature}:{key}:1",
                        style="primary",
                    ),
                ]
            )
        else:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"✏️ {label}: {_display_value(value)[:24]}",
                        callback_data=f"fc:edit:{feature}:{key}",
                        style="primary",
                    )
                ]
            )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="♻️ بازگردانی تنظیمات این بخش",
                    callback_data=f"fc:reset:{feature}",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ بازگشت به همه تنظیمات",
                    callback_data="fc:menu",
                    style="primary",
                )
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _feature_text(feature: str, values: dict[str, Any]) -> str:
    spec = FEATURES[feature]
    lines = [f"<b>⚙️ {spec['label']}</b>", spec["description"], ""]
    for key, value in values.items():
        label = FIELD_LABELS.get(feature, {}).get(key, key)
        rendered = _display_value(value)
        rendered = rendered.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines.append(f"• <b>{label}</b>: {rendered}")
    lines.extend(
        [
            "",
            "برای تغییر مقدارهای متنی یا فهرستی از دستور زیر استفاده کن:",
            f"<code>/feature_setting {feature} KEY JSON_VALUE</code>",
            "شارژ Q Coin در این مرحله فقط توسط مالک انجام می‌شود؛ پرداخت خودکار خارجی فعال نیست.",
        ]
    )
    return "\n".join(lines)


@router.message(Command("feature_settings", "features"))
async def feature_settings_home(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _authorized(user_id):
        await message.answer("این بخش فقط برای مالک ربات در دسترس است.")
        return
    await message.answer(
        "<b>مرکز تنظیمات QeYsAr</b>\nهر قابلیت تنظیمات مستقل خودش را دارد. انتخاب کن:",
        reply_markup=_menu_keyboard(),
        parse_mode="HTML",
    )


@router.message(Command("feature_setting"))
async def feature_setting_set(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _authorized(user_id):
        await message.answer("اجازه تغییر تنظیمات را نداری.")
        return
    try:
        parts = (command.args or "").split(maxsplit=2)
        if len(parts) != 3:
            raise ValueError("فرمت: /feature_setting FEATURE KEY JSON_VALUE")
        feature, key, raw_value = parts
        value = json.loads(raw_value)
        updated = _store().set(feature, key, value)
    except (ValueError, KeyError, FeatureSettingsError) as exc:
        await message.answer(f"مقدار ذخیره نشد: {exc}")
        return

    await message.answer(
        f"✅ تنظیم <b>{key}</b> ذخیره شد.\n\n{_feature_text(feature, updated)}",
        parse_mode="HTML",
        reply_markup=_feature_keyboard(feature, updated),
    )


@router.callback_query(F.data.startswith("fc:"))
async def feature_settings_callback(callback: CallbackQuery) -> None:
    if not _authorized(callback.from_user.id):
        await callback.answer("فقط مالک ربات اجازه تغییر دارد.", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    parts = (callback.data or "").split(":")
    try:
        action = parts[1]
        if action == "menu":
            await callback.message.edit_text(
                "<b>مرکز تنظیمات QeYsAr</b>\nهر قابلیت تنظیمات مستقل خودش را دارد. انتخاب کن:",
                reply_markup=_menu_keyboard(),
                parse_mode="HTML",
            )
        elif action == "open" and len(parts) == 3:
            feature = parts[2]
            values = _store().get(feature)
            await callback.message.edit_text(
                _feature_text(feature, values),
                reply_markup=_feature_keyboard(feature, values),
                parse_mode="HTML",
            )
        elif action == "toggle" and len(parts) == 4:
            feature, key = parts[2], parts[3]
            values = _store().toggle(feature, key)
            await callback.message.edit_text(
                _feature_text(feature, values),
                reply_markup=_feature_keyboard(feature, values),
                parse_mode="HTML",
            )
        elif action == "step" and len(parts) == 5:
            feature, key, direction = parts[2], parts[3], parts[4]
            delta = -1 if direction == "-1" else 1 if direction == "1" else 0
            values = _store().adjust(feature, key, delta)
            await callback.message.edit_text(
                _feature_text(feature, values),
                reply_markup=_feature_keyboard(feature, values),
                parse_mode="HTML",
            )
        elif action == "reset" and len(parts) == 3:
            feature = parts[2]
            values = _store().reset(feature)
            await callback.message.edit_text(
                _feature_text(feature, values),
                reply_markup=_feature_keyboard(feature, values),
                parse_mode="HTML",
            )
        elif action == "edit" and len(parts) == 4:
            feature, key = parts[2], parts[3]
            if feature not in FEATURES or key not in FEATURES[feature]["defaults"]:
                raise KeyError("تنظیم موردنظر شناخته نشد.")
            await callback.message.answer(
                f"مقدار جدید برای {key} را با دستور زیر ارسال کن:\n"
                f"<code>/feature_setting {feature} {key} JSON_VALUE</code>\n"
                'مثال زبان: <code>/feature_setting language default_language "en-US"</code>',
                parse_mode="HTML",
            )
        else:
            raise ValueError("درخواست تنظیمات معتبر نیست.")
        await callback.answer()
    except (ValueError, KeyError, FeatureSettingsError) as exc:
        await callback.answer(str(exc)[:180], show_alert=True)

# DISCUSSION_SETTINGS_STAGE07

# TELEGRAM_MODES_SETTINGS_STAGE08

# QCOIN_WALLET_STAGE09

# QCOIN_BUTTON_PACK_PANEL_STAGE10
