from __future__ import annotations

import html
import logging
import re
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.services.channel_ownership import ChannelAccessDenied, ChannelAccessService
from bot.services.language_service import LanguageService
from bot.services.plan_service import get_feature_limit, has_feature
from bot.services.qdiamond_tiers import is_owner
from bot.services.rich_message_service import build_rich_message
from bot.services.rich_message_studio import (
    MAX_OWNER_STUDIO_BUTTONS,
    MAX_STUDIO_BUTTONS,
    RichMessageDraftNotFound,
    RichMessageStudioError,
    RichMessageStudioLimitError,
    RichMessageStudioStore,
    build_studio_message,
    build_studio_reply_markup,
)

router = Router()
logger = logging.getLogger(__name__)
LIST_PAGE_SIZE = 10


class RichMessageStudioStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_block_text = State()
    waiting_for_link_label = State()
    waiting_for_link_url = State()
    waiting_for_button_title = State()
    waiting_for_button_url = State()
    waiting_for_button_style = State()
    waiting_for_button_title_update = State()
    waiting_for_button_url_update = State()
    waiting_for_template_title = State()
    waiting_for_title_update = State()
    waiting_for_block_update = State()
    waiting_for_channel = State()


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _text(language: str, fa: str, en: str) -> str:
    return fa if language == "fa" else en


def _feature(user_id: int, name: str) -> bool:
    try:
        return has_feature(user_id, name)
    except Exception:
        logger.exception("Q Diamond feature check failed: %s", name)
        return False


def _limit(user_id: int, name: str) -> int | None:
    try:
        return get_feature_limit(user_id, name)
    except Exception:
        logger.exception("Q Diamond limit lookup failed: %s", name)
        return 0


def _store() -> RichMessageStudioStore:
    return RichMessageStudioStore()


def _draft_entitlements_allow(user_id: int, draft: dict[str, Any]) -> bool:
    """Re-check every feature used by a saved draft before preview/publication."""
    if not _feature(user_id, "rich_message_basic"):
        return False
    blocks = draft.get("blocks", [])
    if not isinstance(blocks, list):
        return False
    for block in blocks:
        if not isinstance(block, dict):
            return False
        block_type = block.get("type")
        if block_type == "paragraph":
            if not _feature(user_id, "rich_message_text"):
                return False
        elif block_type in {"heading", "quote", "code", "divider", "link"}:
            if not _feature(user_id, "rich_message_advanced_blocks"):
                return False
        else:
            return False
    buttons = draft.get("buttons", [])
    return not buttons or _feature(user_id, "rich_message_buttons")


def _menu_keyboard(language: str, user_id: int) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows = [
        [
            InlineKeyboardButton(
                text="➕ ساخت پیش‌نویس" if fa else "➕ New draft",
                callback_data="studio:new",
                style="success",
            ),
            InlineKeyboardButton(
                text="📝 پیش‌نویس‌ها" if fa else "📝 My drafts",
                callback_data="studio:drafts",
                style="primary",
            ),
        ]
    ]
    if _feature(user_id, "rich_message_templates"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="📚 قالب‌های من" if fa else "📚 My templates",
                    callback_data="studio:templates",
                    style="primary",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 داشبورد" if fa else "🔙 Dashboard",
                callback_data="studio:close",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _draft_keyboard(draft: dict[str, Any], language: str, user_id: int) -> InlineKeyboardMarkup:
    fa = language == "fa"
    draft_id = str(draft["id"])
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="✏️ ویرایش عنوان" if fa else "✏️ Edit title",
                callback_data=f"studio:title-edit:{draft_id}",
                style="primary",
            )
        ],
        [
            InlineKeyboardButton(
                text="➕ پاراگراف" if fa else "➕ Paragraph",
                callback_data=f"studio:add:paragraph:{draft_id}",
                style="primary",
            )
        ]
    ]
    # RICH_FORM_STAGE04_INTEGRATION: attach one Form Builder form to this draft.
    if _feature(user_id, "rich_message_forms"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="📝 مدیریت فرم" if fa else "📝 Form",
                    callback_data=f"studio:forms:{draft_id}",
                    style="primary",
                )
            ]
        )

    # RICH_MEDIA_STAGE03_INTEGRATION: media selection is tied to this owned draft.
    if _feature(user_id, "rich_message_media"):
        from bot.features.rich_media_service import count_draft_media

        media_count = count_draft_media(user_id, draft_id)
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"🖼 رسانه‌ها ({media_count})"
                        if fa
                        else f"🖼 Media ({media_count})"
                    ),
                    callback_data=f"studio:media:{draft_id}",
                    style="primary",
                )
            ]
        )

    if _feature(user_id, "rich_message_advanced_blocks"):
        rows.extend(
            [
                [
                    InlineKeyboardButton(
                        text="🔠 تیتر" if fa else "🔠 Heading",
                        callback_data=f"studio:add:heading:{draft_id}",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text="❝ نقل‌قول" if fa else "❝ Quote",
                        callback_data=f"studio:add:quote:{draft_id}",
                        style="primary",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="</> کد" if fa else "</> Code",
                        callback_data=f"studio:add:code:{draft_id}",
                        style="primary",
                    ),
                    InlineKeyboardButton(
                        text="➖ جداکننده" if fa else "➖ Divider",
                        callback_data=f"studio:add:divider:{draft_id}",
                        style="primary",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="🔗 لینک متنی" if fa else "🔗 Text link",
                        callback_data=f"studio:add:link:{draft_id}",
                        style="primary",
                    )
                ],
            ]
        )
    if _feature(user_id, "rich_message_buttons"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔘 افزودن دکمه لینک" if fa else "🔘 Add URL button",
                    callback_data=f"studio:add:button:{draft_id}",
                    style="primary",
                )
            ]
        )
    for index, block in enumerate(draft.get("blocks", [])):
        if not isinstance(block, dict):
            continue
        block_label = str(block.get("text", ""))[:18] or ("جداکننده" if fa else "Divider")
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"⚙️ بخش {index + 1}: {block_label}"
                        if fa
                        else f"⚙️ Block {index + 1}: {block_label}"
                    )[:64],
                    callback_data=f"studio:block-manage:{draft_id}:{index}",
                    style="primary",
                )
            ]
        )

    for index, button in enumerate(draft.get("buttons", [])):
        if not isinstance(button, dict):
            continue
        button_label = str(button.get("text", ""))[:18]
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"⚙️ دکمه {index + 1}: {button_label}"
                        if fa
                        else f"⚙️ Button {index + 1}: {button_label}"
                    )[:64],
                    callback_data=f"studio:button-manage:{draft_id}:{index}",
                    style="primary",
                )
            ]
        )

    action_row = [
        InlineKeyboardButton(
            text="👁 پیش‌نمایش" if fa else "👁 Preview",
            callback_data=f"studio:preview:{draft_id}",
            style="success",
        ),
        InlineKeyboardButton(
            text="🚀 انتشار" if fa else "🚀 Publish",
            callback_data=f"studio:publish:{draft_id}",
            style="success",
        ),
    ]
    rows.append(action_row)
    if _feature(user_id, "rich_message_templates"):
        rows.append(
            [
                InlineKeyboardButton(
                    text="💾 ذخیره به‌عنوان قالب" if fa else "💾 Save as template",
                    callback_data=f"studio:save-template:{draft_id}",
                    style="primary",
                )
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="🗑 حذف پیش‌نویس" if fa else "🗑 Delete draft",
                    callback_data=f"studio:delete:{draft_id}",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ منوی استودیو" if fa else "⬅️ Studio menu",
                    callback_data="studio:home",
                    style="primary",
                )
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _page_navigation_row(
    *,
    page: int,
    page_count: int,
    prefix: str,
    language: str,
) -> list[InlineKeyboardButton] | None:
    if page_count <= 1:
        return None
    fa = language == "fa"
    row: list[InlineKeyboardButton] = []
    if page > 0:
        row.append(
            InlineKeyboardButton(
                text="⬅️ قبلی" if fa else "⬅️ Previous",
                callback_data=f"studio:{prefix}-page:{page - 1}",
                style="primary",
            )
        )
    row.append(
        InlineKeyboardButton(
            text=f"{page + 1}/{page_count}",
            callback_data=f"studio:{prefix}-page:{page}",
            style="primary",
        )
    )
    if page + 1 < page_count:
        row.append(
            InlineKeyboardButton(
                text="بعدی ➡️" if fa else "Next ➡️",
                callback_data=f"studio:{prefix}-page:{page + 1}",
                style="primary",
            )
        )
    return row


def _draft_list_keyboard(
    drafts: list[dict[str, Any]],
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    page_count = max(1, (len(drafts) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * LIST_PAGE_SIZE
    rows: list[list[InlineKeyboardButton]] = []
    for draft in drafts[start : start + LIST_PAGE_SIZE]:
        draft_id = str(draft["id"])
        title = str(draft.get("title", "Untitled"))[:32]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📄 {title}",
                    callback_data=f"studio:open:{draft_id}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🗑" if fa else "Delete",
                    callback_data=f"studio:delete:{draft_id}",
                    style="danger",
                ),
            ]
        )
    navigation = _page_navigation_row(
        page=selected_page,
        page_count=page_count,
        prefix="drafts",
        language=language,
    )
    if navigation:
        rows.append(navigation)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 بازگشت" if fa else "🔙 Back",
                callback_data="studio:home",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _template_list_keyboard(
    templates: list[dict[str, Any]],
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    page_count = max(1, (len(templates) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * LIST_PAGE_SIZE
    rows: list[list[InlineKeyboardButton]] = []
    for template in templates[start : start + LIST_PAGE_SIZE]:
        template_id = str(template["id"])
        title = str(template.get("title", "Untitled"))[:32]
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📚 {title}",
                    callback_data=f"studio:template-use:{template_id}",
                    style="success",
                ),
                InlineKeyboardButton(
                    text="🗑" if fa else "Delete",
                    callback_data=f"studio:template-delete:{template_id}",
                    style="danger",
                ),
            ]
        )
    navigation = _page_navigation_row(
        page=selected_page,
        page_count=page_count,
        prefix="templates",
        language=language,
    )
    if navigation:
        rows.append(navigation)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 بازگشت" if fa else "🔙 Back",
                callback_data="studio:home",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _list_page_heading(language: str, title: str, page: int, page_count: int) -> str:
    if language == "fa":
        return f"<h2>{html.escape(title)}</h2><p>صفحه {page + 1} از {page_count}</p>"
    return f"<h2>{html.escape(title)}</h2><p>Page {page + 1} of {page_count}</p>"


def _button_style_keyboard(
    draft_id: str,
    language: str,
    *,
    button_index: int | None = None,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    styles = (
        ("default", "⚪️ شفاف" if fa else "⚪️ Default", None),
        ("primary", "🔵 آبی" if fa else "🔵 Blue", "primary"),
        ("success", "🟢 سبز" if fa else "🟢 Green", "success"),
        ("danger", "🔴 قرمز" if fa else "🔴 Red", "danger"),
    )
    rows = []
    for key, label, _style in styles:
        callback_data = (
            f"studio:button-style-set:{draft_id}:{button_index}:{key}"
            if button_index is not None
            else f"studio:button-style:{draft_id}:{key}"
        )
        rows.append(
            [InlineKeyboardButton(text=label, callback_data=callback_data, style="primary")]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="انصراف" if fa else "Cancel",
                callback_data=f"studio:open:{draft_id}",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _style_value(style_key: str) -> str | None:
    styles: dict[str, str | None] = {
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }
    if style_key not in styles:
        raise ValueError("Unsupported button style.")
    return styles[style_key]

async def _send_prompt(
    message: Message, language: str, fa: str, en: str, *, edit: bool = False
) -> None:
    rich_message = build_rich_message(
        f"<p>{html.escape(_text(language, fa, en))}</p>", language
    )
    if edit:
        await message.edit_text(rich_message=rich_message, reply_markup=None)
    else:
        await message.answer_rich(rich_message=rich_message)


async def _show_draft(
    message: Message,
    draft: dict[str, Any],
    language: str,
    *,
    user_id: int,
    edit: bool = False,
) -> None:
    rich_message = build_studio_message(draft)
    keyboard = _draft_keyboard(draft, language, user_id)
    if edit:
        try:
            await message.edit_text(rich_message=rich_message, reply_markup=keyboard)
            return
        except TelegramAPIError:
            logger.debug("Studio draft message could not be edited; sending a new message.")
    await message.answer_rich(rich_message=rich_message, reply_markup=keyboard)


async def show_studio_menu(
    message: Message,
    state: FSMContext,
    language: str | None = None,
    *,
    edit: bool = False,
) -> None:
    if message.from_user is None:
        return
    user_id = message.from_user.id
    selected_language = language or _language(user_id)
    await state.clear()
    if not _feature(user_id, "rich_message_basic"):
        await _send_prompt(
            message,
            selected_language,
            (
                "استودیوی پیام پیشرفته از امکانات پلن Q Diamond است. "
                "برای دسترسی، پلن مناسب را فعال کن."
            ),
            "Rich Message Studio is included with Q Diamond. Activate an eligible plan to use it.",
            edit=edit,
        )
        return
    fa = selected_language == "fa"
    body = (
        (
            "<h2>استودیوی پیام پیشرفته</h2>"
            "<p>پیام‌های چندبخشی بساز، پیش‌نویس‌ها را ذخیره کن، قالب بساز "
            "و پیش از انتشار نتیجه را ببین.</p>"
        )
        if fa
        else (
            "<h2>Rich Message Studio</h2>"
            "<p>Compose structured messages, keep drafts, reuse templates, "
            "preview, and publish to a channel.</p>"
        )
    )
    rich_message = build_rich_message(body, selected_language)
    markup = _menu_keyboard(selected_language, user_id)
    if edit:
        await message.edit_text(rich_message=rich_message, reply_markup=markup)
    else:
        await message.answer_rich(rich_message=rich_message, reply_markup=markup)


@router.message(Command("studio"))
async def studio_command(message: Message, state: FSMContext) -> None:
    await show_studio_menu(message, state)


@router.callback_query(F.data.startswith("studio:"))
async def studio_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    user_id = callback.from_user.id
    language = _language(user_id)
    message = callback.message
    parts = (callback.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    await callback.answer()
    if action != "button-style":
        await state.clear()

    if action == "home":
        await show_studio_menu(message, state, language, edit=True)
        return

    if action == "close":
        await state.clear()
        from bot.handlers.dashboard import edit_dashboard

        await edit_dashboard(message, language)
        return

    if action == "new":
        if not (_feature(user_id, "rich_message_basic") and _feature(user_id, "rich_message_text")):
            await _send_prompt(
                message,
                language,
                "این قابلیت در پلن فعلی فعال نیست.",
                "This feature is not enabled for your current plan.",
            )
            return
        max_drafts = _limit(user_id, "drafts")
        if max_drafts == 0:
            await _send_prompt(
                message,
                language,
                "سهمیه پیش‌نویس پلن فعلی صفر است.",
                "Your current plan has no draft allowance.",
            )
            return
        await state.clear()
        await state.set_state(RichMessageStudioStates.waiting_for_title)
        await _send_prompt(
            message,
            language,
            "عنوان پیش‌نویس را ارسال کن (۲ تا ۸۰ نویسه).",
            "Send a draft title (2–80 characters).",
        )
        return

    if action == "drafts":
        drafts = _store().list_drafts(user_id)
        if not drafts:
            await message.answer_rich(
                rich_message=build_rich_message(
                    (
                        "<p>هنوز پیش‌نویسی نداری.</p>"
                        if language == "fa"
                        else "<p>You do not have any drafts yet.</p>"
                    ),
                    language,
                ),
                reply_markup=_menu_keyboard(language, user_id),
            )
            return
        page_count = max(1, (len(drafts) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
        title = "پیش‌نویس‌های من" if language == "fa" else "My drafts"
        await message.answer_rich(
            rich_message=build_rich_message(
                _list_page_heading(language, title, 0, page_count), language
            ),
            reply_markup=_draft_list_keyboard(drafts, language, page=0),
        )
        return

    if action == "drafts-page" and len(parts) == 3 and parts[2].isdigit():
        drafts = _store().list_drafts(user_id)
        page_count = max(1, (len(drafts) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
        page = min(int(parts[2]), page_count - 1)
        title = "پیش‌نویس‌های من" if language == "fa" else "My drafts"
        await message.edit_text(
            rich_message=build_rich_message(
                _list_page_heading(language, title, page, page_count), language
            ),
            reply_markup=_draft_list_keyboard(drafts, language, page=page),
        )
        return

    if action == "templates":
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها در پلن فعلی فعال نیست.",
                "Templates are not enabled for your current plan.",
            )
            return
        templates = _store().list_templates(user_id)
        if not templates:
            await message.answer_rich(
                rich_message=build_rich_message(
                    (
                        "<p>هنوز قالبی ذخیره نکرده‌ای.</p>"
                        if language == "fa"
                        else "<p>You have not saved any templates yet.</p>"
                    ),
                    language,
                ),
                reply_markup=_menu_keyboard(language, user_id),
            )
            return
        page_count = max(1, (len(templates) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
        title = "قالب‌های من" if language == "fa" else "My templates"
        await message.answer_rich(
            rich_message=build_rich_message(
                _list_page_heading(language, title, 0, page_count), language
            ),
            reply_markup=_template_list_keyboard(templates, language, page=0),
        )
        return

    if action == "templates-page" and len(parts) == 3 and parts[2].isdigit():
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها در پلن فعلی فعال نیست.",
                "Templates are not enabled for your current plan.",
            )
            return
        templates = _store().list_templates(user_id)
        page_count = max(1, (len(templates) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
        page = min(int(parts[2]), page_count - 1)
        title = "قالب‌های من" if language == "fa" else "My templates"
        await message.edit_text(
            rich_message=build_rich_message(
                _list_page_heading(language, title, page, page_count), language
            ),
            reply_markup=_template_list_keyboard(templates, language, page=page),
        )
        return

    if action == "open" and len(parts) == 3:
        draft = _store().get_draft(user_id, parts[2])
        if draft is None:
            await _send_prompt(
                message,
                language,
                "پیش‌نویس پیدا نشد یا به آن دسترسی نداری.",
                "Draft not found or access denied.",
            )
            return
        try:
            await _show_draft(message, draft, language, user_id=user_id, edit=True)
        except ValueError as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "title-edit" and len(parts) == 3:
        if not _feature(user_id, "rich_message_basic"):
            await _send_prompt(
                message,
                language,
                "این قابلیت در پلن فعلی فعال نیست.",
                "This feature is not enabled for your plan.",
            )
            return
        if _store().get_draft(user_id, parts[2]) is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        await state.clear()
        await state.update_data(studio_draft_id=parts[2])
        await state.set_state(RichMessageStudioStates.waiting_for_title_update)
        await _send_prompt(
            message,
            language,
            "عنوان جدید پیش‌نویس را ارسال کن.",
            "Send the new draft title.",
        )
        return

    if action == "block-manage" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        fa = language == "fa"
        block = draft["blocks"][index]
        buttons = []
        if block.get("type") != "divider":
            buttons.append(
                [InlineKeyboardButton(
                    text="✏️ ویرایش متن" if fa else "✏️ Edit text",
                    callback_data=f"studio:block-edit:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        buttons.append(
            [
                InlineKeyboardButton(
                    text="⬆️ بالا" if fa else "⬆️ Move up",
                    callback_data=f"studio:block-move:{parts[2]}:{index}:up",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="⬇️ پایین" if fa else "⬇️ Move down",
                    callback_data=f"studio:block-move:{parts[2]}:{index}:down",
                    style="primary",
                ),
            ]
        )
        buttons.append(
            [InlineKeyboardButton(
                text="🗑 حذف بخش" if fa else "🗑 Delete block",
                callback_data=f"studio:block-delete:{parts[2]}:{index}",
                style="danger",
            )]
        )
        buttons.append(
            [InlineKeyboardButton(
                text="بازگشت" if fa else "Back",
                callback_data=f"studio:open:{parts[2]}",
                style="primary",
            )]
        )
        await message.answer_rich(
            rich_message=build_rich_message(
                "<p>عملیات موردنظر برای این بخش را انتخاب کن.</p>"
                if fa else "<p>Choose an action for this block.</p>",
                language,
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
        return

    if action == "button-manage" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("buttons", [])):
            await _send_prompt(
                message, language, "دکمه پیام پیدا نشد.", "Message button not found."
            )
            return
        fa = language == "fa"
        buttons = [
            [
                InlineKeyboardButton(
                    text="✏️ ویرایش عنوان" if fa else "✏️ Edit label",
                    callback_data=f"studio:button-title-edit:{parts[2]}:{index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔗 ویرایش لینک" if fa else "🔗 Edit URL",
                    callback_data=f"studio:button-url-edit:{parts[2]}:{index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🎨 تغییر رنگ" if fa else "🎨 Change color",
                    callback_data=f"studio:button-style-edit:{parts[2]}:{index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬆️ بالا" if fa else "⬆️ Move up",
                    callback_data=f"studio:button-move:{parts[2]}:{index}:up",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="⬇️ پایین" if fa else "⬇️ Move down",
                    callback_data=f"studio:button-move:{parts[2]}:{index}:down",
                    style="primary",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🗑 حذف دکمه" if fa else "🗑 Delete button",
                    callback_data=f"studio:button-delete:{parts[2]}:{index}",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="بازگشت" if fa else "Back",
                    callback_data=f"studio:open:{parts[2]}",
                    style="primary",
                )
            ],
        ]
        await message.answer_rich(
            rich_message=build_rich_message(
                "برای این دکمه یک عملیات انتخاب کن." if fa else "Choose an action for this button.",
                language,
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
        return

    if (
        action in {"button-title-edit", "button-url-edit"}
        and len(parts) == 4
        and parts[3].isdigit()
    ):
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message,
                language,
                "ویرایش دکمه‌ها در پلن فعلی فعال نیست.",
                "Button editing is not enabled for your plan.",
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("buttons", [])):
            await _send_prompt(
                message, language, "دکمه پیام پیدا نشد.", "Message button not found."
            )
            return
        await state.update_data(studio_draft_id=parts[2], studio_button_index=index)
        if action == "button-title-edit":
            await state.set_state(RichMessageStudioStates.waiting_for_button_title_update)
            await _send_prompt(
                message, language, "عنوان جدید دکمه را بفرست.", "Send the new button label."
            )
        else:
            await state.set_state(RichMessageStudioStates.waiting_for_button_url_update)
            await _send_prompt(
                message, language, "لینک مقصد جدید را بفرست.", "Send the new destination URL."
            )
        return

    if action == "button-style-edit" and len(parts) == 4 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message,
                language,
                "تغییر رنگ دکمه در پلن فعلی فعال نیست.",
                "Button styling is not enabled for your plan.",
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("buttons", [])):
            await _send_prompt(
                message, language, "دکمه پیام پیدا نشد.", "Message button not found."
            )
            return
        await message.answer_rich(
            rich_message=build_rich_message(
                (
                    "رنگ جدید دکمه را انتخاب کن."
                    if language == "fa"
                    else "Choose the new button color."
                ),
                language,
            ),
            reply_markup=_button_style_keyboard(parts[2], language, button_index=index),
        )
        return

    if action == "button-style" and len(parts) == 4:
        if not _feature(user_id, "rich_message_buttons"):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "دکمه‌های پیام در پلن فعلی فعال نیستند.",
                "Message buttons are not enabled for your plan.",
            )
            return
        data = await state.get_data()
        draft_id = data.get("studio_draft_id")
        title = data.get("studio_button_title")
        url = data.get("studio_button_url")
        if (
            not isinstance(draft_id, str)
            or draft_id != parts[2]
            or not isinstance(title, str)
            or not isinstance(url, str)
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "اطلاعات ساخت دکمه ناقص یا منقضی شده است.",
                "Button setup data is missing or expired.",
            )
            return
        try:
            draft = _store().add_button(
                user_id,
                draft_id,
                title,
                url,
                style=_style_value(parts[3]),
                max_buttons=(
                    MAX_OWNER_STUDIO_BUTTONS if is_owner(user_id) else MAX_STUDIO_BUTTONS
                ),
            )
        except (
            TypeError,
            ValueError,
            RichMessageStudioLimitError,
            RichMessageDraftNotFound,
        ) as exc:
            await state.clear()
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await state.clear()
        await _show_draft(message, draft, language, user_id=user_id)
        return

    if action == "button-style-set" and len(parts) == 5 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message,
                language,
                "تغییر رنگ دکمه در پلن فعلی فعال نیست.",
                "Button styling is not enabled for your plan.",
            )
            return
        try:
            draft = _store().update_button(
                user_id,
                parts[2],
                int(parts[3]),
                style=_style_value(parts[4]),
                update_style=True,
            )
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "button-delete" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("buttons", [])):
            await _send_prompt(
                message, language, "دکمه پیام پیدا نشد.", "Message button not found."
            )
            return
        fa = language == "fa"
        confirm = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="بله، حذف شود" if fa else "Yes, delete",
                    callback_data=f"studio:button-delete-confirm:{parts[2]}:{index}",
                    style="danger",
                )],
                [InlineKeyboardButton(
                    text="انصراف" if fa else "Cancel",
                    callback_data=f"studio:open:{parts[2]}",
                    style="primary",
                )],
            ]
        )
        await message.answer_rich(
            rich_message=build_rich_message(
                "این دکمه از پیش‌نویس حذف شود؟" if fa else "Delete this button from the draft?",
                language,
            ),
            reply_markup=confirm,
        )
        return

    if action == "block-move" and len(parts) == 5 and parts[3].isdigit():
        try:
            draft = _store().move_block(user_id, parts[2], int(parts[3]), parts[4])
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "button-move" and len(parts) == 5 and parts[3].isdigit():
        try:
            draft = _store().move_button(user_id, parts[2], int(parts[3]), parts[4])
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "block-edit" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][index]
        required_feature = (
            "rich_message_text"
            if block.get("type") == "paragraph"
            else "rich_message_advanced_blocks"
        )
        if not _feature(user_id, required_feature):
            await _send_prompt(
                message,
                language,
                "این نوع بخش در پلن فعلی فعال نیست.",
                "This block type is not enabled for your plan.",
            )
            return
        if block.get("type") == "divider":
            await _send_prompt(
                message,
                language,
                "جداکننده متن قابل ویرایش ندارد.",
                "A divider has no editable text.",
            )
            return
        await state.clear()
        await state.update_data(studio_draft_id=parts[2], studio_block_index=index)
        await state.set_state(RichMessageStudioStates.waiting_for_block_update)
        await _send_prompt(
            message,
            language,
            "متن جدید این بخش را ارسال کن.",
            "Send the replacement text for this block.",
        )
        return

    if action == "block-delete" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        fa = language == "fa"
        confirm = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="بله، حذف شود" if fa else "Yes, delete",
                    callback_data=f"studio:block-delete-confirm:{parts[2]}:{index}",
                    style="danger",
                )],
                [InlineKeyboardButton(
                    text="انصراف" if fa else "Cancel",
                    callback_data=f"studio:open:{parts[2]}",
                    style="primary",
                )],
            ]
        )
        await message.answer_rich(
            rich_message=build_rich_message(
                "<p>این بخش از پیام حذف شود؟</p>" if fa else "<p>Delete this message block?</p>",
                language,
            ),
            reply_markup=confirm,
        )
        return

    if action == "block-delete-confirm" and len(parts) == 4 and parts[3].isdigit():
        try:
            draft = _store().delete_block(user_id, parts[2], int(parts[3]))
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "add" and len(parts) == 4:
        block_type, draft_id = parts[2], parts[3]
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(
                message, language, "پیش‌نویس در دسترس نیست.", "Draft is not available."
            )
            return
        if block_type == "divider":
            if not _feature(user_id, "rich_message_advanced_blocks"):
                await _send_prompt(
                    message,
                    language,
                    "بلوک‌های پیشرفته در پلن فعلی فعال نیست.",
                    "Advanced blocks are not enabled for your plan.",
                )
                return
            try:
                draft = _store().add_block(user_id, draft_id, {"type": "divider"})
                await _show_draft(message, draft, language, user_id=user_id)
            except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
                await _send_prompt(message, language, str(exc), str(exc))
            return
        if block_type not in {"paragraph", "heading", "quote", "code", "link", "button"}:
            await _send_prompt(message, language, "نوع بلوک معتبر نیست.", "Invalid block type.")
            return
        if block_type == "paragraph" and not _feature(user_id, "rich_message_text"):
            await _send_prompt(
                message,
                language,
                "ساخت متن در پلن فعلی فعال نیست.",
                "Text blocks are not enabled for your plan.",
            )
            return
        if block_type in {"heading", "quote", "code", "link"} and not _feature(
            user_id, "rich_message_advanced_blocks"
        ):
            await _send_prompt(
                message,
                language,
                "این بلوک در پلن فعلی فعال نیست.",
                "This block is not enabled for your plan.",
            )
            return
        if block_type == "button":
            if not _feature(user_id, "rich_message_buttons"):
                await _send_prompt(
                    message,
                    language,
                    "دکمه‌های پیام در پلن فعلی فعال نیستند.",
                    "Message buttons are not enabled for your plan.",
                )
                return
            await state.clear()
            await state.update_data(studio_draft_id=draft_id)
            await state.set_state(RichMessageStudioStates.waiting_for_button_title)
            await _send_prompt(
                message,
                language,
                "عنوان دکمه را ارسال کن (حداکثر ۶۴ نویسه).",
                "Send the button label (up to 64 characters).",
            )
            return
        await state.clear()
        await state.update_data(studio_draft_id=draft_id, studio_block_type=block_type)
        await state.set_state(RichMessageStudioStates.waiting_for_block_text)
        prompts = {
            "paragraph": ("متن پاراگراف را ارسال کن.", "Send the paragraph text."),
            "heading": ("متن تیتر را ارسال کن.", "Send the heading text."),
            "quote": ("متن نقل‌قول را ارسال کن.", "Send the quotation text."),
            "code": ("متن کد را ارسال کن.", "Send the code block text."),
            "link": ("عنوان نمایشی لینک را ارسال کن.", "Send the visible link label."),
        }
        fa_prompt, en_prompt = prompts[block_type]
        await _send_prompt(message, language, fa_prompt, en_prompt)
        if block_type == "link":
            await state.set_state(RichMessageStudioStates.waiting_for_link_label)
        return

    if action == "add" and len(parts) == 3:
        await _send_prompt(
            message,
            language,
            "درخواست ناقص است. دوباره پیش‌نویس را باز کن.",
            "Invalid action. Reopen the draft and try again.",
        )
        return

    if action == "preview" and len(parts) == 3:
        if not _feature(user_id, "rich_message_preview"):
            await _send_prompt(
                message,
                language,
                "پیش‌نمایش در پلن فعلی فعال نیست.",
                "Preview is not enabled for your plan.",
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        if draft is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        if not _draft_entitlements_allow(user_id, draft):
            await _send_prompt(
                message,
                language,
                "امکانات استفاده‌شده در این پیش‌نویس با پلن فعال شما سازگار نیست.",
                "Your active plan does not include every feature used in this draft.",
            )
            return
        try:
            preview_revision = draft.get("revision")
            from bot.features.rich_media_service import send_draft_media

            media_preview = await send_draft_media(
                message.bot,
                message.chat.id,
                user_id,
                draft,
                build_studio_reply_markup(draft),
            )
            if media_preview is None:
                await message.answer_rich(
                    rich_message=build_studio_message(draft),
                    reply_markup=build_studio_reply_markup(draft),
                )
            _store().mark_previewed(
                user_id,
                draft["id"],
                expected_revision=preview_revision,
            )
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "save-template" and len(parts) == 3:
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "ذخیره قالب در پلن فعلی فعال نیست.",
                "Template saving is not enabled for your plan.",
            )
            return
        if _store().get_draft(user_id, parts[2]) is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        await state.clear()
        await state.update_data(studio_draft_id=parts[2])
        await state.set_state(RichMessageStudioStates.waiting_for_template_title)
        await _send_prompt(
            message, language, "نام قالب را ارسال کن.", "Send a name for this template."
        )
        return

    if action == "publish" and len(parts) == 3:
        if not _feature(user_id, "rich_message_basic"):
            await _send_prompt(
                message,
                language,
                "انتشار پیام در پلن فعلی فعال نیست.",
                "Publishing is not enabled for your plan.",
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        if draft is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        if not _draft_entitlements_allow(user_id, draft):
            await _send_prompt(
                message,
                language,
                "پلن فعال شما شامل تمام امکانات این پیام نیست؛ انتشار متوقف شد.",
                (
                    "Your active plan does not include every feature in this message. "
                    "Publishing was stopped."
                ),
            )
            return
        if not _store().has_current_preview(user_id, parts[2]):
            await _send_prompt(
                message,
                language,
                "ابتدا آخرین نسخه پیام را از دکمه پیش‌نمایش بررسی کن؛ بعد می‌توانی منتشر کنی.",
                "Preview the latest revision before publishing it.",
            )
            return
        try:
            build_studio_message(draft)
        except ValueError as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await state.clear()
        await state.update_data(studio_draft_id=parts[2])
        await state.set_state(RichMessageStudioStates.waiting_for_channel)
        await _send_prompt(
            message,
            language,
            (
                "شناسه کانال (مانند @channel یا شناسه عددی -100...) را ارسال کن. "
                "فقط مالک کانال یا مدیر تأییدشده می‌تواند منتشر کند و ربات باید "
                "مجوز ارسال پست داشته باشد."
            ),
            (
                "Send the channel username (such as @channel) or numeric -100... ID. "
                "Only the channel owner or an approved manager can publish, "
                "and the bot must be able to post."
            ),
        )
        return

    if action == "button-delete-confirm" and len(parts) == 4 and parts[3].isdigit():
        try:
            draft = _store().delete_button(user_id, parts[2], int(parts[3]))
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "delete" and len(parts) == 3:
        draft = _store().get_draft(user_id, parts[2])
        if draft is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        fa = language == "fa"
        confirm = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="بله، حذف شود" if fa else "Yes, delete",
                        callback_data=f"studio:delete-confirm:{parts[2]}",
                        style="danger",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="انصراف" if fa else "Cancel",
                        callback_data=f"studio:open:{parts[2]}",
                        style="primary",
                    )
                ],
            ]
        )
        await message.answer_rich(
            rich_message=build_rich_message(
                "<p>این پیش‌نویس حذف شود؟</p>" if fa else "<p>Delete this draft?</p>",
                language,
            ),
            reply_markup=confirm,
        )
        return

    if action == "delete-confirm" and len(parts) == 3:
        deleted = _store().delete_draft(user_id, parts[2])
        if deleted:
            from bot.features.rich_media_service import RichMediaAttachmentStore

            RichMediaAttachmentStore().delete_draft(user_id, parts[2])
            from bot.features.rich_form_service import RichFormAttachmentStore

            RichFormAttachmentStore().delete_draft(user_id, parts[2])
        await message.answer_rich(
            rich_message=build_rich_message(
                (
                    "<p>پیش‌نویس حذف شد.</p>"
                    if deleted and language == "fa"
                    else "<p>Draft deleted.</p>"
                    if deleted
                    else "<p>پیش‌نویس پیدا نشد.</p>"
                    if language == "fa"
                    else "<p>Draft not found.</p>"
                ),
                language,
            ),
            reply_markup=_menu_keyboard(language, user_id),
        )
        return

    if action == "template-use" and len(parts) == 3:
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "قالب‌ها در پلن فعلی فعال نیستند.",
                "Templates are not enabled for your plan.",
            )
            return
        try:
            draft = _store().create_draft_from_template(
                user_id,
                parts[2],
                max_drafts=_limit(user_id, "drafts"),
            )
            await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "template-delete" and len(parts) == 3:
        deleted = _store().delete_template(user_id, parts[2])
        await _send_prompt(
            message,
            language,
            "قالب حذف شد." if deleted else "قالب پیدا نشد.",
            "Template deleted." if deleted else "Template not found.",
        )
        return

    await _send_prompt(
        message,
        language,
        "این عملیات معتبر نیست یا منقضی شده است.",
        "This action is invalid or has expired.",
    )


@router.message(RichMessageStudioStates.waiting_for_title)
async def receive_draft_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    if not (_feature(user_id, "rich_message_basic") and _feature(user_id, "rich_message_text")):
        await _send_prompt(
            message,
            language,
            "این قابلیت در پلن فعلی فعال نیست.",
            "This feature is not enabled for your plan.",
        )
        await state.clear()
        return
    try:
        draft = _store().create_draft(
            user_id,
            message.text,
            language,
            max_drafts=_limit(user_id, "drafts"),
        )
    except (ValueError, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _send_prompt(
        message,
        language,
        "پیش‌نویس ساخته شد. حالا متن نخستین پاراگراف را ارسال کن.",
        "Draft created. Now send the first paragraph.",
    )
    await state.update_data(studio_draft_id=draft["id"], studio_block_type="paragraph")
    await state.set_state(RichMessageStudioStates.waiting_for_block_text)


@router.message(RichMessageStudioStates.waiting_for_title_update)
async def receive_updated_draft_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    if not isinstance(draft_id, str):
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_basic"):
        await _send_prompt(
            message,
            language,
            "این قابلیت در پلن فعلی فعال نیست.",
            "This feature is not enabled for your plan.",
        )
        await state.clear()
        return
    try:
        draft = _store().update_draft_title(user_id, draft_id, message.text)
    except (ValueError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_block_update)
async def receive_updated_block_text(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    block_index = data.get("studio_block_index")
    draft = _store().get_draft(user_id, draft_id) if isinstance(draft_id, str) else None
    if (
        draft is None
        or isinstance(block_index, bool)
        or not isinstance(block_index, int)
        or not 0 <= block_index < len(draft.get("blocks", []))
    ):
        await state.clear()
        await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
        return
    existing = draft["blocks"][block_index]
    required_feature = (
        "rich_message_text"
        if existing.get("type") == "paragraph"
        else "rich_message_advanced_blocks"
    )
    if not _feature(user_id, required_feature):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "این نوع بخش در پلن فعلی فعال نیست.",
            "This block type is not enabled for your plan.",
        )
        return
    try:
        updated = _store().update_block(
            user_id,
            draft_id,
            block_index,
            {
                "type": existing["type"],
                "text": message.text,
                **({"url": existing["url"]} if existing.get("type") == "link" else {}),
            },
        )
    except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, updated, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_block_text)
async def receive_block_text(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    block_type = data.get("studio_block_type")
    if not isinstance(draft_id, str) or block_type not in {"paragraph", "heading", "quote", "code"}:
        await state.clear()
        await _send_prompt(
            message,
            language,
            "وضعیت ویرایش معتبر نیست؛ دوباره /studio را باز کن.",
            "The editor state is invalid. Open /studio again.",
        )
        return
    required_feature = (
        "rich_message_text"
        if block_type == "paragraph"
        else "rich_message_advanced_blocks"
    )
    if not _feature(user_id, required_feature):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "این نوع بخش در پلن فعلی فعال نیست.",
            "This block type is not enabled for your plan.",
        )
        return
    try:
        draft = _store().add_block(user_id, draft_id, {"type": block_type, "text": message.text})
    except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_link_label)
async def receive_link_label(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    label = message.text.strip()
    if not 1 <= len(label) <= 160:
        await _send_prompt(
            message,
            _language(message.from_user.id),
            "عنوان لینک باید ۱ تا ۱۶۰ نویسه باشد.",
            "The link label must contain 1–160 characters.",
        )
        return
    await state.update_data(studio_link_label=label)
    await state.set_state(RichMessageStudioStates.waiting_for_link_url)
    await _send_prompt(
        message,
        _language(message.from_user.id),
        "آدرس کامل لینک را ارسال کن.",
        "Send the full destination URL.",
    )


@router.message(RichMessageStudioStates.waiting_for_link_url)
async def receive_link_url(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    label = data.get("studio_link_label")
    if not isinstance(draft_id, str) or not isinstance(label, str):
        await state.clear()
        await _send_prompt(
            message, language, "اطلاعات لینک ناقص است.", "Link details are incomplete."
        )
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "لینک متنی در پلن فعلی فعال نیست.",
            "Text links are not enabled for your plan.",
        )
        return
    try:
        draft = _store().add_block(
            user_id,
            draft_id,
            {"type": "link", "text": label, "url": message.text},
        )
    except (TypeError, ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_button_title)
async def receive_button_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    title = message.text.strip()
    language = _language(message.from_user.id)
    if not 1 <= len(title) <= 64:
        await _send_prompt(
            message,
            language,
            "عنوان دکمه باید ۱ تا ۶۴ نویسه باشد.",
            "Button title must contain 1–64 characters.",
        )
        return
    await state.update_data(studio_button_title=title)
    await state.set_state(RichMessageStudioStates.waiting_for_button_url)
    await _send_prompt(
        message, language, "لینک مقصد دکمه را ارسال کن.", "Send the button destination URL."
    )


@router.message(RichMessageStudioStates.waiting_for_button_url)
async def receive_button_url(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    title = data.get("studio_button_title")
    if not isinstance(draft_id, str) or not isinstance(title, str):
        await state.clear()
        await _send_prompt(
            message, language, "اطلاعات دکمه ناقص است.", "Button details are incomplete."
        )
        return
    if not _feature(user_id, "rich_message_buttons"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "دکمه‌های پیام در پلن فعلی فعال نیستند.",
            "Message buttons are not enabled for your plan.",
        )
        return
    try:
        from bot.services.rich_message_studio import validate_studio_url

        validate_studio_url(message.text)
    except (TypeError, ValueError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.update_data(studio_button_url=message.text.strip())
    await state.set_state(RichMessageStudioStates.waiting_for_button_style)
    await message.answer_rich(
        rich_message=build_rich_message(
            "رنگ دکمه را انتخاب کن." if language == "fa" else "Choose the button color.",
            language,
        ),
        reply_markup=_button_style_keyboard(draft_id, language),
    )


@router.message(RichMessageStudioStates.waiting_for_button_title_update)
async def receive_updated_button_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    index = data.get("studio_button_index")
    if not isinstance(draft_id, str) or not isinstance(index, int):
        await state.clear()
        await _send_prompt(message, language, "دکمه پیدا نشد.", "Button not found.")
        return
    if not _feature(user_id, "rich_message_buttons"):
        await state.clear()
        await _send_prompt(
            message, language, "ویرایش دکمه‌ها فعال نیست.", "Button editing is not enabled."
        )
        return
    try:
        draft = _store().update_button(user_id, draft_id, index, title=message.text)
    except (ValueError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_button_url_update)
async def receive_updated_button_url(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    index = data.get("studio_button_index")
    if not isinstance(draft_id, str) or not isinstance(index, int):
        await state.clear()
        await _send_prompt(message, language, "دکمه پیدا نشد.", "Button not found.")
        return
    if not _feature(user_id, "rich_message_buttons"):
        await state.clear()
        await _send_prompt(
            message, language, "ویرایش دکمه‌ها فعال نیست.", "Button editing is not enabled."
        )
        return
    try:
        draft = _store().update_button(user_id, draft_id, index, url=message.text)
    except (ValueError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_template_title)
async def receive_template_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    if not isinstance(draft_id, str):
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_templates"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "ذخیره قالب در پلن فعلی فعال نیست.",
            "Template saving is not enabled for your plan.",
        )
        return
    try:
        template = _store().save_template(
            user_id,
            draft_id,
            message.text,
            max_templates=_limit(user_id, "templates"),
        )
    except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _send_prompt(
        message,
        language,
        f"قالب «{html.escape(template['title'])}» ذخیره شد.",
        f"Template “{html.escape(template['title'])}” saved.",
    )


@router.message(RichMessageStudioStates.waiting_for_channel)
async def receive_publish_channel(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    if not isinstance(draft_id, str):
        await state.clear()
        await _send_prompt(
            message, language, "پیش‌نویس انتشار پیدا نشد.", "Publish draft not found."
        )
        return

    channel_ref = message.text.strip()
    valid_username = re.fullmatch(r"@[A-Za-z0-9_]{5,32}", channel_ref)
    valid_numeric_id = re.fullmatch(r"-100[0-9]{5,}", channel_ref)
    if not (valid_username or valid_numeric_id):
        await _send_prompt(
            message,
            language,
            "شناسه معتبر نیست. نام کاربری عمومی مانند @channel یا شناسه عددی -100... را بفرست.",
            "Invalid channel reference. Send a public @username or a numeric -100... channel ID.",
        )
        return

    draft = _store().get_draft(user_id, draft_id)
    if draft is None:
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if (
        not _feature(user_id, "rich_message_preview")
        or not _draft_entitlements_allow(user_id, draft)
        or not _store().has_current_preview(user_id, draft_id)
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            (
                "پلن فعال شما اجازه انتشار آخرین نسخه این پیام را نمی‌دهد؛ "
                "ابتدا دوباره پیش‌نمایش بگیر."
            ),
            "Your active plan does not allow publishing this revision. Preview it again and retry.",
        )
        return

    try:
        chat = await message.bot.get_chat(channel_ref)
        chat_type = getattr(getattr(chat, "type", None), "value", getattr(chat, "type", None))
        if chat_type != "channel" or not isinstance(chat.id, int) or chat.id >= 0:
            raise ChannelAccessDenied("The selected chat is not a Telegram channel.")
        await ChannelAccessService().verify_and_authorize(message.bot, chat.id, user_id)
        bot_info = await message.bot.get_me()
        bot_member = await message.bot.get_chat_member(chat_id=chat.id, user_id=bot_info.id)
        bot_status = getattr(bot_member.status, "value", bot_member.status)
        can_post = bot_status == "creator" or (
            bot_status == "administrator"
            and bool(getattr(bot_member, "can_post_messages", False))
        )
        if not can_post:
            raise ChannelAccessDenied(
                "The bot must be a channel administrator with permission to post messages."
            )

        # Telegram permission checks involve network calls. Re-read the draft after
        # those checks so a concurrent edit cannot publish an unpreviewed revision.
        latest_draft = _store().get_draft(user_id, draft_id)
        if (
            latest_draft is None
            or not _feature(user_id, "rich_message_preview")
            or not _draft_entitlements_allow(user_id, latest_draft)
            or not _store().has_current_preview(user_id, draft_id)
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                (
                    "پیش‌نویس یا مجوزهای آن تغییر کرده است. دوباره پیش‌نمایش بگیر "
                    "و انتشار را از نو شروع کن."
                ),
                (
                    "The draft or its entitlements changed. Preview the latest revision "
                    "and restart publishing."
                ),
            )
            return

        draft = latest_draft
        from bot.features.rich_form_service import (
            prepare_form_publication,
            rollback_form_publication,
        )
        from bot.features.rich_media_service import send_draft_media

        publication_markup, form_activation = prepare_form_publication(
            user_id,
            draft_id,
            bot_info.username or "",
            build_studio_reply_markup(draft),
        )
        try:
            sent = await send_draft_media(
                message.bot,
                chat.id,
                user_id,
                draft,
                publication_markup,
            )
            if sent is None:
                sent = await message.bot.send_rich_message(
                    chat_id=chat.id,
                    rich_message=build_studio_message(draft),
                    reply_markup=publication_markup,
                )
        except Exception:
            try:
                rollback_form_publication(user_id, form_activation)
            except Exception:
                logger.exception("Unable to roll back form activation after publish failure.")
            raise
        # DISCUSSION_COMMENTS_STAGE07: persist the published post ID.
        from bot.features.discussion_service import DiscussionStore

        try:
            published_buttons = [
                {
                    "text": button.text,
                    "url": button.url,
                    "style": button.style,
                }
                for row in getattr(publication_markup, "inline_keyboard", [])
                for button in row
                if isinstance(getattr(button, "url", None), str)
            ]
            DiscussionStore().register_managed_post(
                channel_id=chat.id,
                post_message_id=sent.message_id,
                owner_id=user_id,
                buttons=published_buttons,
            )
            from bot.features.discussion_handlers import attach_comments_if_ready

            await attach_comments_if_ready(message.bot, chat.id, sent.message_id, user_id)
        except Exception:
            logger.exception("Unable to register comments metadata for the published post.")

    except ChannelAccessDenied as exc:
        await _send_prompt(
            message,
            language,
            f"دسترسی کانال تأیید نشد: {html.escape(str(exc))}",
            f"Channel access was denied: {html.escape(str(exc))}",
        )
        return
    except (TelegramAPIError, ValueError, TypeError) as exc:
        logger.warning("Rich Message Studio publish failed: %s", type(exc).__name__)
        await _send_prompt(
            message,
            language,
            "انتشار انجام نشد. شناسه کانال و دسترسی ادمین ربات را بررسی کن و دوباره بفرست.",
            (
                "Publishing failed. Check the channel reference and the bot's "
                "administrator permissions, then try again."
            ),
        )
        return
    except Exception:
        logger.exception("Unexpected Rich Message Studio publish error.")
        await _send_prompt(
            message,
            language,
            "خطای غیرمنتظره در انتشار رخ داد.",
            "An unexpected error occurred while publishing.",
        )
        return

    try:
        _store().mark_published(
            user_id,
            draft_id,
            chat_id=chat.id,
            message_id=sent.message_id,
        )
    except Exception:
        logger.exception("Message was published but publication history could not be saved.")
    await state.clear()
    await _send_prompt(
        message,
        language,
        "پیام با موفقیت در کانال منتشر شد. پیش‌نویس برای استفاده مجدد ذخیره می‌ماند.",
        "Message published successfully. The draft remains available for reuse.",
    )

# DISCUSSION_COMMENTS_STAGE07
