from __future__ import annotations

import contextlib
import re
from html import escape as html_escape

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
)

from bot.services.button_builder_service import (
    MAX_TITLE_LENGTH,
    build_button_keyboard,
    normalize_button_url,
)
from bot.services.button_project_service import (
    ButtonProjectStore,
)
from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.language_service import LanguageService, get_text
from bot.services.plan_service import get_max_buttons
from bot.services.post_quota_service import (
    DailyPostLimitReached,
    PostQuotaError,
    PostQuotaService,
    PostReservationInProgress,
    daily_limit_message,
    post_in_progress_message,
)
from bot.services.q_reactions_service import build_project_keyboard
from bot.services.rich_message_service import build_rich_message
from bot.services.telegram_service import (
    TelegramPostReferenceError,
    TelegramService,
    parse_telegram_post_url,
)
from bot.states import ButtonBuilderStates

router = Router()


STYLE_KEYS = {
    None: "style_default",
    "primary": "style_primary",
    "success": "style_success",
    "danger": "style_danger",
}


def user_language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def dashboard_reply_markup(language: str) -> InlineKeyboardMarkup:
    # Lazy import keeps handler modules free of an import cycle.
    from bot.handlers.dashboard import dashboard_keyboard

    return dashboard_keyboard(language)


def builder_bold(value: object) -> str:
    return f"<b>{html_escape(str(value), quote=False)}</b>"


def _escape_prompt_line(value: str) -> str:
    escaped = html_escape(value, quote=False)
    escaped = re.sub(
        r"https?://[^\s<>]+",
        lambda match: f"<code>{match.group(0)}</code>",
        escaped,
    )
    return escaped


def _format_prompt_detail(section: str) -> str:
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    if not lines:
        return ""

    label = lines[0].rstrip(":：")
    body = lines[1:]
    safe_label = f"<mark><b>{html_escape(label, quote=False)}</b></mark>"

    if not body:
        return f"<blockquote><p>{safe_label}</p></blockquote>"

    if all(line.startswith(("• ", "- ")) for line in body):
        items = "".join(f"<li>{_escape_prompt_line(line[2:].strip())}</li>" for line in body)
        body_html = f"<ul>{items}</ul>"
    else:
        body_html = "".join(f"<p>{_escape_prompt_line(line)}</p>" for line in body)

    return f"<blockquote><p>{safe_label}</p>{body_html}</blockquote>"


def format_builder_prompt(text: str, progress: str | None = None) -> str:
    """Render builder instructions as structured Telegram HTML."""
    sections = [section.strip() for section in text.split("\n\n") if section.strip()]
    if not sections:
        raise ValueError("Builder prompt cannot be empty.")

    if progress:
        progress_lines = [line.strip() for line in progress.splitlines() if line.strip()]
        heading = progress_lines[0]
        metadata = progress_lines[1:]
        details = sections
    else:
        heading = sections.pop(0)
        metadata = []
        details = sections

    parts = [f"<h2>{html_escape(heading, quote=False)}</h2>"]
    parts.extend(f"<p><i>{html_escape(line, quote=False)}</i></p>" for line in metadata)

    for index, section in enumerate(details):
        lines = [line.strip() for line in section.splitlines() if line.strip()]
        if not lines:
            continue

        if len(lines) > 1 or index > 0:
            rendered = _format_prompt_detail(section)
            if rendered:
                parts.append(rendered)
        else:
            parts.append(f"<p>{_escape_prompt_line(lines[0])}</p>")

    return "\n\n".join(parts)


def format_layout_prompt(language: str) -> str:
    """Render layout choices as spacious, structured bilingual Telegram HTML."""
    title = html_escape(
        get_text(language, "choose_layout_prompt"),
        quote=False,
    )
    introduction = html_escape(
        get_text(language, "layout_selection_intro"),
        quote=False,
    )
    hint = html_escape(
        get_text(language, "layout_selection_hint"),
        quote=False,
    )

    options = (
        ("layout_horizontal", "layout_horizontal_description"),
        ("layout_vertical", "layout_vertical_description"),
        ("layout_mixed", "layout_mixed_description"),
    )

    parts = [
        f"<h2>{title}</h2>",
        f"<p>{introduction}</p>",
        "<hr/>",
    ]

    for index, (label_key, description_key) in enumerate(options):
        label = html_escape(
            get_text(language, label_key),
            quote=False,
        )
        description = html_escape(
            get_text(language, description_key),
            quote=False,
        )

        parts.extend(
            (
                f"<p><mark><b>{label}</b></mark></p>",
                f"<blockquote>{description}</blockquote>",
            )
        )

        if index < len(options) - 1:
            parts.append("<hr/>")

    parts.append(f"<p><i>{hint}</i></p>")

    return "\n\n".join(parts)


def format_builder_completion(text: str) -> str:
    """Render completion copy as a clear heading and distinct follow-up blocks."""
    sections = [section.strip() for section in text.split("\n\n") if section.strip()]
    if not sections:
        raise ValueError("Builder completion message cannot be empty.")

    heading = html_escape(sections[0], quote=False)
    parts = [f"<h2>{heading}</h2>"]
    for index, section in enumerate(sections[1:]):
        safe = html_escape(section, quote=False)
        if index == len(sections[1:]) - 1:
            parts.append(f"<blockquote><p>{safe}</p></blockquote>")
        else:
            parts.append(f"<p>{safe}</p>")
    return "\n\n".join(parts)


def _localize_number(value: int, language: str) -> str:
    rendered = str(value)
    if language == "fa":
        return rendered.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    return rendered


def button_progress(
    language: str,
    phase: str,
    *,
    number: int,
    count: int,
) -> str:
    if phase not in {"title", "url", "style"}:
        raise ValueError("Unsupported button-builder progress phase.")
    if count < 1 or number < 1 or number > count:
        raise ValueError("Invalid button-builder progress position.")
    heading = get_text(language, f"builder_progress_{phase}")
    if count == 1:
        return heading
    counter = get_text(
        language,
        "builder_button_counter",
        number=_localize_number(number, language),
        count=_localize_number(count, language),
    )
    return f"{heading}\n{counter}"


def with_builder_navigation(
    markup: InlineKeyboardMarkup | None,
    language: str,
) -> InlineKeyboardMarkup:
    rows = list(markup.inline_keyboard) if markup is not None else []
    existing = {button.callback_data for row in rows for button in row}

    navigation = []
    if "builder:back" not in existing:
        navigation.append(
            InlineKeyboardButton(
                text=get_text(language, "builder_back"),
                callback_data="builder:back",
                style="danger",
            )
        )
    if "builder:home" not in existing:
        navigation.append(
            InlineKeyboardButton(
                text=get_text(language, "builder_home"),
                callback_data="builder:home",
                style="danger",
            )
        )

    if navigation:
        rows.append(navigation)

    return InlineKeyboardMarkup(inline_keyboard=rows)


def builder_navigation_keyboard(language: str) -> InlineKeyboardMarkup:
    return with_builder_navigation(None, language)


async def answer_builder_prompt(
    message: Message,
    text: str,
    language: str,
    markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | None = None,
    *,
    progress: str | None = None,
) -> None:
    reply_markup = (
        markup
        if isinstance(markup, ReplyKeyboardMarkup)
        else with_builder_navigation(markup, language)
    )
    await message.answer_rich(
        rich_message=build_rich_message(format_builder_prompt(text, progress), language),
        reply_markup=reply_markup,
    )


def count_keyboard(max_buttons: int) -> InlineKeyboardMarkup:
    numbers = [
        InlineKeyboardButton(
            text=str(number),
            callback_data=f"builder:count:{number}",
        )
        for number in range(1, max_buttons + 1)
    ]
    rows = [numbers[index : index + 5] for index in range(0, len(numbers), 5)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def layout_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=get_text(language, "layout_horizontal"),
                    callback_data="builder:layout:horizontal",
                )
            ],
            [
                InlineKeyboardButton(
                    text=get_text(language, "layout_vertical"),
                    callback_data="builder:layout:vertical",
                )
            ],
            [
                InlineKeyboardButton(
                    text=get_text(language, "layout_mixed"),
                    callback_data="builder:layout:mixed",
                )
            ],
        ]
    )


def style_keyboard(language: str) -> InlineKeyboardMarkup:
    options: list[tuple[str, str, str | None]] = [
        ("default", "style_default", None),
        ("primary", "style_primary", "primary"),
        ("success", "style_success", "success"),
        ("danger", "style_danger", "danger"),
    ]

    buttons = [
        InlineKeyboardButton(
            text=get_text(language, label),
            callback_data=f"builder:style:{key}",
            style=style,
        )
        for key, label, style in options
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    )


def confirmation_keyboard(
    buttons: list[dict[str, object]],
    layout: str,
    language: str,
    *,
    max_buttons: int = 5,
) -> InlineKeyboardMarkup:
    markup = build_button_keyboard(
        buttons,
        layout,
        max_buttons=max_buttons,
    )

    rows = list(markup.inline_keyboard)
    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "confirm"),
                callback_data="builder:confirm",
                style="success",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "cancel"),
                callback_data="builder:cancel",
                style="danger",
            )
        ]
    )

    return with_builder_navigation(
        InlineKeyboardMarkup(inline_keyboard=rows),
        language,
    )


async def ask_button_title(
    message: Message,
    state: FSMContext,
    language: str,
) -> None:
    data = await state.get_data()
    buttons = data.get("buttons", [])
    count = data.get("button_count", 0)
    if not isinstance(buttons, list) or not isinstance(count, int) or count < 1:
        raise ValueError("Button-builder progress data is invalid.")

    number = len(buttons) + 1
    await state.set_state(ButtonBuilderStates.waiting_for_button_title)
    await answer_builder_prompt(
        message,
        get_text(language, "button_title"),
        language,
        progress=button_progress(language, "title", number=number, count=count),
    )


def format_preview_message(
    buttons: list[dict[str, object]],
    layout: str,
    language: str,
) -> str:
    """Build a clean final review with a distinct, readable section per button."""
    if layout not in {"horizontal", "vertical", "mixed"}:
        raise ValueError("Unsupported preview layout.")
    if not buttons:
        raise ValueError("Preview requires at least one button.")

    heading = html_escape(get_text(language, "builder_progress_preview"), quote=False)
    intro = html_escape(get_text(language, "builder_preview_intro"), quote=False)
    title_label = html_escape(get_text(language, "builder_preview_title"), quote=False)
    destination_label = html_escape(get_text(language, "builder_preview_destination"), quote=False)
    color_label = html_escape(get_text(language, "builder_preview_color"), quote=False)
    preview_heading = html_escape(get_text(language, "builder_preview_heading"), quote=False)

    cards: list[str] = []
    for index, button in enumerate(buttons, start=1):
        title = html_escape(str(button.get("title", "")), quote=False)
        url = html_escape(str(button.get("url", "")), quote=False)
        style_value = button.get("style")
        style_key = STYLE_KEYS.get(
            style_value if isinstance(style_value, str) else None,
            "style_default",
        )
        style = html_escape(get_text(language, style_key), quote=False)
        number = _localize_number(index, language)
        cards.append(
            "<blockquote>"
            "<h3>"
            f"{number}. {html_escape(get_text(language, 'builder_button_heading'), quote=False)}"
            "</h3>"
            f"<p><b>{title_label}</b>: <mark>{title}</mark></p>"
            f"<p><b>{destination_label}</b></p>"
            f"<p><code>{url}</code></p>"
            f"<p><b>{color_label}</b>: <mark>{style}</mark></p>"
            "</blockquote>"
        )

    layout_label = html_escape(get_text(language, f"layout_name_{layout}"), quote=False)
    summary = get_text(
        language,
        "builder_preview_summary",
        count=_localize_number(len(buttons), language),
        layout=layout_label,
    )
    summary_lines = [line.strip() for line in summary.splitlines() if line.strip()]
    summary_html = "".join(
        f"<p><mark>{html_escape(line, quote=False)}</mark></p>" for line in summary_lines
    )
    summary_heading = html_escape(
        get_text(language, "builder_preview_summary_heading"), quote=False
    )
    extra = html_escape(get_text(language, "preview_expandable"), quote=False)

    return "\n\n".join(
        [
            f"<h2>{heading}</h2>",
            f"<p>{intro}</p>",
            f"<h3>{preview_heading}</h3>",
            *cards,
            f"<h3>{summary_heading}</h3>",
            f"<blockquote>{summary_html}</blockquote>",
            f"<blockquote expandable><p>{extra}</p></blockquote>",
        ]
    )


async def send_preview(
    message: Message,
    state: FSMContext,
    language: str,
) -> None:
    data = await state.get_data()
    buttons = data.get("buttons", [])
    layout = data.get("layout")
    owner_id = data.get("owner_id")

    max_buttons = (
        get_max_buttons(owner_id) if isinstance(owner_id, int) else int(data.get("max_buttons", 5))
    )

    if (
        not isinstance(buttons, list)
        or not isinstance(layout, str)
        or layout not in {"horizontal", "vertical", "mixed"}
        or not 1 <= len(buttons) <= max_buttons
    ):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                format_builder_prompt(get_text(language, "invalid_action")),
                language,
            ),
            reply_markup=dashboard_reply_markup(language),
        )
        return

    if not all(isinstance(button, dict) for button in buttons):
        raise ValueError("Invalid button entry in builder state.")

    preview = format_preview_message(buttons, layout, language)

    await state.update_data(max_buttons=max_buttons)
    await state.set_state(ButtonBuilderStates.waiting_for_confirmation)

    await message.answer_rich(
        rich_message=build_rich_message(preview, language),
        reply_markup=confirmation_keyboard(
            buttons,
            layout,
            language,
            max_buttons=max_buttons,
        ),
    )


@router.message(ButtonBuilderStates.waiting_for_post)
async def receive_post(
    message: Message,
    state: FSMContext,
) -> None:
    if message.from_user is None:
        return

    language = user_language(message.from_user.id)
    value = (message.text or "").strip()
    bot = message.bot
    if bot is None:
        await message.answer("Telegram bot context is unavailable. Please try again.")
        return

    try:
        post = parse_telegram_post_url(value)
        service = TelegramService(bot)
        await service.verify_chat_access(post.chat_id)

        chat = await bot.get_chat(chat_id=post.chat_id)
        if chat.type != "channel":
            raise ValueError("The link is not a channel post.")

        bot_info = await bot.get_me()
        member = await bot.get_chat_member(
            chat_id=chat.id,
            user_id=bot_info.id,
        )

        can_edit = member.status == "creator" or (
            member.status == "administrator" and bool(getattr(member, "can_edit_messages", False))
        )
        if not can_edit:
            raise PermissionError("Bot cannot edit channel posts.")

        # First registration is allowed only for the Telegram channel creator.
        # Later operations require either the registered owner or an approved
        # manager who is still an administrator with can_edit_messages.
        await ChannelAccessService().verify_and_authorize(
            bot,
            int(chat.id),
            message.from_user.id,
        )

        existing = ButtonProjectStore().get_by_telegram_post(
            chat_id=chat.id,
            message_id=post.message_id,
        )
        if existing and not ChannelOwnershipStore().is_authorized(
            int(chat.id), message.from_user.id
        ):
            await answer_builder_prompt(message, get_text(language, "post_access_denied"), language)
            return

        if existing is None:
            try:
                status = PostQuotaService().get_daily_status(message.from_user.id)
            except PostQuotaError:
                await answer_builder_prompt(
                    message,
                    get_text(language, "update_failed"),
                    language,
                )
                return

            if not status["is_vip"] and status["remaining"] <= 0:
                await answer_builder_prompt(
                    message,
                    daily_limit_message(language),
                    language,
                )
                return

    except ChannelAccessDenied as exc:
        await answer_builder_prompt(
            message,
            f"⛔ دسترسی این کانال تأیید نشد.\n\n{str(exc)}",
            language,
        )
        return
    except (TelegramPostReferenceError, ValueError):
        await answer_builder_prompt(message, get_text(language, "invalid_post"), language)
        return
    except (TelegramAPIError, PermissionError):
        await answer_builder_prompt(message, get_text(language, "post_access_denied"), language)
        return

    max_buttons = get_max_buttons(message.from_user.id)
    await state.update_data(
        post_url=value,
        chat_id=chat.id,
        message_id=post.message_id,
        owner_id=message.from_user.id,
        buttons=[],
        max_buttons=max_buttons,
    )
    await state.set_state(ButtonBuilderStates.choosing_count)
    await answer_builder_prompt(
        message,
        get_text(language, "post_verified"),
        language,
        count_keyboard(max_buttons),
        progress=get_text(language, "builder_progress_count"),
    )


@router.callback_query(
    ButtonBuilderStates.choosing_count,
    F.data.startswith("builder:count:"),
)
async def choose_count(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)

    try:
        count = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(get_text(language, "invalid_action"), show_alert=True)
        return

    max_buttons = get_max_buttons(callback.from_user.id)
    if not 1 <= count <= max_buttons:
        message_key = "premium_limit" if max_buttons == 10 else "free_limit"
        await callback.answer(get_text(language, message_key), show_alert=True)
        return

    await state.update_data(
        button_count=count,
        buttons=[],
        max_buttons=max_buttons,
    )
    await state.set_state(ButtonBuilderStates.choosing_layout)

    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            rich_message=build_rich_message(format_layout_prompt(language), language),
            reply_markup=with_builder_navigation(
                layout_keyboard(language),
                language,
            ),
        )


@router.callback_query(F.data.startswith("builder:layout:"))
async def choose_layout(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)
    layout = (callback.data or "").rsplit(":", 1)[1]

    if layout not in {"horizontal", "vertical", "mixed"}:
        await callback.answer(get_text(language, "invalid_action"), show_alert=True)
        return

    # Keep this handler independent of the FSM filter so an out-of-sync state
    # still receives an explicit callback response instead of spinning forever.
    current_state = await state.get_state()
    if current_state != ButtonBuilderStates.choosing_layout.state:
        await callback.answer(get_text(language, "invalid_action"), show_alert=True)
        return

    # Acknowledge before storage writes and the next Telegram message send.
    await callback.answer()
    await state.update_data(layout=layout)

    if isinstance(callback.message, Message):
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=None)
        await ask_button_title(callback.message, state, language)


@router.message(ButtonBuilderStates.waiting_for_button_title)
async def receive_button_title(
    message: Message,
    state: FSMContext,
) -> None:
    language = user_language(message.from_user.id) if message.from_user else "fa"
    title = (message.text or "").strip()

    if not 1 <= len(title) <= MAX_TITLE_LENGTH:
        await answer_builder_prompt(message, get_text(language, "invalid_title"), language)
        return

    await state.update_data(current_button={"title": title})
    await state.set_state(ButtonBuilderStates.waiting_for_button_url)

    data = await state.get_data()
    buttons = data.get("buttons", [])
    count = data.get("button_count", 0)
    number = len(buttons) + 1 if isinstance(buttons, list) else 1
    if not isinstance(count, int) or count < 1:
        await state.clear()
        await answer_builder_prompt(message, get_text(language, "invalid_action"), language)
        return
    await answer_builder_prompt(
        message,
        get_text(language, "button_url", number=number),
        language,
        progress=button_progress(language, "url", number=number, count=count),
    )


@router.message(ButtonBuilderStates.waiting_for_button_url)
async def receive_button_url(
    message: Message,
    state: FSMContext,
) -> None:
    language = user_language(message.from_user.id) if message.from_user else "fa"
    url = normalize_button_url(message.text or "")

    if url is None:
        await answer_builder_prompt(message, get_text(language, "invalid_url"), language)
        return

    data = await state.get_data()
    current = data.get("current_button")
    if not isinstance(current, dict):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(get_text(language, "invalid_action"), language)
        )
        return

    current["url"] = url
    await state.update_data(current_button=current)
    await state.set_state(ButtonBuilderStates.choosing_button_style)

    buttons = data.get("buttons", [])
    count = data.get("button_count", 0)
    number = len(buttons) + 1 if isinstance(buttons, list) else 1
    if not isinstance(count, int) or count < 1:
        await state.clear()
        await answer_builder_prompt(message, get_text(language, "invalid_action"), language)
        return
    await answer_builder_prompt(
        message,
        get_text(language, "choose_style", number=number),
        language,
        style_keyboard(language),
        progress=button_progress(language, "style", number=number, count=count),
    )


@router.callback_query(
    ButtonBuilderStates.choosing_button_style,
    F.data.startswith("builder:style:"),
)
async def choose_style(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)
    selected = (callback.data or "").rsplit(":", 1)[1]

    style_map: dict[str, str | None] = {
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }
    if selected not in style_map:
        await callback.answer(get_text(language, "invalid_action"), show_alert=True)
        return

    data = await state.get_data()
    current = data.get("current_button")
    buttons = data.get("buttons", [])
    count = data.get("button_count")

    if (
        not isinstance(current, dict)
        or not isinstance(buttons, list)
        or not isinstance(count, int)
        or count < 1
    ):
        await callback.answer(get_text(language, "invalid_action"), show_alert=True)
        return

    current["style"] = style_map[selected]
    buttons.append(current)
    await state.update_data(buttons=buttons, current_button=None)
    await callback.answer()

    if not isinstance(callback.message, Message):
        return

    if len(buttons) < count:
        await ask_button_title(callback.message, state, language)
    else:
        await send_preview(callback.message, state, language)


@router.callback_query(
    ButtonBuilderStates.waiting_for_confirmation,
    F.data == "builder:cancel",
)
async def cancel_builder(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)
    await state.clear()
    await callback.answer()

    if isinstance(callback.message, Message):
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer_rich(
            rich_message=build_rich_message(get_text(language, "cancelled"), language),
            reply_markup=dashboard_reply_markup(language),
        )


@router.callback_query(
    ButtonBuilderStates.waiting_for_confirmation,
    F.data == "builder:confirm",
)
async def confirm_builder(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)
    # Answer before filesystem and Telegram network operations.
    await callback.answer()
    bot = callback.bot
    if bot is None:
        return

    data = await state.get_data()
    store = ButtonProjectStore()
    previous: dict[str, object] | None = None
    saved: dict[str, object] | None = None
    quota = PostQuotaService()
    reservation = None
    telegram_updated = False
    chat_id = None
    message_id = None

    try:
        buttons = data["buttons"]
        layout = data["layout"]
        chat_id = data["chat_id"]
        message_id = data["message_id"]
        post_url = data["post_url"]
        owner_id = callback.from_user.id
        max_buttons = get_max_buttons(owner_id)

        if (
            not isinstance(buttons, list)
            or not isinstance(layout, str)
            or len(buttons) > max_buttons
        ):
            raise ValueError("Invalid button configuration or plan limit.")

        build_button_keyboard(
            buttons,
            layout,
            max_buttons=max_buttons,
        )

        previous = store.get_by_telegram_post(
            chat_id=chat_id,
            message_id=message_id,
        )

        if previous is not None and not store.can_manage_project(previous, owner_id):
            raise PermissionError("This post belongs to another channel owner or approved manager.")

        if previous is None:
            reservation = quota.reserve_post(
                user_id=owner_id,
                post_key=f"{chat_id}:{message_id}",
            )

        saved = store.save_project(
            owner_id=owner_id,
            post_url=post_url,
            chat_id=chat_id,
            message_id=message_id,
            buttons=buttons,
            layout=layout,
            max_buttons=max_buttons,
        )
        markup = build_project_keyboard(saved)

        result = await bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=markup,
        )
        telegram_updated = True
        returned_markup = getattr(result, "reply_markup", None)
        returned_count = (
            sum(len(row) for row in returned_markup.inline_keyboard)
            if returned_markup is not None
            else None
        )
        print(
            "[QButtons] Telegram edit response: "
            f"type={type(result).__name__}, "
            f"buttons={returned_count}, "
            f"chat_id={chat_id}, message_id={message_id}"
        )

        # Only a successfully updated new post consumes daily quota.
        quota.commit_reservation(reservation)
        reservation = None

    except Exception as exc:
        # If Telegram accepted an update to an already-managed post,
        # restore its previous keyboard. For a new post we cannot safely
        # reconstruct an unknown pre-existing keyboard from Bot API.
        if telegram_updated and previous is not None:
            try:
                previous_buttons = previous.get("buttons")
                previous_layout = previous.get("layout")
                if not isinstance(previous_buttons, list) or not isinstance(previous_layout, str):
                    raise ValueError("Stored project keyboard data is invalid.")
                old_markup = build_project_keyboard(previous)
                await bot.edit_message_reply_markup(
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=old_markup,
                )
            except Exception as rollback_error:
                print(f"[QButtons] Telegram rollback failed: {type(rollback_error).__name__}")

        if saved is not None:
            try:
                store.restore_snapshot(
                    project_id=str(saved["id"]),
                    owner_id=callback.from_user.id,
                    snapshot=previous,
                )
            except Exception as storage_error:
                print(f"[QButtons] Local rollback failed: {type(storage_error).__name__}")

        if reservation is not None:
            try:
                quota.release_reservation(reservation)
            except PostQuotaError as quota_error:
                print(f"[QButtons] Reservation release failed: {type(quota_error).__name__}")

        if isinstance(callback.message, Message):
            if isinstance(exc, DailyPostLimitReached):
                failure_text = daily_limit_message(language)
            elif isinstance(exc, PostReservationInProgress):
                failure_text = post_in_progress_message(language)
            else:
                failure_text = get_text(language, "update_failed")

            await callback.message.answer_rich(
                rich_message=build_rich_message(
                    failure_text,
                    language,
                ),
                reply_markup=dashboard_reply_markup(language),
            )

        await state.clear()
        return

    await state.clear()
    if isinstance(callback.message, Message):
        with contextlib.suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                format_builder_completion(get_text(language, "completed")),
                language,
            ),
            reply_markup=dashboard_reply_markup(language),
        )


async def _edit_builder_prompt(
    message: Message,
    text: str,
    language: str,
    markup: InlineKeyboardMarkup | None = None,
    *,
    progress: str | None = None,
) -> None:
    await message.edit_text(
        rich_message=build_rich_message(format_builder_prompt(text, progress), language),
        reply_markup=with_builder_navigation(markup, language),
    )


async def _return_to_dashboard(
    message: Message,
    state: FSMContext,
    language: str,
) -> None:
    await state.clear()
    with contextlib.suppress(TelegramAPIError):
        await message.edit_reply_markup(reply_markup=None)

    await message.answer_rich(
        rich_message=build_rich_message(builder_bold(get_text(language, "cancelled")), language),
        reply_markup=dashboard_reply_markup(language),
    )


@router.callback_query(F.data.in_({"builder:back", "builder:home"}))
async def builder_navigation(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    language = user_language(callback.from_user.id)
    current_state = await state.get_state()

    await callback.answer()

    if not isinstance(callback.message, Message):
        return

    message = callback.message

    if callback.data == "builder:home":
        await _return_to_dashboard(message, state, language)
        return

    if current_state == ButtonBuilderStates.waiting_for_post.state:
        await _return_to_dashboard(message, state, language)
        return

    data = await state.get_data()

    if current_state == ButtonBuilderStates.choosing_count.state:
        await state.set_state(ButtonBuilderStates.waiting_for_post)
        await _edit_builder_prompt(
            message,
            get_text(language, "send_post"),
            language,
            progress=get_text(language, "builder_progress_post"),
        )
        return

    if current_state == ButtonBuilderStates.choosing_layout.state:
        max_buttons = int(data.get("max_buttons", get_max_buttons(callback.from_user.id)))
        await state.set_state(ButtonBuilderStates.choosing_count)
        await _edit_builder_prompt(
            message,
            get_text(language, "choose_count"),
            language,
            count_keyboard(max_buttons),
            progress=get_text(language, "builder_progress_count"),
        )
        return

    if current_state == ButtonBuilderStates.waiting_for_button_title.state:
        buttons = data.get("buttons", [])
        buttons = list(buttons) if isinstance(buttons, list) else []

        if buttons:
            previous_button = buttons.pop()
            if not isinstance(previous_button, dict):
                await _return_to_dashboard(message, state, language)
                return

            await state.update_data(
                buttons=buttons,
                current_button=previous_button,
            )
            await state.set_state(ButtonBuilderStates.choosing_button_style)

            number = len(buttons) + 1
            await _edit_builder_prompt(
                message,
                get_text(language, "choose_style", number=number),
                language,
                style_keyboard(language),
                progress=button_progress(
                    language,
                    "style",
                    number=number,
                    count=int(data.get("button_count", len(buttons))),
                ),
            )
        else:
            await state.set_state(ButtonBuilderStates.choosing_layout)
            await message.edit_text(
                rich_message=build_rich_message(format_layout_prompt(language), language),
                reply_markup=with_builder_navigation(layout_keyboard(language), language),
            )
        return

    if current_state == ButtonBuilderStates.waiting_for_button_url.state:
        await state.set_state(ButtonBuilderStates.waiting_for_button_title)
        await _edit_builder_prompt(
            message,
            get_text(language, "button_title"),
            language,
            progress=button_progress(
                language,
                "title",
                number=len(data.get("buttons", [])) + 1,
                count=int(data.get("button_count", 1)),
            ),
        )
        return

    if current_state == ButtonBuilderStates.choosing_button_style.state:
        data_button = data.get("current_button")
        if not isinstance(data_button, dict):
            await _return_to_dashboard(message, state, language)
            return

        await state.set_state(ButtonBuilderStates.waiting_for_button_url)
        number = len(data.get("buttons", [])) + 1
        await _edit_builder_prompt(
            message,
            get_text(language, "button_url", number=number),
            language,
            progress=button_progress(
                language,
                "url",
                number=number,
                count=int(data.get("button_count", 1)),
            ),
        )
        return

    if current_state == ButtonBuilderStates.waiting_for_confirmation.state:
        buttons = data.get("buttons", [])
        buttons = list(buttons) if isinstance(buttons, list) else []

        if buttons:
            previous_button = buttons.pop()
            if not isinstance(previous_button, dict):
                await _return_to_dashboard(message, state, language)
                return

            await state.update_data(
                buttons=buttons,
                current_button=previous_button,
            )
            await state.set_state(ButtonBuilderStates.choosing_button_style)

            number = len(buttons) + 1
            await _edit_builder_prompt(
                message,
                get_text(language, "choose_style", number=number),
                language,
                style_keyboard(language),
                progress=button_progress(
                    language,
                    "style",
                    number=number,
                    count=int(data.get("button_count", len(buttons))),
                ),
            )
        else:
            await state.set_state(ButtonBuilderStates.choosing_layout)
            await message.edit_text(
                rich_message=build_rich_message(format_layout_prompt(language), language),
                reply_markup=with_builder_navigation(layout_keyboard(language), language),
            )
        return

    await _return_to_dashboard(message, state, language)
