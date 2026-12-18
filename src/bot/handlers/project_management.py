from __future__ import annotations

from html import escape as _html_escape
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.services.button_builder_service import (
    ALLOWED_LAYOUTS,
    build_button_keyboard,
    normalize_button_url,
)
from bot.services.button_project_service import (
    ButtonProjectNotFoundError,
    ButtonProjectStore,
)
from bot.services.channel_ownership import ChannelAccessService
from bot.services.language_service import LanguageService, get_text
from bot.services.plan_service import get_max_buttons
from bot.services.rich_message_service import build_rich_message
from bot.states import ButtonManagementStates

router = Router()


class ProjectUpdateError(RuntimeError):
    """The saved project could not be synchronized with its Telegram post."""


STYLE_KEYS: dict[str | None, str] = {
    None: "style_default",
    "primary": "style_primary",
    "success": "style_success",
    "danger": "style_danger",
}
STYLE_CALLBACKS: tuple[tuple[str, str, str | None], ...] = (
    ("default", "style_default", None),
    ("primary", "style_primary", "primary"),
    ("success", "style_success", "success"),
    ("danger", "style_danger", "danger"),
)


def _ui_bold(value: object) -> str:
    return f"<b>{_html_escape(str(value), quote=False)}</b>"


def _builder_prompt_html(value: str) -> str:
    """Use the same structured prompt hierarchy in project-management flows."""
    from bot.handlers.button_builder import format_builder_prompt

    return format_builder_prompt(value)


def _builder_completion_html(value: str) -> str:
    """Keep project-management completion messages consistent with the builder."""
    from bot.handlers.button_builder import format_builder_completion

    return format_builder_completion(value)


def _project_home_keyboard(
    markup: InlineKeyboardMarkup,
    language: str,
) -> InlineKeyboardMarkup:
    rows = list(markup.inline_keyboard)
    existing = {button.callback_data for row in rows for button in row}

    if "projects:home" not in existing:
        rows.append(
            [
                InlineKeyboardButton(
                    text=get_text(language, "builder_home"),
                    callback_data="projects:home",
                    style="danger",
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def _project_input_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=get_text(language, "builder_back"),
                    callback_data="projects:back-edit",
                    style="danger",
                ),
                InlineKeyboardButton(
                    text=get_text(language, "builder_home"),
                    callback_data="projects:home",
                    style="danger",
                ),
            ]
        ]
    )


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _layout_label(language: str, layout: str) -> str:
    return get_text(language, f"layout_name_{layout}")


def _project_list_keyboard(
    projects: list[dict[str, Any]],
    language: str,
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=get_text(
                    language,
                    "project_list_item",
                    number=index,
                    count=len(project.get("buttons") or []),
                ),
                callback_data=f"projects:open:{project['id']}",
                style="primary",
            )
        ]
        for index, project in enumerate(projects, start=1)
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "back"),
                callback_data="dashboard:home",
                style="danger",
            )
        ]
    )
    return _project_home_keyboard(
        InlineKeyboardMarkup(inline_keyboard=rows),
        language,
    )


def _project_detail_text(
    project: dict[str, Any],
    language: str,
) -> str:
    buttons = project.get("buttons", [])
    if buttons:
        lines = []
        for index, button in enumerate(buttons, start=1):
            style_key = STYLE_KEYS.get(button.get("style"), "style_default")
            lines.append(
                get_text(
                    language,
                    "project_button_line",
                    number=index,
                    title=button.get("title", ""),
                    url=button.get("url", ""),
                    style=get_text(language, style_key),
                )
            )
        button_text = "\n\n".join(lines)
    else:
        button_text = get_text(language, "empty_buttons")

    return get_text(
        language,
        "project_detail",
        post_url=project.get("post_url", ""),
        count=len(buttons),
        layout=_layout_label(language, project.get("layout", "vertical")),
        buttons=button_text,
    )


def _project_detail_rich_html(
    project: dict[str, Any],
    language: str,
) -> str:
    is_farsi = language == "fa"
    post_url = str(project.get("post_url", ""))
    buttons = project.get("buttons", [])
    layout = _layout_label(language, str(project.get("layout", "vertical")))

    if is_farsi:
        post_heading = "📌 پست ذخیره‌شده"
        open_post_label = "مشاهده پست"
        open_link_label = "مشاهده لینک"
        button_heading = f"🔘 دکمه‌های این پست ({len(buttons)})"
        layout_line = f"🧩 چیدمان: {_html_escape(layout)}"
        link_label = "لینک مقصد"
        color_label = "رنگ"
        empty_label = "این پست در حال حاضر دکمه‌ای ندارد."
    else:
        post_heading = "📌 Saved Post"
        open_post_label = "Open post"
        open_link_label = "Open link"
        button_heading = f"🔘 Buttons on this post ({len(buttons)})"
        layout_line = f"🧩 Layout: {_html_escape(layout)}"
        link_label = "Destination"
        color_label = "Color"
        empty_label = "This post currently has no buttons."

    safe_post = _html_escape(post_url, quote=True)
    sections = [
        f'<b>{post_heading}</b> · <a href="{safe_post}">{open_post_label}</a>\n{layout_line}',
        f"<b>{button_heading}</b>",
    ]

    if not buttons:
        sections.append(_html_escape(empty_label))
    else:
        for index, button in enumerate(buttons, start=1):
            title = _html_escape(button.get("title", ""))
            url = _html_escape(button.get("url", ""), quote=True)
            style_key = STYLE_KEYS.get(button.get("style"), "style_default")
            style_label = _html_escape(get_text(language, style_key))
            sections.append(
                f"<b>{index}. {title}</b>\n"
                f'🔗 {link_label}: <a href="{url}">{open_link_label}</a>\n'
                f"🎨 {color_label}: {style_label}"
            )

    return "\n──────────────\n".join(sections)


def _project_detail_keyboard(
    project: dict[str, Any],
    language: str,
) -> InlineKeyboardMarkup:
    project_id = str(project["id"])
    rows: list[list[InlineKeyboardButton]] = []

    for index, button in enumerate(project.get("buttons", [])):
        title = str(button.get("title", ""))[:24]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{get_text(language, 'edit')} {index + 1}: {title}"[:64],
                    callback_data=f"projects:edit:{project_id}:{index}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text=f"{get_text(language, 'delete')} {index + 1}",
                    callback_data=f"projects:delete:{project_id}:{index}",
                    style="danger",
                ),
            ]
        )

    owner_id = project.get("owner_id")
    if isinstance(owner_id, int) and len(project.get("buttons", [])) < get_max_buttons(owner_id):
        add_label = "➕ افزودن دکمه" if language == "fa" else "➕ Add a button"
        rows.append(
            [
                InlineKeyboardButton(
                    text=add_label,
                    callback_data=f"projects:add:{project_id}",
                    style="success",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "choose_layout"),
                callback_data=f"projects:layout:{project_id}",
                style="primary",
            )
        ]
    )

    post_url = project.get("post_url")
    if isinstance(post_url, str) and post_url.startswith(("https://", "http://")):
        rows.append(
            [
                InlineKeyboardButton(
                    text=get_text(language, "open_post"),
                    url=post_url,
                    style="primary",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "back"),
                callback_data="projects:list",
                style="danger",
            )
        ]
    )

    return _project_home_keyboard(
        InlineKeyboardMarkup(inline_keyboard=rows),
        language,
    )


def _edit_field_keyboard(
    project_id: str,
    button_index: int,
    language: str,
) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=get_text(language, "field_title"),
                    callback_data=f"projects:field:title:{project_id}:{button_index}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text=get_text(language, "field_url"),
                    callback_data=f"projects:field:url:{project_id}:{button_index}",
                    style="primary",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=get_text(language, "field_style"),
                    callback_data=f"projects:field:style:{project_id}:{button_index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text=get_text(language, "back"),
                    callback_data=f"projects:open:{project_id}",
                    style="danger",
                )
            ],
        ]
    )
    return _project_home_keyboard(markup, language)


def _style_keyboard(
    project_id: str,
    button_index: int,
    language: str,
) -> InlineKeyboardMarkup:
    color_buttons = [
        InlineKeyboardButton(
            text=get_text(language, label),
            callback_data=f"projects:style:{project_id}:{button_index}:{key}",
            style=style,
        )
        for key, label, style in STYLE_CALLBACKS
    ]
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            color_buttons[:2],
            color_buttons[2:],
            [
                InlineKeyboardButton(
                    text=get_text(language, "back"),
                    callback_data=f"projects:edit:{project_id}:{button_index}",
                    style="danger",
                )
            ],
        ]
    )
    return _project_home_keyboard(markup, language)


def _delete_confirmation_keyboard(
    language: str,
    project_id: str,
) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=get_text(language, "confirm_delete"),
                    callback_data="projects:delete-confirm",
                    style="danger",
                ),
                InlineKeyboardButton(
                    text=get_text(language, "cancel"),
                    callback_data="projects:delete-cancel",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=get_text(language, "back"),
                    callback_data=f"projects:open:{project_id}",
                    style="danger",
                )
            ],
        ]
    )
    return _project_home_keyboard(markup, language)


def _project_list_rich_html(
    projects: list[dict[str, Any]],
    language: str,
) -> str:
    """Render saved posts as separated, readable rich-message sections."""
    is_farsi = language == "fa"
    if is_farsi:
        title = "پروژه‌های من"
        intro = (
            f"{_localize_project_number(len(projects), language)} "
            "پست ذخیره‌شده برای مدیریت آماده است."
        )
        empty_title = "هنوز پروژه‌ای ذخیره نشده است."
        empty_description = "پس از ثبت دکمه‌ها روی یک پست، آن پروژه در این فهرست ظاهر می‌شود."
        project_label = "پروژه"
        post_label = "باز کردن پست"
        button_label = "تعداد دکمه‌ها"
        layout_label = "چیدمان"
    else:
        title = "My Projects"
        intro = f"{len(projects)} saved posts are ready to manage."
        empty_title = "No projects have been saved yet."
        empty_description = "A project appears here after buttons are applied to a channel post."
        project_label = "Project"
        post_label = "Open post"
        button_label = "Buttons"
        layout_label = "Layout"

    if not projects:
        return "\n\n".join(
            (
                f"<h2>{title}</h2>",
                f"<p><b>{_html_escape(empty_title)}</b></p>",
                f"<blockquote><p>{_html_escape(empty_description)}</p></blockquote>",
            )
        )

    sections = [f"<h2>{title}</h2>", f"<p>{_html_escape(intro)}</p>"]
    for index, project in enumerate(projects, start=1):
        project_number = _localize_project_number(index, language)
        button_count = _localize_project_number(len(project.get("buttons") or []), language)
        layout = _html_escape(
            _layout_label(language, str(project.get("layout", "vertical"))),
            quote=False,
        )
        post_url = str(project.get("post_url") or "").strip()
        if post_url.startswith(("https://", "http://")):
            safe_url = _html_escape(post_url, quote=True)
            post_link = f'<a href="{safe_url}">{post_label}</a>'
        else:
            post_link = _html_escape(post_label, quote=False)

        sections.extend(
            (
                "<hr/>",
                f"<h3>{project_label} {project_number}</h3>",
                "<blockquote>"
                f"<p><b>{_html_escape(button_label)}</b>: <mark>{button_count}</mark></p>"
                f"<p><b>{_html_escape(layout_label)}</b>: {layout}</p>"
                f"<p>{post_link}</p>"
                "</blockquote>",
            )
        )
    return "\n\n".join(sections)


def _localize_project_number(value: int, language: str) -> str:
    rendered = str(value)
    if language == "fa":
        return rendered.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    return rendered


async def _filter_live_authorized_projects(
    bot: Any,
    user_id: int,
    projects: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Hide projects unless the user's current Telegram channel role is valid."""
    if bot is None:
        return []

    service = ChannelAccessService()
    channel_access: dict[int, bool] = {}
    visible: list[dict[str, Any]] = []

    for project in projects:
        chat_id = project.get("chat_id")
        if (
            not isinstance(chat_id, int)
            or isinstance(chat_id, bool)
            or chat_id >= 0
        ):
            continue

        if chat_id not in channel_access:
            try:
                await service.verify_and_authorize(bot, chat_id, user_id)
            except Exception:
                channel_access[chat_id] = False
            else:
                channel_access[chat_id] = True

        if channel_access[chat_id]:
            visible.append(project)

    return visible


async def show_projects(
    message: Message,
    owner_id: int,
    language: str,
    *,
    edit: bool = False,
) -> None:
    stored_projects = ButtonProjectStore().list_for_user(owner_id)
    try:
        bot = message.bot
    except Exception:
        bot = None
    projects = await _filter_live_authorized_projects(bot, owner_id, stored_projects)
    rich_html = _project_list_rich_html(projects, language)
    if projects:
        markup = _project_list_keyboard(projects, language)
    else:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=get_text(language, "back"),
                        callback_data="dashboard:home",
                        style="danger",
                    )
                ]
            ]
        )

    markup = _project_home_keyboard(markup, language)

    if edit:
        await message.edit_text(
            rich_message=build_rich_message(rich_html, language), reply_markup=markup
        )
    else:
        await message.answer_rich(
            rich_message=build_rich_message(rich_html, language), reply_markup=markup
        )


async def _show_project(
    message: Message,
    project: dict[str, Any],
    language: str,
    *,
    edit: bool = True,
) -> None:
    rich_html = _project_detail_rich_html(project, language)
    markup = _project_detail_keyboard(project, language)
    if edit:
        await message.edit_text(
            rich_message=build_rich_message(rich_html, language), reply_markup=markup
        )
    else:
        await message.answer_rich(
            rich_message=build_rich_message(rich_html, language), reply_markup=markup
        )


async def _sync_project_to_telegram(
    bot: Any,
    project: dict[str, Any],
) -> None:
    buttons = project.get("buttons", [])
    markup = (
        build_button_keyboard(
            buttons,
            project["layout"],
            max_buttons=10,
        )
        if buttons
        else None
    )
    await bot.edit_message_reply_markup(
        chat_id=project["chat_id"],
        message_id=project["message_id"],
        reply_markup=markup,
    )


async def _restore_on_telegram_failure(
    *,
    store: ButtonProjectStore,
    previous: dict[str, Any],
    updated: dict[str, Any],
    bot: Any,
) -> bool:
    try:
        await _sync_project_to_telegram(bot, updated)
        return True
    except Exception:
        store.restore_snapshot(
            project_id=str(updated["id"]),
            owner_id=int(updated["owner_id"]),
            snapshot=previous,
        )
        return False


async def _apply_single_change(
    *,
    bot: Any,
    project_id: str,
    owner_id: int,
    button_index: int,
    changes: dict[str, Any] | None = None,
    delete: bool = False,
) -> dict[str, Any]:
    store = ButtonProjectStore()
    previous = store.get_for_user(project_id, owner_id)

    if delete:
        updated = store.delete_button(
            project_id=project_id,
            owner_id=owner_id,
            button_index=button_index,
        )
    else:
        updated = store.update_button(
            project_id=project_id,
            owner_id=owner_id,
            button_index=button_index,
            changes=changes or {},
        )

    if not await _restore_on_telegram_failure(
        store=store,
        previous=previous,
        updated=updated,
        bot=bot,
    ):
        raise ProjectUpdateError("Telegram post update failed")

    return updated


@router.callback_query(F.data == "projects:list")
async def projects_list_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()
    if not isinstance(callback.message, Message):
        return
    await show_projects(
        callback.message,
        callback.from_user.id,
        _language(callback.from_user.id),
        edit=True,
    )


@router.callback_query(F.data.startswith("projects:open:"))
async def project_open_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    project_id = (callback.data or "").rsplit(":", 1)[1]
    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await callback.message.edit_text(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    await _show_project(callback.message, project, language)


@router.callback_query(F.data.startswith("projects:edit:"))
async def project_edit_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    project_id, raw_index = parts[2], parts[3]
    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
        index = int(raw_index)
        button = project["buttons"][index]
    except (ButtonProjectNotFoundError, ValueError, IndexError, KeyError):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    await callback.message.edit_text(
        rich_message=build_rich_message(
            _ui_bold(
                get_text(
                    language,
                    "project_edit_menu",
                    number=index + 1,
                )
                + f"\n\n{button.get('title', '')}"
            ),
            language,
        ),
        reply_markup=_edit_field_keyboard(project_id, index, language),
    )


@router.callback_query(F.data.startswith("projects:field:"))
async def project_edit_field_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")
    if len(parts) != 5:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    field, project_id, raw_index = parts[2], parts[3], parts[4]
    try:
        index = int(raw_index)
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
        if not 0 <= index < len(project["buttons"]):
            raise IndexError
    except (ButtonProjectNotFoundError, ValueError, IndexError):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    if field == "style":
        await callback.message.edit_text(
            rich_message=build_rich_message(_ui_bold(get_text(language, "field_style")), language),
            reply_markup=_style_keyboard(project_id, index, language),
        )
        return

    await state.clear()
    if field == "title":
        await state.set_state(ButtonManagementStates.waiting_for_edit_title)
        await state.update_data(project_id=project_id, button_index=index)
        prompt = "edit_title_prompt"
    elif field == "url":
        await state.set_state(ButtonManagementStates.waiting_for_edit_url)
        await state.update_data(project_id=project_id, button_index=index)
        prompt = "edit_url_prompt"
    else:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    await callback.message.answer_rich(
        rich_message=build_rich_message(_builder_prompt_html(get_text(language, prompt)), language),
        reply_markup=_project_input_keyboard(language),
    )


@router.callback_query(F.data.startswith("projects:style:"))
async def project_style_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")
    if len(parts) != 5:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    project_id, raw_index, style_key = parts[2], parts[3], parts[4]
    styles: dict[str, str | None] = {
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }
    if style_key not in styles:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    try:
        updated = await _apply_single_change(
            bot=callback.bot,
            project_id=project_id,
            owner_id=callback.from_user.id,
            button_index=int(raw_index),
            changes={"style": styles[style_key]},
        )
    except (ButtonProjectNotFoundError, ValueError, TelegramAPIError, ProjectUpdateError):
        await callback.message.answer_rich(
            rich_message=build_rich_message(_ui_bold(get_text(language, "update_failed")), language)
        )
        return

    await _show_project(callback.message, updated, language)


@router.callback_query(F.data.startswith("projects:delete:"))
async def project_delete_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_action")), language
            )
        )
        return

    project_id, raw_index = parts[2], parts[3]
    try:
        index = int(raw_index)
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
        if not 0 <= index < len(project["buttons"]):
            raise IndexError
    except (ButtonProjectNotFoundError, ValueError, IndexError):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    await state.clear()
    await state.set_state(ButtonManagementStates.waiting_for_delete_confirmation)
    await state.update_data(project_id=project_id, button_index=index)
    await callback.message.edit_text(
        rich_message=build_rich_message(
            _ui_bold(
                get_text(
                    language,
                    "delete_prompt_selected",
                    number=index + 1,
                    title=str(project["buttons"][index].get("title", "")),
                )
            ),
            language,
        ),
        reply_markup=_delete_confirmation_keyboard(language, project_id),
    )


@router.callback_query(
    ButtonManagementStates.waiting_for_delete_confirmation,
    F.data == "projects:delete-confirm",
)
async def project_delete_confirm_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    data = await state.get_data()
    project_id = data.get("project_id")
    button_index = data.get("button_index")

    try:
        if not isinstance(project_id, str) or not isinstance(button_index, int):
            raise ButtonProjectNotFoundError("Missing delete target.")
        updated = await _apply_single_change(
            bot=callback.bot,
            project_id=project_id,
            owner_id=callback.from_user.id,
            button_index=button_index,
            delete=True,
        )
    except (ButtonProjectNotFoundError, ValueError, TelegramAPIError, ProjectUpdateError):
        await state.clear()
        await callback.message.answer_rich(
            rich_message=build_rich_message(_ui_bold(get_text(language, "update_failed")), language)
        )
        return

    await state.clear()
    await callback.message.answer_rich(
        rich_message=build_rich_message(_ui_bold(get_text(language, "delete_saved")), language)
    )
    await _show_project(callback.message, updated, language)


@router.callback_query(
    ButtonManagementStates.waiting_for_delete_confirmation,
    F.data == "projects:delete-cancel",
)
async def project_delete_cancel_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    data = await state.get_data()
    project_id = data.get("project_id")
    await state.clear()
    await callback.message.answer_rich(
        rich_message=build_rich_message(_ui_bold(get_text(language, "delete_cancelled")), language)
    )

    if isinstance(project_id, str):
        try:
            project = ButtonProjectStore().get_for_user(
                project_id,
                callback.from_user.id,
            )
        except ButtonProjectNotFoundError:
            return
        await _show_project(callback.message, project, language)


@router.message(ButtonManagementStates.waiting_for_edit_title)
async def project_receive_new_title(
    message: Message,
    state: FSMContext,
) -> None:
    language = _language(message.from_user.id) if message.from_user else "fa"
    title = (message.text or "").strip()
    if not 1 <= len(title) <= 64:
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_title_again")), language
            ),
            reply_markup=_project_input_keyboard(language),
        )
        return

    data = await state.get_data()
    project_id = data.get("project_id")
    button_index = data.get("button_index")
    if (
        message.from_user is None
        or not isinstance(project_id, str)
        or not isinstance(button_index, int)
    ):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    try:
        updated = await _apply_single_change(
            bot=message.bot,
            project_id=project_id,
            owner_id=message.from_user.id,
            button_index=button_index,
            changes={"title": title},
        )
    except (ButtonProjectNotFoundError, ValueError, TelegramAPIError, ProjectUpdateError):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(_ui_bold(get_text(language, "update_failed")), language)
        )
        return

    await state.clear()
    await message.answer_rich(
        rich_message=build_rich_message(_ui_bold(get_text(language, "edit_saved")), language)
    )
    await _show_project(message, updated, language, edit=False)


@router.message(ButtonManagementStates.waiting_for_edit_url)
async def project_receive_new_url(
    message: Message,
    state: FSMContext,
) -> None:
    language = _language(message.from_user.id) if message.from_user else "fa"
    url = normalize_button_url(message.text or "")
    if url is None:
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_url_again")), language
            ),
            reply_markup=_project_input_keyboard(language),
        )
        return

    data = await state.get_data()
    project_id = data.get("project_id")
    button_index = data.get("button_index")
    if (
        message.from_user is None
        or not isinstance(project_id, str)
        or not isinstance(button_index, int)
    ):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    try:
        updated = await _apply_single_change(
            bot=message.bot,
            project_id=project_id,
            owner_id=message.from_user.id,
            button_index=button_index,
            changes={"url": url},
        )
    except (ButtonProjectNotFoundError, ValueError, TelegramAPIError, ProjectUpdateError):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(_ui_bold(get_text(language, "update_failed")), language)
        )
        return

    await state.clear()
    await message.answer_rich(
        rich_message=build_rich_message(_ui_bold(get_text(language, "edit_saved")), language)
    )
    await _show_project(message, updated, language, edit=False)


@router.callback_query(F.data == "projects:back-edit")
async def project_back_to_edit_menu(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if not isinstance(callback.message, Message):
        return

    data = await state.get_data()
    project_id = data.get("project_id")
    button_index = data.get("button_index")
    language = _language(callback.from_user.id)

    await state.clear()

    if not isinstance(project_id, str) or not isinstance(button_index, int):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(_language(callback.from_user.id), "project_not_found")), language
            )
        )
        return

    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
        button = project["buttons"][button_index]
    except (ButtonProjectNotFoundError, IndexError, KeyError, TypeError):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")), language
            )
        )
        return

    await callback.message.edit_text(
        rich_message=build_rich_message(
            _ui_bold(
                get_text(language, "project_edit_menu", number=button_index + 1)
                + f"\n\n{button.get('title', '')}"
            ),
            language,
        ),
        reply_markup=_edit_field_keyboard(
            project_id,
            button_index,
            language,
        ),
    )


@router.callback_query(F.data == "projects:home")
async def projects_home_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()

    if not isinstance(callback.message, Message):
        return

    from bot.handlers.dashboard import show_dashboard

    await show_dashboard(
        callback.message,
        _language(callback.from_user.id),
    )


def _project_add_input_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=get_text(language, "back"),
                    callback_data="projects:add-cancel",
                    style="danger",
                ),
                InlineKeyboardButton(
                    text=get_text(language, "builder_home"),
                    callback_data="projects:home",
                    style="danger",
                ),
            ]
        ]
    )


def _add_style_keyboard(
    project_id: str,
    language: str,
) -> InlineKeyboardMarkup:
    color_buttons = [
        InlineKeyboardButton(
            text=get_text(language, label),
            callback_data=f"projects:add-style:{project_id}:{key}",
            style=style,
        )
        for key, label, style in STYLE_CALLBACKS
    ]
    rows = [color_buttons[:2], color_buttons[2:]]

    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "back"),
                callback_data="projects:add-cancel",
                style="danger",
            ),
            InlineKeyboardButton(
                text=get_text(language, "builder_home"),
                callback_data="projects:home",
                style="danger",
            ),
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _apply_new_button(
    *,
    bot: Any,
    project_id: str,
    owner_id: int,
    button: dict[str, Any],
    max_buttons: int,
    store: ButtonProjectStore | None = None,
) -> dict[str, Any]:
    active_store = store or ButtonProjectStore()
    previous = active_store.get_for_user(project_id, owner_id)

    updated = active_store.add_button(
        project_id=project_id,
        owner_id=owner_id,
        button=button,
        max_buttons=max_buttons,
    )

    if not await _restore_on_telegram_failure(
        store=active_store,
        previous=previous,
        updated=updated,
        bot=bot,
    ):
        raise ProjectUpdateError("Telegram post update failed")

    return updated


@router.callback_query(F.data.startswith("projects:add:"))
async def project_add_button_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")

    if len(parts) != 3:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    project_id = parts[2]

    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await callback.answer(
            get_text(language, "project_not_found"),
            show_alert=True,
        )
        return

    max_buttons = get_max_buttons(callback.from_user.id)

    if len(project.get("buttons", [])) >= max_buttons:
        limit_key = "premium_limit" if max_buttons == 10 else "free_limit"
        await callback.answer(
            get_text(language, limit_key),
            show_alert=True,
        )
        return

    await callback.answer()
    await state.clear()
    await state.set_state(ButtonManagementStates.waiting_for_add_title)
    await state.update_data(project_id=project_id)

    await callback.message.answer_rich(
        rich_message=build_rich_message(
            _builder_prompt_html(get_text(language, "button_title")),
            language,
        ),
        reply_markup=_project_add_input_keyboard(language),
    )


@router.message(ButtonManagementStates.waiting_for_add_title)
async def project_receive_add_title(
    message: Message,
    state: FSMContext,
) -> None:
    language = _language(message.from_user.id) if message.from_user else "fa"
    title = (message.text or "").strip()

    if not 1 <= len(title) <= 64:
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_title_again")),
                language,
            ),
            reply_markup=_project_add_input_keyboard(language),
        )
        return

    data = await state.get_data()
    project_id = data.get("project_id")

    if message.from_user is None or not isinstance(project_id, str):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            message.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    max_buttons = get_max_buttons(message.from_user.id)

    if len(project.get("buttons", [])) >= max_buttons:
        await state.clear()
        limit_key = "premium_limit" if max_buttons == 10 else "free_limit"
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, limit_key)),
                language,
            ),
        )
        return

    await state.update_data(new_button_title=title)
    await state.set_state(ButtonManagementStates.waiting_for_add_url)

    await message.answer_rich(
        rich_message=build_rich_message(
            _builder_prompt_html(
                get_text(
                    language,
                    "button_url",
                    number=len(project.get("buttons", [])) + 1,
                )
            ),
            language,
        ),
        reply_markup=_project_add_input_keyboard(language),
    )


@router.message(ButtonManagementStates.waiting_for_add_url)
async def project_receive_add_url(
    message: Message,
    state: FSMContext,
) -> None:
    language = _language(message.from_user.id) if message.from_user else "fa"
    url = normalize_button_url(message.text or "")

    if url is None:
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "invalid_url_again")),
                language,
            ),
            reply_markup=_project_add_input_keyboard(language),
        )
        return

    data = await state.get_data()
    project_id = data.get("project_id")
    title = data.get("new_button_title")

    if message.from_user is None or not isinstance(project_id, str) or not isinstance(title, str):
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            message.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await state.clear()
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    max_buttons = get_max_buttons(message.from_user.id)

    if len(project.get("buttons", [])) >= max_buttons:
        await state.clear()
        limit_key = "premium_limit" if max_buttons == 10 else "free_limit"
        await message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, limit_key)),
                language,
            ),
        )
        return

    await state.update_data(new_button_url=url)
    await state.set_state(ButtonManagementStates.choosing_add_style)

    await message.answer_rich(
        rich_message=build_rich_message(
            _builder_prompt_html(
                get_text(
                    language,
                    "choose_style",
                    number=len(project.get("buttons", [])) + 1,
                )
            ),
            language,
        ),
        reply_markup=_add_style_keyboard(project_id, language),
    )


@router.callback_query(F.data.startswith("projects:add-style:"))
async def project_add_style_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    language = _language(callback.from_user.id)

    if await state.get_state() != ButtonManagementStates.choosing_add_style.state:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    parts = (callback.data or "").split(":")

    if len(parts) != 4:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    project_id, style_key = parts[2], parts[3]

    styles: dict[str, str | None] = {
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }

    if style_key not in styles:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    data = await state.get_data()
    stored_project_id = data.get("project_id")
    title = data.get("new_button_title")
    url = data.get("new_button_url")

    if stored_project_id != project_id or not isinstance(title, str) or not isinstance(url, str):
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    max_buttons = get_max_buttons(callback.from_user.id)

    try:
        updated = await _apply_new_button(
            bot=callback.bot,
            project_id=project_id,
            owner_id=callback.from_user.id,
            button={
                "title": title,
                "url": url,
                "style": styles[style_key],
            },
            max_buttons=max_buttons,
        )
    except (ButtonProjectNotFoundError, ValueError, TelegramAPIError, ProjectUpdateError):
        await state.clear()
        await callback.answer(
            get_text(language, "update_failed"),
            show_alert=True,
        )
        return

    await callback.answer()
    await state.clear()

    await callback.message.answer_rich(
        rich_message=build_rich_message(
            _builder_completion_html(get_text(language, "completed")),
            language,
        ),
    )

    await _show_project(callback.message, updated, language)


@router.callback_query(F.data == "projects:add-cancel")
async def project_add_cancel_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if not isinstance(callback.message, Message):
        return

    language = _language(callback.from_user.id)
    data = await state.get_data()
    project_id = data.get("project_id")

    await state.clear()

    if not isinstance(project_id, str):
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    try:
        project = ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await callback.message.answer_rich(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "project_not_found")),
                language,
            ),
        )
        return

    await _show_project(callback.message, project, language)


def _project_layout_keyboard(
    project_id: str,
    language: str,
) -> InlineKeyboardMarkup:
    options = (
        ("horizontal", "layout_horizontal"),
        ("vertical", "layout_vertical"),
        ("mixed", "layout_mixed"),
    )

    rows = [
        [
            InlineKeyboardButton(
                text=get_text(language, label),
                callback_data=f"projects:set-layout:{project_id}:{layout}",
            )
        ]
        for layout, label in options
    ]

    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "back"),
                callback_data=f"projects:open:{project_id}",
                style="danger",
            )
        ]
    )

    rows.append(
        [
            InlineKeyboardButton(
                text=get_text(language, "builder_home"),
                callback_data="projects:home",
                style="danger",
            )
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _apply_layout_change(
    *,
    bot: Any,
    project_id: str,
    owner_id: int,
    layout: str,
    store: ButtonProjectStore | None = None,
) -> dict[str, Any]:
    active_store = store or ButtonProjectStore()
    previous = active_store.get_for_user(project_id, owner_id)

    updated = active_store.update_layout(
        project_id=project_id,
        owner_id=owner_id,
        layout=layout,
    )

    if not await _restore_on_telegram_failure(
        store=active_store,
        previous=previous,
        updated=updated,
        bot=bot,
    ):
        raise ProjectUpdateError("Telegram post layout update failed")

    return updated


@router.callback_query(F.data.startswith("projects:layout:"))
async def project_layout_callback(
    callback: CallbackQuery,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")

    if len(parts) != 3:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    project_id = parts[2]

    try:
        ButtonProjectStore().get_for_user(
            project_id,
            callback.from_user.id,
        )
    except ButtonProjectNotFoundError:
        await callback.answer(
            get_text(language, "project_not_found"),
            show_alert=True,
        )
        return

    await callback.answer()

    from bot.handlers.button_builder import format_layout_prompt

    await callback.message.edit_text(
        rich_message=build_rich_message(format_layout_prompt(language), language),
        reply_markup=_project_layout_keyboard(
            project_id,
            language,
        ),
    )


@router.callback_query(F.data.startswith("projects:set-layout:"))
async def project_set_layout_callback(
    callback: CallbackQuery,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    language = _language(callback.from_user.id)
    parts = (callback.data or "").split(":")

    if len(parts) != 4:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    project_id, layout = parts[2], parts[3]

    if layout not in ALLOWED_LAYOUTS:
        await callback.answer(
            get_text(language, "invalid_action"),
            show_alert=True,
        )
        return

    # Stop Telegram's callback spinner before synchronizing the channel post.
    await callback.answer()

    try:
        updated = await _apply_layout_change(
            bot=callback.bot,
            project_id=project_id,
            owner_id=callback.from_user.id,
            layout=layout,
        )
    except (
        ButtonProjectNotFoundError,
        ValueError,
        TelegramAPIError,
        ProjectUpdateError,
    ):
        await callback.message.edit_text(
            rich_message=build_rich_message(
                _ui_bold(get_text(language, "update_failed")),
                language,
            ),
            reply_markup=_project_layout_keyboard(project_id, language),
        )
        return

    await _show_project(
        callback.message,
        updated,
        language,
    )
