from __future__ import annotations

import json
from pathlib import Path
from threading import RLock
from typing import Any

SUPPORTED_LANGUAGES = {"fa": "فارسی", "en-US": "English (United States)"}
DEFAULT_LANGUAGE = "fa"
LANGUAGE_FILE = Path("data/user_languages.json")
MESSAGES: dict[str, dict[str, str]] = {
    "fa": {
        "choose_language": "🌐 انتخاب زبان\n\nزبان موردنظر خود را انتخاب کنید:",
        "welcome": "به Q BUTTON خوش آمدی.",
        "language_saved": "✅ زبان شما ذخیره شد.",
        "language_menu": "🌐 زبان موردنظر خود را انتخاب کنید:",
        "cancelled": "❌ عملیات لغو شد.\nبرای شروع دوباره /start را ارسال کنید.",
        "invalid_language": "زبان انتخاب\u200cشده معتبر نیست.",
        "send_post": "لینک مستقیم پستی را وارد کن که قرار است دکمه‌ها روی آن نمایش داده شوند.\n"
        "\n"
        "نمونه لینک\n• https://t.me/channel/123\n"
        "\n"
        "پیش‌نیاز\n• ربات باید در کانال ادمین باشد.\n"
        "• مجوز ویرایش پیام‌های کانال باید فعال باشد.",
        "invalid_post": "❌ لینک پست معتبر نیست. لطفاً لینک مستقیم یک پست کانال را ارسال کنید.",
        "post_access_denied": "🚫 ربات به کانال دسترسی لازم یا مجوز ویرایش پست را ندارد.",
        "post_verified": "دسترسی ربات به پست تأیید شد.\n"
        "\n"
        "اکنون تعداد دکمه‌هایی را که می‌خواهی به این پست اضافه شوند انتخاب کن.",
        "choose_count": "تعداد دکمه‌هایی را که برای این پست نیاز داری انتخاب کن.\n"
        "\n"
        "حداکثر تعداد قابل انتخاب با توجه به پلن فعلی مشخص شده است.",
        "choose_layout": "چیدمان دکمه‌ها را انتخاب کنید:",
        "choose_layout_prompt": "🧩 چیدمان دکمه‌ها را انتخاب کن.",
        "layout_selection_intro": "نحوه قرارگیری دکمه‌ها روی پست را بر اساس ظاهر دلخواهت انتخاب کن.",
        "layout_horizontal_description": "همه دکمه‌ها در یک ردیف و کنار هم نمایش داده می‌شوند.",
        "layout_vertical_description": "هر دکمه در یک ردیف مستقل قرار می‌گیرد؛ "
        "مناسب برای عنوان‌های بلند.",
        "layout_mixed_description": "دکمه‌ها دو‌به‌دو در هر ردیف قرار می‌گیرند تا "
        "بین فشردگی و خوانایی تعادل باشد.",
        "layout_selection_hint": "بعد از انتخاب چیدمان، وارد مرحله نام‌گذاری دکمه‌ها می‌شوی.",
        "help_details_build": "مشاهده مراحل",
        "help_details_plans": "مشاهده محدودیت‌ها",
        "help_details_customization": "مشاهده امکانات",
        "builder_progress_post": "انتخاب پست کانال",
        "builder_progress_count": "تعداد دکمه‌ها",
        "builder_progress_layout": "چیدمان دکمه‌ها",
        "builder_progress_title": "عنوان دکمه",
        "builder_progress_url": "لینک مقصد",
        "builder_progress_style": "رنگ دکمه",
        "builder_progress_preview": "بازبینی نهایی",
        "builder_button_counter": "دکمه {number} از {count}",
        "builder_preview_heading": "پیش‌نمایش دکمه‌ها",
        "builder_preview_intro": "پیش از ثبت نهایی، عنوان، مقصد، رنگ و ترتیب دکمه‌ها را بررسی کن.",
        "builder_button_heading": "دکمه",
        "builder_preview_title": "عنوان دکمه",
        "builder_preview_destination": "لینک مقصد",
        "builder_preview_color": "رنگ انتخاب‌شده",
        "builder_preview_summary_heading": "خلاصه ثبت",
        "builder_preview_summary": "تعداد دکمه‌ها: {count}\nچیدمان: {layout}",
        "layout_horizontal": "↔️ افقی",
        "layout_vertical": "↕️ عمودی",
        "layout_mixed": "▦ ترکیبی (دو دکمه در هر ردیف)",
        "button_title": "عنوانی کوتاه و قابل‌فهم برای دکمه وارد کن.\n"
        "\n"
        "متن روی دکمه\n"
        "این عنوان همان چیزی است که مخاطب روی پست می‌بیند. "
        "کاربرد دکمه را روشن و بدون عبارت‌های طولانی بیان کن.\n"
        "\n"
        "نمونه‌های پیشنهادی\n• پشتیبانی\n• وب‌سایت\n• مشاهده آموزش",
        "invalid_title": "عنوان دکمه باید بین ۱ تا ۶۴ کاراکتر باشد. دوباره تلاش کنید.",
        "button_url": "نشانی مقصدی را وارد کن که با لمس دکمه باز می‌شود.\n"
        "\n"
        "قالب‌های پشتیبانی‌شده\n• @username\n• https://t.me/username\n• https://example.com\n"
        "\n"
        "پیش از ادامه\nمطمئن شو نشانی دقیقاً به صفحه یا محتوای موردنظر هدایت می‌کند.",
        "invalid_url": "❌ لینک معتبر نیست. @username، لینک t.me یا آدرس کامل "
        "HTTP/HTTPS ارسال کنید.",
        "choose_style": "رنگ مناسب را برای این دکمه انتخاب کن.\n"
        "\n"
        "گزینه‌های رنگ\n• پیش‌فرض\n• آبی\n• سبز\n• قرمز",
        "style_default": "⚪️ شفاف",
        "style_primary": "🔵 آبی",
        "style_success": "🟢 سبز",
        "style_danger": "🔴 قرمز",
        "preview": "پیش‌نمایش دکمه‌ها\n\n{buttons}",
        "confirm": "✅ تأیید و ثبت",
        "cancel": "❌ لغو",
        "completed": "دکمه‌ها با موفقیت روی پست ثبت شدند.\n"
        "\n"
        "تغییرات با موفقیت اعمال شده‌اند و دکمه‌ها اکنون در دسترس مخاطبان هستند.\n"
        "\n"
        "برای مدیریت بعدی، عنوان، لینک یا رنگ هر دکمه را از بخش «پروژه‌های من» تغییر بده.",
        "update_failed": "❌ به\u200cروزرسانی پست انجام نشد. مجوز ربات و وضعیت پست را بررسی کنید.",
        "invalid_action": "این عملیات معتبر نیست یا زمان آن به پایان رسیده است.",
        "count_label": "دکمه {number}",
        "style_label": "رنگ: {style}",
        "language_changed": "زبان تغییر کرد.",
        "free_limit": "پلن رایگان حداکثر ۵ دکمه را پشتیبانی می\u200cکند.",
        "premium_limit": "پلن اشتراکی حداکثر ۱۰ دکمه را پشتیبانی می\u200cکند.",
        "no_projects": "هنوز هیچ پستی با Q BUTTON ذخیره نکرده\u200cاید.\n"
        "\n"
        "پست\u200cهایی که پیش از فعال\u200cشدن ذخیره\u200cسازی ساخته "
        "شده\u200cاند، از طریق Bot API قابل بازیابی تنظیمات دکمه "
        "نیستند؛ آن\u200cها را دوباره ثبت کنید تا قابل مدیریت شوند.",
        "projects_intro": "📂 پست\u200cهای ذخیره\u200cشده شما:",
        "projects_intro_count": "📂 {count} پست ذخیره\u200cشده\n"
        "برای مدیریت دکمه\u200cهای هر پست، آن را انتخاب کنید.",
        "project_list_item": "📌 پروژه {number} · {count} دکمه",
        "force_join_subscribe": "عضویت در کانال",
        "force_join_check": "✅ بررسی عضویت",
        "force_join_verified_alert": "✅ عضویت شما تأیید شد.",
        "force_join_verified_message": "✅ عضویت شما تأیید شد و پنل Q BUTTON باز شد.",
        "force_join_not_member_alert": (
            "عضویت شما در هر سه کانال تأیید نشده است. پس از عضویت، دوباره بررسی کن."
        ),
        "force_join_callback_alert": "برای ادامه، ابتدا عضو هر سه کانال شو.",
        "force_join_required": (
            "🔔 برای استفاده از Q BUTTON، ابتدا عضو هر سه کانال زیر شو.\n\n"
            "✅ پس از عضویت در هر سه کانال، دکمه «بررسی عضویت» را بزن."
        ),
        "project_not_found": "پروژه پیدا نشد یا به این پروژه دسترسی ندارید.",
        "project_detail": "📌 پست ذخیره\u200cشده\n"
        "{post_url}\n"
        "\n"
        "تعداد دکمه\u200cها: {count}\n"
        "چیدمان: {layout}\n"
        "\n"
        "{buttons}",
        "project_button_line": "{number}. {title}\n   لینک: {url}\n   رنگ: {style}",
        "project_edit_menu": "کدام بخش از دکمه شماره {number} را ویرایش می\u200cکنید؟",
        "field_title": "ویرایش عنوان",
        "field_url": "ویرایش لینک",
        "field_style": "تغییر رنگ",
        "edit_title_prompt": "عنوان جدید این دکمه را وارد کن.\n"
        "\n"
        "راهنمای انتخاب عنوان\nمتن را کوتاه و روشن بنویس تا مخاطب کاربرد دکمه را سریع تشخیص دهد.\n"
        "\n"
        "نمونه‌های پیشنهادی\n• پشتیبانی\n• وب‌سایت\n• مشاهده آموزش",
        "edit_url_prompt": "نشانی مقصد جدید این دکمه را وارد کن.\n"
        "\n"
        "قالب‌های پشتیبانی‌شده\n• @username\n• https://t.me/username\n• https://example.com\n"
        "\n"
        "پیش از ذخیره\nنشانی را بررسی کن تا دقیقاً به مقصد موردنظر هدایت شود.",
        "invalid_title_again": "عنوان باید بین ۱ تا ۶۴ کاراکتر باشد. دوباره ارسال کنید.",
        "invalid_url_again": "لینک معتبر نیست. @username، لینک t.me یا آدرس کامل "
        "HTTP/HTTPS ارسال کنید.",
        "edit_saved": "✅ تغییرات دکمه ذخیره و روی همان پست اعمال شد.",
        "delete_prompt": "آیا دکمه شماره {number} حذف شود؟ فقط همین دکمه حذف خواهد شد.",
        "delete_prompt_selected": "آیا دکمه شماره {number} با عنوان «{title}» حذف شود؟ "
        "فقط همین دکمه حذف خواهد شد.",
        "delete_saved": "✅ فقط دکمه انتخاب\u200cشده حذف شد.",
        "delete_cancelled": "عملیات حذف لغو شد.",
        "empty_buttons": "این پست در حال حاضر دکمه\u200cای ندارد.",
        "back": "بازگشت",
        "open_post": "مشاهده پست",
        "edit": "ویرایش",
        "delete": "حذف",
        "confirm_delete": "بله، حذف شود",
        "layout_name_horizontal": "افقی",
        "layout_name_vertical": "عمودی",
        "layout_name_mixed": "ترکیبی",
        "plan_free": "رایگان",
        "plan_premium": "اشتراکی (آزمایشی)",
        "builder_back": "⬅️ بازگشت به مرحله قبل",
        "builder_home": "🏠 بازگشت به پنل اصلی",
        "preview_expandable": "ترتیب دکمه‌ها مطابق ترتیب ثبت عنوان‌هاست.\n"
        "با انتخاب «تأیید و ثبت»، چیدمان نمایش‌داده‌شده روی پست کانال اعمال می‌شود.",
    },
    "en-US": {
        "choose_language": "🌐 Select language\n\nChoose your preferred language:",
        "welcome": "Welcome to Q BUTTON.",
        "language_saved": "✅ Your language has been saved.",
        "language_menu": "🌐 Choose your preferred language:",
        "cancelled": "❌ Operation cancelled.\nSend /start to begin again.",
        "invalid_language": "The selected language is not valid.",
        "send_post": "Enter the direct link to the channel post where the buttons should appear.\n"
        "\n"
        "Example link\n• https://t.me/channel/123\n"
        "\n"
        "Requirements\n• The bot must be an administrator in the channel.\n"
        "• It must have permission to edit channel messages.",
        "invalid_post": "❌ Invalid post link. Please send a direct channel post link.",
        "post_access_denied": "🚫 The bot does not have the required channel access "
        "or administrator edit permission.",
        "post_verified": "The bot's access to the selected post has been verified.\n"
        "\n"
        "Choose how many buttons you want to add to this post.",
        "choose_count": "Choose how many buttons this post needs.\n"
        "\n"
        "The available choices reflect the limit of your current plan.",
        "choose_layout": "Choose the button layout:",
        "choose_layout_prompt": "🧩 Choose your preferred button layout.",
        "layout_selection_intro": "Choose how the buttons should appear on your channel post.",
        "layout_horizontal_description": "All buttons appear side by side in a single row.",
        "layout_vertical_description": "Each button gets its own row; this works well "
        "with longer titles.",
        "layout_mixed_description": "Buttons appear two per row, balancing compactness "
        "and readability.",
        "layout_selection_hint": "After choosing a layout, you will enter the button titles.",
        "help_details_build": "View build steps",
        "help_details_plans": "View plan limits",
        "help_details_customization": "View customization features",
        "builder_progress_post": "Select channel post",
        "builder_progress_count": "Button count",
        "builder_progress_layout": "Button layout",
        "builder_progress_title": "Button title",
        "builder_progress_url": "Destination link",
        "builder_progress_style": "Button color",
        "builder_progress_preview": "Final review",
        "builder_button_counter": "Button {number} of {count}",
        "builder_preview_heading": "Button preview",
        "builder_preview_intro": "Review each title, destination, color, and button order "
        "before applying the changes.",
        "builder_button_heading": "Button",
        "builder_preview_title": "Button title",
        "builder_preview_destination": "Destination link",
        "builder_preview_color": "Selected color",
        "builder_preview_summary_heading": "Application summary",
        "builder_preview_summary": "Buttons: {count}\nLayout: {layout}",
        "layout_horizontal": "↔️ Horizontal",
        "layout_vertical": "↕️ Vertical",
        "layout_mixed": "▦ Mixed (two buttons per row)",
        "button_title": "Enter a concise, recognisable title for this button.\n"
        "\n"
        "Button label\n"
        "This is the exact text people will see on the post. Describe the action or destination "
        "clearly and avoid long wording.\n"
        "\n"
        "Suggested examples\n• Support\n• Website\n• View tutorial",
        "invalid_title": "Button title must contain 1–64 characters. Please try again.",
        "button_url": "Enter the destination that should open when someone taps this button.\n"
        "\n"
        "Supported formats\n• @username\n• https://t.me/username\n• https://example.com\n"
        "\n"
        "Before continuing\nMake sure the address opens the exact page or content you intend.",
        "invalid_url": "❌ Invalid link. Send an @username, t.me link, or full HTTP/HTTPS URL.",
        "choose_style": "Choose the color for this button.\n"
        "\n"
        "Color options\n• Default\n• Blue\n• Green\n• Red",
        "style_default": "⚪️ Transparent",
        "style_primary": "🔵 Blue",
        "style_success": "🟢 Green",
        "style_danger": "🔴 Red",
        "preview": "Button preview\n\n{buttons}",
        "confirm": "✅ Confirm and apply",
        "cancel": "❌ Cancel",
        "completed": "Your buttons were successfully added to the post.\n"
        "\n"
        "The changes have been applied and the buttons are now visible to your audience.\n"
        "\n"
        "To manage them later, update each title, link, or color from My Projects.",
        "update_failed": "❌ Could not update the post. Check the bot's permissions "
        "and the post status.",
        "invalid_action": "This action is invalid or has expired.",
        "count_label": "Button {number}",
        "style_label": "Color: {style}",
        "language_changed": "Language changed.",
        "free_limit": "The Free plan supports up to 5 buttons.",
        "premium_limit": "The Premium plan supports up to 10 buttons.",
        "no_projects": "You have not saved any posts with Q BUTTON yet.\n"
        "\n"
        "Posts created before button configuration storage was "
        "enabled cannot be reconstructed through the Telegram Bot "
        "API. Rebuild them once to make them manageable.",
        "projects_intro": "📂 Your saved posts:",
        "projects_intro_count": "📂 {count} saved posts\nSelect a post to manage its buttons.",
        "project_list_item": "📌 Project {number} · {count} buttons",
        "force_join_subscribe": "Join channel",
        "force_join_check": "✅ Check membership",
        "force_join_verified_alert": "✅ Your membership has been verified.",
        "force_join_verified_message": "✅ Membership verified. The Q BUTTON dashboard is open.",
        "force_join_not_member_alert": (
            "Membership in all three channels is not verified yet. Join them, then check again."
        ),
        "force_join_callback_alert": "Join all three channels before continuing.",
        "force_join_required": (
            "🔔 To use Q BUTTON, first join all three channels below.\n\n"
            "✅ After joining all three channels, tap “Check membership”."
        ),
        "project_not_found": "Project not found or you do not have access to it.",
        "project_detail": "📌 Saved post\n"
        "{post_url}\n"
        "\n"
        "Buttons: {count}\n"
        "Layout: {layout}\n"
        "\n"
        "{buttons}",
        "project_button_line": "{number}. {title}\n   URL: {url}\n   Color: {style}",
        "project_edit_menu": "Which part of button #{number} would you like to edit?",
        "field_title": "Edit title",
        "field_url": "Edit URL",
        "field_style": "Change color",
        "edit_title_prompt": "✏️ Enter the new title for this button.\n"
        "\n"
        "Keep it short and clear so people immediately understand what the button does.\n"
        "\n"
        "Examples: Support, Website, View tutorial.",
        "edit_url_prompt": "🔗 Send the new destination URL.\n"
        "\n"
        "Accepted formats: @username, a t.me link, or a full HTTP/HTTPS URL.\n"
        "\n"
        "This is the address people open when tapping the button, so check it carefully.",
        "invalid_title_again": "The title must contain 1–64 characters. Please try again.",
        "invalid_url_again": "Invalid link. Send an @username, t.me link, or full HTTP/HTTPS URL.",
        "edit_saved": "✅ The button was updated and applied to the same post.",
        "delete_prompt": "Delete button #{number}? Only this button will be removed.",
        "delete_prompt_selected": "Delete button #{number}, “{title}”? "
        "Only this button will be removed.",
        "delete_saved": "✅ Only the selected button was deleted.",
        "delete_cancelled": "Deletion cancelled.",
        "empty_buttons": "This post currently has no buttons.",
        "back": "Back",
        "open_post": "Open post",
        "edit": "Edit",
        "delete": "Delete",
        "confirm_delete": "Yes, delete",
        "layout_name_horizontal": "Horizontal",
        "layout_name_vertical": "Vertical",
        "layout_name_mixed": "Mixed",
        "plan_free": "Free",
        "plan_premium": "Premium (test)",
        "builder_back": "⬅️ Back to previous step",
        "builder_home": "🏠 Back to main panel",
        "preview_expandable": "Buttons appear in the same order as the titles you entered.\n"
        "Choose Confirm and Apply to publish this layout on the channel post.",
    },
}


class LanguageService:
    def __init__(self, file_path: Path | str = LANGUAGE_FILE) -> None:
        self.file_path = Path(file_path)
        self._lock = RLock()

    def _read(self) -> dict[str, Any]:
        if not self.file_path.exists():
            return {}
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write(self, data: dict[str, Any]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.file_path)

    def get_language(self, user_id: int) -> str | None:
        with self._lock:
            language = self._read().get(str(user_id))
            return language if language in SUPPORTED_LANGUAGES else None

    def set_language(self, user_id: int, language: str) -> None:
        if language not in SUPPORTED_LANGUAGES:
            raise ValueError("Unsupported language")
        with self._lock:
            data = self._read()
            data[str(user_id)] = language
            self._write(data)

    def delete_user(self, user_id: int) -> bool:
        with self._lock:
            data = self._read()
            removed = data.pop(str(user_id), None) is not None
            if removed:
                self._write(data)
            return removed


def get_text(language: str, key: str, **kwargs: object) -> str:
    selected = language if language in MESSAGES else DEFAULT_LANGUAGE
    value = MESSAGES[selected].get(key, MESSAGES[DEFAULT_LANGUAGE].get(key, key))
    return value.format(**kwargs)


def _rich_escape(value: object, *, quote: bool = False) -> str:
    from html import escape

    return escape(str(value), quote=quote)


def rich_bold(value: object) -> str:
    return f"<b>{_rich_escape(value)}</b>"


def rich_italic(value: object) -> str:
    return f"<i>{_rich_escape(value)}</i>"


def rich_underline(value: object) -> str:
    return f"<u>{_rich_escape(value)}</u>"


def rich_strikethrough(value: object) -> str:
    return f"<s>{_rich_escape(value)}</s>"


def rich_spoiler(value: object) -> str:
    return f"<tg-spoiler>{_rich_escape(value)}</tg-spoiler>"


def rich_inline_code(value: object) -> str:
    return f"<code>{_rich_escape(value)}</code>"


def rich_code_block(value: object) -> str:
    return f"<pre>{_rich_escape(value)}</pre>"


def rich_blockquote(value: object) -> str:
    return f"<blockquote>{_rich_escape(value)}</blockquote>"


def rich_expandable_quote(value: object) -> str:
    return f"<blockquote expandable>{_rich_escape(value)}</blockquote>"


def rich_link(label: object, url: str) -> str:
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https", "tg", "mailto", "tel"}:
        raise ValueError("Unsupported link scheme")
    return f'<a href="{_rich_escape(url, quote=True)}">{_rich_escape(label)}</a>'
