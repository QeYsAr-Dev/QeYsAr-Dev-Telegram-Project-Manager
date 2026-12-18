from __future__ import annotations

import logging
from html import escape as html_escape
from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    Message,
    ReplyKeyboardRemove,
)

from bot.services.language_service import LanguageService, get_text
from bot.services.rich_message_service import build_dashboard_message, build_rich_message
from bot.states import ButtonBuilderStates

router = Router()
logger = logging.getLogger(__name__)

CREATOR_CHANNEL_URL = "https://t.me/QeYsAr_Dev"

DASHBOARD_TEXT = {
    "fa": {
        "title": "𝐐 𝐁𝐔𝐓𝐓𝐎𝐍\nسازنده دکمه‌های اختصاصی تلگرام",
        "projects": (
            "📂 پروژه‌های من\n\nپست‌های ذخیره‌شده را باز کنید و عنوان، لینک یا رنگ هر دکمه را "
            "جداگانه تغییر دهید یا فقط همان دکمه را حذف کنید."
        ),
        "stats": (
            "📊 آمار و گزارش فعالیت\n\n"
            "آمار ساخت دکمه‌ها و عملکرد لینک‌ها در این بخش نمایش داده می‌شود."
            "\n\nردیابی کلیک‌ها و گزارش‌های تحلیلی در مرحله بعد فعال می‌شوند."
        ),
        "settings": "⚙️ تنظیمات Q BUTTON\n\nاز این بخش می‌توانی زبان رابط کاربری را تغییر بدهی.",
        "coin": (
            "💎 اشتراک Q Diamond\n\n"
            "جزئیات پلن‌ها و فعال‌سازی اشتراک Q Diamond از این بخش در دسترس خواهد بود."
        ),
        "history": (
            "📜 تاریخچه پروژه‌ها\n\n"
            "در این بخش زمان ایجاد و آخرین به‌روزرسانی پروژه‌های ذخیره‌شده نمایش داده می‌شود."
        ),
        "help": (
            "❓ راهنمای Q BUTTON\n\n۱. روی «ساخت دکمه جدید» بزن.\n۲. لینک پست کانال را ارسال کن."
            "\n۳. تعداد و چیدمان را انتخاب کن.\n۴. عنوان، لینک مقصد و رنگ هر دکمه را وارد کن."
            "\n۵. پیش‌نمایش را تأیید کن.\n۶. از «پروژه‌های من» هر دکمه را جداگانه ویرایش یا حذف کن."
            "\n\nپلن رایگان: روزانه ۳ پست جدید و حداکثر ۵ دکمه برای هر پست. "
            "پلن VIP سی‌روزه: ثبت نامحدود پست و حداکثر ۱۰ دکمه برای هر پست. "
            "ویرایش پروژه‌های قبلی سهمیه روزانه را مصرف نمی‌کند. فعال‌سازی VIP از مسیر Q MEMBER "
            "در این نسخه هنوز متصل نشده است.\n\n"
            "امنیت کانال: فقط Creator تلگرام می‌تواند کانال را ثبت کند. "
            "Creator می‌تواند ادمین‌های دارای مجوز ویرایش پیام را "
            "با دستور /channels تأیید کند."
            "\n\nنکته: ربات باید در کانال ادمین و دارای مجوز ویرایش پیام‌ها باشد."
        ),
        "creator": "📢 کانال سازنده\n\nبرای ورود، دکمه کانال سازنده را انتخاب کن.",
        "closed": "پنل Q BUTTON بسته شد. برای باز کردن دوباره، دکمه زیر را بزن.",
        "settings_language": "🌐 زبان رابط کاربری را انتخاب کن:",
        "back": "بازگشت به داشبورد",
        "creator_open": "📢 کانال سازنده",
        "placeholder": "یکی از گزینه‌های داشبورد را انتخاب کن",
    },
    "en-US": {
        "title": "𝐐 𝐁𝐔𝐓𝐓𝐎𝐍\nCustom Telegram Button Builder",
        "projects": (
            "📂 My Projects\n\nOpen a saved post to edit an individual button title, URL, "
            "or color, or delete only that button."
        ),
        "stats": (
            "📊 Activity & Analytics\n\n"
            "Button creation and link performance will be displayed here."
            "\n\nClick tracking and analytical reports will be enabled in a later stage."
        ),
        "settings": "⚙️ Q BUTTON Settings\n\nChange the language of the bot interface here.",
        "coin": (
            "💎 Q Diamond Subscription\n\n"
            "Plan details and Q Diamond subscription activation will be available here."
        ),
        "history": (
            "📜 Project History\n\n"
            "This page shows when your saved projects were created and last updated."
        ),
        "help": (
            "❓ Q BUTTON Guide\n\n1. Tap “Create New Buttons”.\n2. Send the channel post link."
            "\n3. Choose the number and layout.\n4. Enter each button title, "
            "destination URL, and color."
            "\n5. Review and confirm the preview.\n6. Use “My Projects” to edit "
            "or delete individual buttons."
            "\n\nFree: 3 new post registrations per day and up to 5 buttons per post. "
            "30-day VIP: unlimited new posts and up to 10 buttons per post. "
            "Editing existing projects does not consume the daily quota. VIP activation through "
            "Q MEMBER is not connected in this version."
            "\n\nChannel security: only the Telegram channel Creator can register a channel. "
            "The Creator can approve channel administrators with "
            "edit-message permission using /channels."
            "\n\nNote: The bot must be an administrator with permission to edit channel messages."
        ),
        "creator": "📢 Creator Channel\n\nUse the button below to open the creator channel.",
        "closed": "Q BUTTON panel closed. Use the button below to reopen it.",
        "settings_language": "🌐 Choose the interface language:",
        "back": "Back to dashboard",
        "creator_open": "📢 Creator Channel",
        "placeholder": "Choose a dashboard option",
    },
}

DASHBOARD_LABELS = {
    "fa": {
        "new": "🛠️ ساخت دکمه جدید",
        "projects": "📂 پروژه‌های من",
        "stats": "📊 آمار و گزارش",
        "settings": "⚙️ تنظیمات",
        "coin": "💎 اشتراک Q Diamond",
        "history": "📜 تاریخچه",
        "help": "❓ راهنما",
        "studio": "✍️ استودیوی پیام پیشرفته",
        "creator": "📢 کانال سازنده",
        "close": "✖️ بستن منو",
    },
    "en-US": {
        "new": "🛠️ Create New Buttons",
        "projects": "📂 My Projects",
        "stats": "📊 Analytics & Reports",
        "settings": "⚙️ Settings",
        "coin": "💎 Q Diamond Subscription",
        "history": "📜 History",
        "help": "❓ Help",
        "studio": "✍️ Advanced Message Studio",
        "creator": "📢 Creator Channel",
        "close": "✖️ Close Menu",
    },
}

DASHBOARD_RETURN_LABEL = "📊 داشبورد"
DASHBOARD_RETURN_LABEL_EN = "📊 Dashboard"

DASHBOARD_CLOSE_LABELS = {
    "fa": "\u2b07\ufe0f \u0628\u0633\u062a\u0646 \u0645\u0646\u0648",
    "en-US": "\u2b07\ufe0f Hide Menu",
}
DASHBOARD_OPEN_LABELS = {
    "fa": "\u2b06\ufe0f \u0646\u0645\u0627\u06cc\u0634 \u0645\u0646\u0648",
    "en-US": "\u2b06\ufe0f Show Menu",
}


LANGUAGE_LABELS = {
    "🇺🇸 English (United States)": "en-US",
    "❤️🤍💚 فارسی": "fa",
    # Accept the old label while users still have a legacy keyboard open.
    "🇮🇷 فارسی": "fa",
}

LEGACY_LANGUAGE_ACTION_LABELS = frozenset({"🌐 تغییر زبان", "🌐 Change Language"})

DASHBOARD_BUTTON_LABELS = frozenset(
    {
        DASHBOARD_RETURN_LABEL,
        DASHBOARD_RETURN_LABEL_EN,
        *DASHBOARD_CLOSE_LABELS.values(),
        *DASHBOARD_OPEN_LABELS.values(),
        *LANGUAGE_LABELS,
        *LEGACY_LANGUAGE_ACTION_LABELS,
    }
    | {
        label
        for language_labels in DASHBOARD_LABELS.values()
        for action, label in language_labels.items()
        if action != "creator"
    }
)


def page_text(language: str, key: str) -> str:
    selected = language if language in DASHBOARD_TEXT else "fa"
    return DASHBOARD_TEXT[selected][key]


def dashboard_labels(language: str) -> dict[str, str]:
    selected = language if language in DASHBOARD_LABELS else "fa"
    labels = DASHBOARD_LABELS[selected].copy()
    labels["close"] = DASHBOARD_CLOSE_LABELS[selected]
    return labels


def dashboard_action_for_text(text: str, language: str) -> str | None:
    """Resolve current and legacy dashboard Reply Keyboard labels."""
    if text in {DASHBOARD_RETURN_LABEL, DASHBOARD_RETURN_LABEL_EN}:
        return "home"
    if text in DASHBOARD_OPEN_LABELS.values():
        return "open"
    if text in DASHBOARD_CLOSE_LABELS.values():
        return "close"
    if text in LANGUAGE_LABELS:
        return f"set-language:{LANGUAGE_LABELS[text]}"
    if text in LEGACY_LANGUAGE_ACTION_LABELS:
        return "language"

    labels = dashboard_labels(language)
    for action, label in labels.items():
        if action != "creator" and text == label:
            return action

    # Continue accepting old labels while older Telegram keyboards remain open.
    # The creator channel is deliberately excluded: it is a direct URL button,
    # not a bot command that should generate a reply.
    for language_labels in DASHBOARD_LABELS.values():
        for action, label in language_labels.items():
            if action != "creator" and text == label:
                return action
    return None


def dashboard_keyboard(language: str) -> InlineKeyboardMarkup:
    """Inline dashboard controls; every navigation click edits this message."""
    labels = dashboard_labels(language)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=labels["help"], callback_data="dashboard:help", style="success"
                ),
                InlineKeyboardButton(
                    text=labels["new"], callback_data="dashboard:new", style="success"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=labels["coin"], callback_data="dashboard:coin", style="primary"
                ),
                InlineKeyboardButton(
                    text=labels["settings"], callback_data="dashboard:settings", style="primary"
                ),
            ],
            [
                InlineKeyboardButton(
                    text=labels["stats"], callback_data="dashboard:stats", style="primary"
                )
            ],
            [
                InlineKeyboardButton(
                    text=labels["studio"], callback_data="dashboard:studio", style="primary"
                )
            ],
            [
                InlineKeyboardButton(
                    text=labels["close"], callback_data="dashboard:close", style="danger"
                )
            ],
        ]
    )


def dashboard_home_rich_message(language: str) -> InputRichMessage:
    """Build the dashboard header with a direct URL button inside rich content."""
    from aiogram.types import (
        InputRichBlockButtons,
        InputRichBlockDivider,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        RichMessageButton,
    )

    title_lines = page_text(language, "title").splitlines()
    heading = title_lines[0] if title_lines else "Q BUTTON"
    subtitle = title_lines[1] if len(title_lines) > 1 else ""
    creator_label = dashboard_labels(language)["creator"]

    blocks: list[Any] = [InputRichBlockSectionHeading(text=heading, size=1)]
    if subtitle:
        blocks.append(InputRichBlockParagraph(text=subtitle))
    blocks.extend(
        [
            InputRichBlockDivider(),
            InputRichBlockButtons(
                buttons=[
                    RichMessageButton(
                        text=creator_label,
                        url=CREATOR_CHANNEL_URL,
                        style="success",
                    )
                ],
                align="center",
            ),
        ]
    )
    return InputRichMessage(blocks=blocks, is_rtl=(language == "fa"))


def stats_keyboard(language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📂 پروژه‌های من" if fa else "📂 My Projects",
                    callback_data="dashboard:projects",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📜 تاریخچه" if fa else "📜 History",
                    callback_data="dashboard:history",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 بازگشت به داشبورد" if fa else "🔙 Back to dashboard",
                    callback_data="dashboard:home",
                    style="primary",
                )
            ],
        ]
    )


def _stats_summary_html(project_count: int, button_count: int, language: str) -> str:
    if language == "fa":
        return (
            "<h2>آمار و گزارش</h2>"
            "<p>خلاصه وضعیت پروژه‌های ذخیره‌شده</p>"
            "<hr/>"
            f"<blockquote><p><b>پروژه‌های ذخیره‌شده</b>: <mark>{project_count}</mark></p>"
            f"<p><b>مجموع دکمه‌ها</b>: <mark>{button_count}</mark></p></blockquote>"
            "<p>برای مشاهده جزئیات، یکی از بخش‌های زیر را انتخاب کن.</p>"
        )
    return (
        "<h2>Analytics &amp; Reports</h2>"
        "<p>Overview of your saved projects</p>"
        "<hr/>"
        f"<blockquote><p><b>Saved projects</b>: <mark>{project_count}</mark></p>"
        f"<p><b>Total buttons</b>: <mark>{button_count}</mark></p></blockquote>"
        "<p>Choose a section below to view the details.</p>"
    )


async def _live_dashboard_projects(message: Message, user_id: int) -> list[dict[str, Any]]:
    """Return only projects whose owner/manager role is still valid in Telegram."""
    from bot.handlers.project_management import _filter_live_authorized_projects
    from bot.services.button_project_service import ButtonProjectStore

    stored_projects = ButtonProjectStore().list_for_user(user_id)
    try:
        bot = message.bot
    except Exception:
        bot = None
    return await _filter_live_authorized_projects(bot, user_id, stored_projects)


def _project_history_text(projects: list[dict[str, Any]], language: str) -> str:
    """Render truthful project history from live-authorized saved project records."""
    is_farsi = language == "fa"

    if is_farsi:
        title = "تاریخچه پروژه‌ها"
        intro = "این صفحه زمان ایجاد و آخرین به‌روزرسانی پروژه‌های ذخیره‌شده را نشان می‌دهد."
        empty_title = "هنوز پروژه‌ای برای نمایش وجود ندارد."
        empty_description = (
            "پس از ثبت اولین دکمه روی پست کانال، سابقه آن پروژه در این بخش نمایش داده می‌شود."
        )
        created_label = "زمان ایجاد"
        updated_label = "آخرین به‌روزرسانی"
        post_label = "مشاهده پست"
        project_label = "پروژه"
        button_word = "دکمه"
    else:
        title = "Project history"
        intro = "This page shows when each saved project was created and last updated."
        empty_title = "There are no projects to display yet."
        empty_description = (
            "A project's timestamps appear here after buttons are first applied to a channel post."
        )
        created_label = "Created"
        updated_label = "Last updated"
        post_label = "Open post"
        project_label = "Project"
        button_word = "buttons"

    parts = [
        f"<h2>{html_escape(title, quote=False)}</h2>",
        f"<p>{html_escape(intro, quote=False)}</p>",
    ]
    if not projects:
        parts.extend(
            (
                f"<h3>{html_escape(empty_title, quote=False)}</h3>",
                f"<blockquote><p>{html_escape(empty_description, quote=False)}</p></blockquote>",
            )
        )
        return "\n\n".join(parts)

    for index, project in enumerate(projects, start=1):
        count = len(project.get("buttons") or [])
        created = html_escape(str(project.get("created_at") or "—"), quote=False)
        updated = html_escape(str(project.get("updated_at") or "—"), quote=False)
        post_url = str(project.get("post_url") or "").strip()
        if post_url.startswith(("https://", "http://")):
            safe_url = html_escape(post_url, quote=True)
            post_link = f'<a href="{safe_url}">{html_escape(post_label, quote=False)}</a>'
        else:
            post_link = html_escape(post_label, quote=False)

        project_name = f"{project_label} {_localize_history_number(index, language)}"
        count_text = (
            f"{_localize_history_number(count, language)} {button_word}"
            if is_farsi
            else f"{count} {button_word}"
        )
        parts.extend(
            (
                "<hr/>",
                "<h3>"
                f"{html_escape(project_name, quote=False)} · "
                f"{html_escape(count_text, quote=False)}</h3>",
                "<blockquote>"
                f"<p><mark><b>{html_escape(created_label, quote=False)}</b></mark></p>"
                f"<p><code>{created}</code></p>"
                f"<p><mark><b>{html_escape(updated_label, quote=False)}</b></mark></p>"
                f"<p><code>{updated}</code></p>"
                "</blockquote>",
                f"<p>{post_link}</p>",
            )
        )

    return "\n\n".join(parts)


def _localize_history_number(value: int, language: str) -> str:
    rendered = str(value)
    if language == "fa":
        return rendered.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    return rendered


def closed_keyboard(language: str) -> InlineKeyboardMarkup:
    """Compact inline button for reopening the dashboard in the same message."""
    selected = language if language in DASHBOARD_OPEN_LABELS else "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=DASHBOARD_OPEN_LABELS[selected],
                    callback_data="dashboard:open",
                    style="primary",
                )
            ]
        ]
    )


def settings_keyboard(language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🌐 تغییر زبان" if fa else "🌐 Change Language",
                    callback_data="dashboard:language",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="بازگشت به داشبورد" if fa else "Back to dashboard",
                    callback_data="dashboard:home",
                    style="primary",
                )
            ],
        ]
    )


def language_reply_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🇺🇸 English (United States)",
                    callback_data="language:en-US",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❤️🤍💚 فارسی", callback_data="language:fa", style="primary"
                )
            ],
            [
                InlineKeyboardButton(
                    text="بازگشت به داشبورد" if language == "fa" else "Back to dashboard",
                    callback_data="dashboard:home",
                    style="primary",
                )
            ],
        ]
    )


def page_keyboard(language: str) -> InlineKeyboardMarkup:
    label = DASHBOARD_RETURN_LABEL if language == "fa" else DASHBOARD_RETURN_LABEL_EN
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data="dashboard:home", style="primary")]
        ]
    )


def creator_keyboard(language: str) -> InlineKeyboardMarkup:
    return page_keyboard(language)


async def show_dashboard(message: Message, language: str) -> None:
    await message.answer_rich(
        rich_message=dashboard_home_rich_message(language),
        reply_markup=dashboard_keyboard(language),
    )


async def edit_dashboard(message: Message, language: str) -> None:
    """Return to the dashboard by editing the currently displayed bot message."""
    await message.edit_text(
        rich_message=dashboard_home_rich_message(language),
        reply_markup=dashboard_keyboard(language),
    )


async def _edit_dashboard_page(
    message: Message,
    text: str,
    language: str,
    keyboard: InlineKeyboardMarkup | None = None,
) -> None:
    await message.edit_text(
        rich_message=build_dashboard_message(text, language),
        reply_markup=keyboard or page_keyboard(language),
    )


async def _begin_builder(
    message: Message,
    state: FSMContext,
    language: str,
    *,
    edit_current: bool = False,
) -> None:
    from bot.handlers.button_builder import (
        format_builder_prompt,
        with_builder_navigation,
    )

    await state.clear()
    await state.set_state(ButtonBuilderStates.waiting_for_post)

    prompt = get_text(language, "send_post")
    rich_message = build_rich_message(
        format_builder_prompt(prompt, get_text(language, "builder_progress_post")),
        language,
    )
    keyboard = with_builder_navigation(None, language)
    if edit_current:
        await message.edit_text(rich_message=rich_message, reply_markup=keyboard)
    else:
        await message.answer_rich(rich_message=rich_message, reply_markup=keyboard)


async def _handle_dashboard_action(
    message: Message,
    state: FSMContext,
    action: str,
    language: str,
) -> None:
    if action == "studio":
        from bot.handlers.rich_message_studio import show_studio_menu

        await show_studio_menu(message, state, language)
        return

    if action == "new":
        await _begin_builder(message, state, language)
        return

    if action in {"home", "open"}:
        await state.clear()
        await show_dashboard(message, language)
        return

    await state.clear()

    if action == "close":
        await message.answer_rich(
            rich_message=build_dashboard_message(page_text(language, "closed"), language),
            reply_markup=closed_keyboard(language),
        )
        return

    if action == "projects":
        from bot.handlers.project_management import show_projects

        await show_projects(
            message,
            message.from_user.id if message.from_user else 0,
            language,
            edit=False,
        )
        return

    if action == "settings":
        await message.answer_rich(
            rich_message=build_dashboard_message(page_text(language, "settings"), language),
            reply_markup=settings_keyboard(language),
        )
        return

    if action == "language":
        await message.answer_rich(
            rich_message=build_dashboard_message(
                page_text(language, "settings_language"), language
            ),
            reply_markup=language_reply_keyboard(language),
        )
        return

    if action.startswith("set-language:"):
        selected_language = action.split(":", 1)[1]
        LanguageService().set_language(
            message.from_user.id if message.from_user else 0,
            selected_language,
        )
        await show_dashboard(message, selected_language)
        return

    if action == "creator":
        await state.clear()
        from bot.services.rich_message_service import rich_link

        creator_text = (
            page_text(language, "creator")
            + "\n\n"
            + rich_link(page_text(language, "creator_open"), CREATOR_CHANNEL_URL)
        )
        await message.answer_rich(
            rich_message=build_rich_message(creator_text, language),
            reply_markup=creator_keyboard(language),
        )
        return

    if action == "help":
        await state.clear()
        from bot.services.rich_message_service import build_help_message

        await message.answer_rich(
            rich_message=build_help_message(language),
            reply_markup=page_keyboard(language),
        )
        return

    if action == "stats":
        owner_id = message.from_user.id if message.from_user else 0
        projects = await _live_dashboard_projects(message, owner_id)
        total_buttons = sum(len(project.get("buttons") or []) for project in projects)
        summary = _stats_summary_html(len(projects), total_buttons, language)
        await message.answer_rich(
            rich_message=build_rich_message(summary, language),
            reply_markup=stats_keyboard(language),
        )
        return

    if action == "history":
        owner_id = message.from_user.id if message.from_user else 0
        projects = await _live_dashboard_projects(message, owner_id)
        await message.answer_rich(
            rich_message=build_rich_message(_project_history_text(projects, language), language),
            reply_markup=page_keyboard(language),
        )
        return

    if action in {"coin", "diamond"}:
        from bot.handlers.qdiamond_store import show_store_page

        await show_store_page(message, language)


@router.message(F.text.in_(DASHBOARD_BUTTON_LABELS))
async def dashboard_message(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None or message.text is None:
        return

    language = LanguageService().get_language(message.from_user.id) or "fa"
    action = dashboard_action_for_text(message.text, language)
    if action is None:
        return

    # A legacy Reply Keyboard sends a new user message and cannot edit the
    # original dashboard. Remove it once, then present the callback-based menu.
    await message.answer(
        (
            "منوی قدیمی به نسخه جدید منتقل شد؛ از دکمه‌های داخل پنل استفاده کن."
            if language == "fa"
            else "The old menu has been upgraded. Use the buttons inside the dashboard."
        ),
        reply_markup=ReplyKeyboardRemove(),
    )
    await state.clear()
    await show_dashboard(message, language)


@router.callback_query(F.data.startswith("dashboard:"))
async def dashboard_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    await callback.answer()
    language = LanguageService().get_language(callback.from_user.id) or "fa"
    action = (callback.data or "").split(":", 1)[1]
    message = callback.message

    if action in {"home", "open"}:
        await state.clear()
        await edit_dashboard(message, language)
        return

    if action == "new":
        await _begin_builder(message, state, language, edit_current=True)
        return

    if action == "close":
        await state.clear()
        await message.edit_text(
            rich_message=build_dashboard_message(page_text(language, "closed"), language),
            reply_markup=closed_keyboard(language),
        )
        return

    if action == "projects":
        await state.clear()
        try:
            from bot.handlers.project_management import show_projects

            # Replace the statistics page in place so the selected destination
            # is immediately visible and the old inline buttons cannot linger.
            await show_projects(message, callback.from_user.id, language, edit=True)
        except Exception:
            logger.exception("Unable to open projects from the statistics menu.")
            failure = (
                "بارگذاری پروژه‌ها انجام نشد. دوباره تلاش کن."
                if language == "fa"
                else "Projects could not be loaded. Please try again."
            )
            await message.edit_text(
                rich_message=build_rich_message(
                    "<h2>"
                    f"{'خطا در نمایش پروژه‌ها' if language == 'fa' else 'Unable to load projects'}"
                    "</h2>"
                    f"<blockquote><p>{html_escape(failure, quote=False)}</p></blockquote>",
                    language,
                ),
                reply_markup=page_keyboard(language),
            )
        return

    if action == "studio":
        await state.clear()
        from bot.handlers.rich_message_studio import show_studio_menu

        await show_studio_menu(message, state, language, edit=True)
        return

    if action == "settings":
        await state.clear()
        await _edit_dashboard_page(
            message, page_text(language, "settings"), language, settings_keyboard(language)
        )
        return

    if action == "language":
        await state.clear()
        await _edit_dashboard_page(
            message,
            page_text(language, "settings_language"),
            language,
            language_reply_keyboard(language),
        )
        return

    if action == "creator":
        await state.clear()
        from bot.services.rich_message_service import rich_link

        creator_text = (
            page_text(language, "creator")
            + "\n\n"
            + rich_link(page_text(language, "creator_open"), CREATOR_CHANNEL_URL)
        )
        await message.edit_text(
            rich_message=build_rich_message(creator_text, language),
            reply_markup=creator_keyboard(language),
        )
        return

    if action == "help":
        await state.clear()
        from bot.services.rich_message_service import build_help_message

        await message.edit_text(
            rich_message=build_help_message(language),
            reply_markup=page_keyboard(language),
        )
        return

    if action == "stats":
        await state.clear()
        projects = await _live_dashboard_projects(message, callback.from_user.id)
        total_buttons = sum(len(project.get("buttons") or []) for project in projects)
        summary = _stats_summary_html(len(projects), total_buttons, language)
        await message.edit_text(
            rich_message=build_rich_message(summary, language),
            reply_markup=stats_keyboard(language),
        )
        return

    if action == "history":
        await state.clear()
        try:
            projects = await _live_dashboard_projects(message, callback.from_user.id)
            history_html = _project_history_text(projects, language)
            # Edit the active statistics message instead of sending a detached
            # reply; the user stays in one predictable dashboard navigation flow.
            await message.edit_text(
                rich_message=build_rich_message(history_html, language),
                reply_markup=page_keyboard(language),
            )
        except Exception:
            logger.exception("Unable to open project history from the statistics menu.")
            failure = (
                "تاریخچه پروژه‌ها بارگذاری نشد. دوباره تلاش کن."
                if language == "fa"
                else "Project history could not be loaded. Please try again."
            )
            await message.edit_text(
                rich_message=build_rich_message(
                    "<h2>"
                    f"{'خطا در نمایش تاریخچه' if language == 'fa' else 'Unable to load history'}"
                    "</h2>"
                    f"<blockquote><p>{html_escape(failure, quote=False)}</p></blockquote>",
                    language,
                ),
                reply_markup=page_keyboard(language),
            )
        return

    if action in {"coin", "diamond"}:
        await state.clear()
        from bot.handlers.qdiamond_store import show_store_page

        await show_store_page(message, language, edit=True)
        return


@router.callback_query(F.data.startswith("language:"))
async def dashboard_language_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    selected_language = (callback.data or "").split(":", 1)[1]
    if selected_language not in {"fa", "en-US"}:
        return
    LanguageService().set_language(callback.from_user.id, selected_language)
    await edit_dashboard(callback.message, selected_language)
