from __future__ import annotations

import html
import io
import logging
import re
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.services.channel_ownership import (
    ChannelAccessDenied,
    ChannelAccessService,
    ChannelOwnershipStore,
)
from bot.services.language_service import LanguageService
from bot.services.plan_service import get_feature_limit, has_feature
from bot.services.rich_message_service import build_rich_message
from bot.services.rich_message_studio import (
    MAX_OWNER_STUDIO_BUTTONS,
    MAX_TEMPLATE_EXPORT_BYTES,
    TEMPLATE_CATEGORIES,
    RichMessageDraftNotFound,
    RichMessageStudioError,
    RichMessageStudioLimitError,
    RichMessageStudioStore,
    build_studio_message,
    build_studio_reply_markup,
    parse_studio_list_text,
    parse_studio_table_text,
    validate_studio_button,
    validate_studio_math_expression,
    validate_studio_run,
)
from bot.services.rich_message_visual_catalog import (
    build_visual_elements_keyboard,
    build_visual_samples_keyboard,
    get_visual_sample,
)

router = Router()
logger = logging.getLogger(__name__)
LIST_PAGE_SIZE = 10
BLOCK_PAGE_SIZE = 10
TEXT_RUN_PAGE_SIZE = 10
PUBLISH_CHANNEL_PAGE_SIZE = 8
TEMPLATE_CATEGORY_LABELS = {
    "general": ("عمومی", "General"),
    "announce": ("اطلاعیه", "Announcement"),
    "marketing": ("بازاریابی", "Marketing"),
    "product": ("محصولات", "Products"),
    "education": ("آموزشی", "Education"),
    "support": ("پشتیبانی", "Support"),
    "news": ("اخبار", "News"),
    "other": ("سایر", "Other"),
}
TEMPLATE_FILTER_ACTIONS = {
    "templates-page",
    "tsearch",
    "tclear",
    "tfav",
    "tcatopen",
    "tcat",
    "tfilter",
    "tfavfilter",
    "tsort",
    "template-rename",
    "template-duplicate",
    "template-delete",
    "template-delete-yes",
    "template-export",
    "template-import",
}


class RichMessageStudioStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_template_search = State()
    waiting_for_block_text = State()
    waiting_for_details_summary = State()
    waiting_for_details_body = State()
    choosing_details_open = State()
    choosing_quote_style = State()
    waiting_for_quote_credit = State()
    waiting_for_quote_credit_update = State()
    waiting_for_link_label = State()
    waiting_for_link_url = State()
    waiting_for_button_title = State()
    waiting_for_button_url = State()
    waiting_for_button_style = State()
    waiting_for_button_title_update = State()
    waiting_for_button_url_update = State()
    waiting_for_template_title = State()
    waiting_for_template_rename = State()
    waiting_for_template_duplicate_title = State()
    waiting_for_template_import_file = State()
    waiting_for_title_update = State()
    waiting_for_block_update = State()
    waiting_for_list_content = State()
    waiting_for_table_content = State()
    waiting_for_table_cell_text = State()
    waiting_for_table_caption = State()
    waiting_for_math_expression = State()
    choosing_heading_size = State()
    choosing_text_styles = State()
    waiting_for_formatted_run_text = State()
    waiting_for_formatted_run_url = State()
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


def _studio_button_limit(user_id: int) -> int:
    """Resolve the active Q Diamond button quota, capped by the studio hard limit."""
    limit = _limit(user_id, "buttons_per_message")
    if limit is None:
        return MAX_OWNER_STUDIO_BUTTONS
    return min(limit, MAX_OWNER_STUDIO_BUTTONS)


def _store() -> RichMessageStudioStore:
    return RichMessageStudioStore()


def _text_run_feature_allowed(
    user_id: int,
    block: dict[str, Any],
    run: dict[str, Any] | None = None,
) -> bool:
    block_type = block.get("type")
    required_feature = (
        "rich_message_text" if block_type == "paragraph"
        else "rich_message_advanced_blocks"
    )
    if block_type not in {"paragraph", "heading", "footer"} or not _feature(
        user_id, required_feature
    ):
        return False
    return not (isinstance(run, dict) and "url" in run) or _feature(
        user_id, "rich_message_advanced_blocks"
    )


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
        elif block_type in {
            "heading",
            "quote",
            "code",
            "footer",
            "divider",
            "link",
            "list",
            "details",
            "table",
            "math",
        }:
            if not _feature(user_id, "rich_message_advanced_blocks"):
                return False
        else:
            return False
        runs = block.get("runs", [])
        if isinstance(runs, list) and any(
            isinstance(run, dict) and "url" in run for run in runs
        ) and not _feature(user_id, "rich_message_advanced_blocks"):
            return False
    buttons = draft.get("buttons", [])
    if not isinstance(buttons, list):
        return False
    if not buttons:
        return True
    if not _feature(user_id, "rich_message_buttons"):
        return False
    return len(buttons) <= _studio_button_limit(user_id)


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
    rows.insert(
        0,
        [
            InlineKeyboardButton(
                text="🧩 افزودن از نمونه‌های آماده" if fa else "🧩 Choose a visual example",
                callback_data=f"studio:visual:{draft_id}",
                style="success",
            )
        ],
    )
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
                        text="📋 فهرست و چک‌لیست" if fa else "📋 Lists & checklists",
                        callback_data=f"studio:add:list:{draft_id}",
                        style="primary",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="▸ جزئیات بازشونده" if fa else "▸ Details / Summary",
                        callback_data=f"studio:add:details:{draft_id}",
                        style="primary",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="▦ جدول پیشرفته" if fa else "▦ Advanced table",
                        callback_data=f"studio:add:table:{draft_id}",
                        style="primary",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="▤ پاورقی" if fa else "▤ Footer",
                        callback_data=f"studio:add:footer:{draft_id}",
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
                    text="🔘 افزودن دکمه" if fa else "🔘 Add button",
                    callback_data=f"studio:add:button:{draft_id}",
                    style="primary",
                )
            ]
        )
    blocks = draft.get("blocks", [])
    if isinstance(blocks, list) and blocks:
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"🧱 مدیریت بلوک‌ها ({len(blocks)})"
                        if fa
                        else f"🧱 Manage message blocks ({len(blocks)})"
                    )[:64],
                    callback_data=f"studio:block-list:{draft_id}:0",
                    style="success",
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


def _block_summary(block: dict[str, Any], language: str) -> str:
    """Return a short, plain-text label for a block-management row."""
    fa = language == "fa"
    type_labels = {
        "paragraph": ("پاراگراف", "Paragraph"),
        "heading": ("تیتر", "Heading"),
        "quote": ("نقل‌قول", "Quote"),
        "code": ("کد", "Code"),
        "footer": ("پاورقی", "Footer"),
        "divider": ("جداکننده", "Divider"),
        "link": ("لینک", "Link"),
        "list": ("فهرست", "List"),
        "details": ("جزئیات بازشونده", "Details"),
        "table": ("جدول", "Table"),
        "math": ("فرمول ریاضی", "Math formula"),
    }
    block_type = str(block.get("type", "block"))
    type_label = type_labels.get(block_type, ("بخش", "Block"))[0 if fa else 1]
    if block_type == "details":
        raw_text = block.get("summary", "")
    elif block_type == "math":
        raw_text = block.get("expression", "")
    elif block_type == "table":
        raw_text = block.get("caption", "")
    else:
        raw_text = block.get("text", "")
    if block_type == "list":
        item_count = len(block.get("items", []))
        raw_text = f"{item_count} items" if language != "fa" else f"{item_count} مورد"
    if block_type == "table":
        row_count = len(block.get("rows", []))
        column_count = int(block.get("columns", 0) or 0)
        raw_text = (
            f"{row_count}×{column_count}"
            if language == "fa" else f"{row_count}x{column_count}"
        )
    if not raw_text and isinstance(block.get("runs"), list):
        raw_text = " ".join(
            str(run.get("text", ""))
            for run in block["runs"]
            if isinstance(run, dict)
        )
    compact = " ".join(str(raw_text).split())
    if block_type == "heading" and block.get("level"):
        type_label = f"{type_label} H{block['level']}"
    if block_type == "math":
        mode_label = (
            ("درون‌خطی" if fa else "Inline")
            if block.get("math_mode") == "inline"
            else ("بلوک" if fa else "Block")
        )
        type_label = f"{type_label} · {mode_label}"
    if block_type == "quote":
        quote_style_labels = {
            "standard": ("استاندارد", "Standard"),
            "expandable": ("بازشونده", "Expandable"),
            "pullquote": ("برجسته", "Pull quote"),
        }
        style_label = quote_style_labels.get(
            block.get("quote_style", "standard"), ("استاندارد", "Standard")
        )[0 if fa else 1]
        type_label = f"{type_label} · {style_label}"
    if not compact:
        return type_label
    return f"{type_label} · {compact[:30]}"


def _preview_review_report(draft: dict[str, Any], language: str) -> str:
    """Build a safe, ordered review summary for the rendered draft preview."""
    fa = language == "fa"
    blocks = draft.get("blocks", [])
    if not isinstance(blocks, list):
        blocks = []
    buttons = draft.get("buttons", [])
    if not isinstance(buttons, list):
        buttons = []

    inline_links = 0
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "link" and isinstance(block.get("url"), str):
            inline_links += 1
        runs = block.get("runs", [])
        if isinstance(runs, list):
            inline_links += sum(
                1 for run in runs
                if isinstance(run, dict) and isinstance(run.get("url"), str)
            )

    title = html.escape(str(draft.get("title", "Untitled")))
    revision = draft.get("revision", 0)
    if isinstance(revision, bool) or not isinstance(revision, int):
        revision = 0
    if fa:
        lines = [
            "<h2>گزارش بازبینی پیش‌نمایش</h2>",
            f"<p><b>پیش‌نویس:</b> {title}</p>",
            (
                f"<p>بلوک‌ها: {len(blocks)} · لینک‌های داخل متن: {inline_links} "
                f"· دکمه‌ها: {len(buttons)} · نسخه: {revision}</p>"
            ),
            "<p><b>ترتیب پیام:</b></p>",
        ]
        more_label = "بلوک دیگر"
    else:
        lines = [
            "<h2>Preview review</h2>",
            f"<p><b>Draft:</b> {title}</p>",
            (
                f"<p>Blocks: {len(blocks)} · Inline links: {inline_links} "
                f"· Buttons: {len(buttons)} · Revision: {revision}</p>"
            ),
            "<p><b>Message order:</b></p>",
        ]
        more_label = "more block(s)"

    visible_blocks = blocks[:12]
    for index, block in enumerate(visible_blocks, start=1):
        if not isinstance(block, dict):
            summary = "بلوک نامعتبر" if fa else "Invalid block"
        else:
            summary = _block_summary(block, language)
        lines.append(f"<p><b>{index:02d}.</b> {html.escape(summary)}</p>")
    remaining = len(blocks) - len(visible_blocks)
    if remaining > 0:
        lines.append(
            f"<p>… {remaining} {more_label}</p>"
        )
    lines.append(
        "<p>پیش‌نمایش بالا را بررسی کن؛ برای اصلاح برگرد یا ادامه انتشار را انتخاب کن.</p>"
        if fa
        else "<p>Review the preview above, then return to edit or continue to publishing.</p>"
    )
    return "".join(lines)


def _preview_review_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    """Offer direct navigation from the review report without changing the draft."""
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ بازگشت به ویرایش" if fa else "✏️ Back to editing",
                    callback_data=f"studio:open:{draft_id}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="🚀 ادامه انتشار" if fa else "🚀 Continue to publish",
                    callback_data=f"studio:publish:{draft_id}",
                    style="success",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🧱 مدیریت بلوک‌ها" if fa else "🧱 Manage blocks",
                    callback_data=f"studio:block-list:{draft_id}:0",
                    style="primary",
                )
            ],
        ]
    )


def _valid_publish_channels(channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return unique, well-formed negative Telegram channel IDs for a picker."""
    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in channels:
        if not isinstance(item, dict):
            continue
        chat_id = item.get("chat_id")
        if (
            isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or chat_id >= 0
            or chat_id in seen
        ):
            continue
        seen.add(chat_id)
        title = item.get("title")
        username = item.get("username")
        result.append(
            {
                "chat_id": chat_id,
                "title": str(title).strip()[:255] if title else str(chat_id),
                "username": str(username).strip().lstrip("@")[:32] if username else "",
            }
        )
    return result


def _publish_channel_keyboard(
    draft_id: str,
    channels: list[dict[str, Any]],
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    """Build a paginated destination picker from Q Diamond registrations only."""
    fa = language == "fa"
    valid_channels = _valid_publish_channels(channels)
    page_count = max(
        1,
        (len(valid_channels) + PUBLISH_CHANNEL_PAGE_SIZE - 1) // PUBLISH_CHANNEL_PAGE_SIZE,
    )
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * PUBLISH_CHANNEL_PAGE_SIZE
    visible = valid_channels[start : start + PUBLISH_CHANNEL_PAGE_SIZE]
    rows: list[list[InlineKeyboardButton]] = []

    for channel in visible:
        title = channel["title"]
        username = channel["username"]
        label = (
            f"{title} · @{username}"
            if username and username.casefold() not in title.casefold()
            else title
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="📢 " + label[:58],
                    callback_data=f"studio:pub:{draft_id}:{channel['chat_id']}",
                )
            ]
        )

    if page_count > 1:
        navigation: list[InlineKeyboardButton] = []
        if selected_page > 0:
            navigation.append(
                InlineKeyboardButton(
                    text="⬅️ قبلی" if fa else "⬅️ Previous",
                    callback_data=f"studio:pubpage:{draft_id}:{selected_page - 1}",
                )
            )
        if selected_page + 1 < page_count:
            navigation.append(
                InlineKeyboardButton(
                    text="بعدی ➡️" if fa else "Next ➡️",
                    callback_data=f"studio:pubpage:{draft_id}:{selected_page + 1}",
                )
            )
        if navigation:
            rows.append(navigation)

    rows.append(
        [
            InlineKeyboardButton(
                text="💎 مدیریت کانال‌ها" if fa else "💎 Manage channels",
                callback_data="channels:list",
            ),
            InlineKeyboardButton(
                text="↩️ بازگشت" if fa else "↩️ Back",
                callback_data=f"studio:open:{draft_id}",
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _publish_confirmation_keyboard(
    draft_id: str,
    chat_id: int,
    language: str,
) -> InlineKeyboardMarkup:
    """Require a second explicit action before sending a message to a channel."""
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚀 انتشار در این کانال" if fa else "🚀 Publish to this channel",
                    callback_data=f"studio:pc:{draft_id}:{chat_id}",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ انتخاب کانال دیگر" if fa else "⬅️ Choose another channel",
                    callback_data=f"studio:pb:{draft_id}",
                ),
                InlineKeyboardButton(
                    text="✏️ بازگشت به پیام" if fa else "✏️ Back to draft",
                    callback_data=f"studio:open:{draft_id}",
                ),
            ],
        ]
    )


async def _show_publish_channel_picker(
    message: Message,
    draft_id: str,
    user_id: int,
    language: str,
    *,
    page: int = 0,
    edit: bool = False,
) -> None:
    """Show only Q Diamond-registered channels the user owns or manages."""
    channels = _valid_publish_channels(ChannelOwnershipStore().list_for_user(user_id))
    keyboard = _publish_channel_keyboard(draft_id, channels, language, page=page)
    if channels:
        text = (
            "کانال مقصد انتشار را انتخاب کن. مجوزهای تلگرام پیش از انتشار دوباره بررسی می‌شوند."
            if language == "fa"
            else (
                "Choose a publishing destination. Telegram permissions are rechecked "
                "before publishing."
            )
        )
    else:
        text = (
            "هنوز کانالی در Q Diamond ثبت نکرده‌ای. ابتدا از بخش مدیریت کانال‌ها، کانالت را ثبت کن."
            if language == "fa"
            else (
                "You have no registered Q Diamond channels yet. Register a channel in "
                "Q Diamond > My Channels first."
            )
        )
    if edit:
        try:
            await message.edit_text(text, reply_markup=keyboard)
            return
        except TelegramAPIError:
            logger.debug("Publish destination picker could not be edited; sending a new message.")
    await message.answer(text, reply_markup=keyboard)


def _block_list_keyboard(
    draft: dict[str, Any],
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    """Build a paginated, ordered navigator for a draft's message blocks."""
    fa = language == "fa"
    draft_id = str(draft["id"])
    blocks = draft.get("blocks", [])
    if not isinstance(blocks, list):
        blocks = []
    page_count = max(1, (len(blocks) + BLOCK_PAGE_SIZE - 1) // BLOCK_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * BLOCK_PAGE_SIZE
    rows: list[list[InlineKeyboardButton]] = []
    for index, block in enumerate(blocks[start : start + BLOCK_PAGE_SIZE], start=start):
        if not isinstance(block, dict):
            continue
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{index + 1}. {_block_summary(block, language)}"[:64],
                    callback_data=f"studio:block-manage:{draft_id}:{index}:{selected_page}",
                    style="primary",
                )
            ]
        )

    navigation: list[InlineKeyboardButton] = []
    if selected_page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ قبلی" if fa else "⬅️ Previous",
                callback_data=f"studio:block-list:{draft_id}:{selected_page - 1}",
                style="primary",
            )
        )
    navigation.append(
        InlineKeyboardButton(
            text=f"{selected_page + 1}/{page_count}",
            callback_data=f"studio:block-list:{draft_id}:{selected_page}",
            style="primary",
        )
    )
    if selected_page + 1 < page_count:
        navigation.append(
            InlineKeyboardButton(
                text="بعدی ➡️" if fa else "Next ➡️",
                callback_data=f"studio:block-list:{draft_id}:{selected_page + 1}",
                style="primary",
            )
        )
    if page_count > 1:
        rows.append(navigation)
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به پیش‌نویس" if fa else "⬅️ Back to draft",
                callback_data=f"studio:open:{draft_id}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_block_list(
    message: Message,
    draft: dict[str, Any],
    language: str,
    *,
    page: int = 0,
) -> None:
    """Show the ordered block navigator, retaining its page after reordering."""
    blocks = draft.get("blocks", [])
    count = len(blocks) if isinstance(blocks, list) else 0
    page_count = max(1, (count + BLOCK_PAGE_SIZE - 1) // BLOCK_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    fa = language == "fa"
    body = (
        f"<h2>مدیریت بلوک‌های پیام</h2><p>ترتیب بلوک‌ها از بالا به پایین است. "
        f"برای مدیریت هر بلوک، آن را انتخاب کن.</p><p>تعداد: {count} · صفحه "
        f"{selected_page + 1} از {page_count}</p>"
        if fa
        else f"<h2>Message block order</h2><p>Blocks are arranged from top to bottom. "
        f"Select a block to edit, move, or delete it.</p><p>Total: {count} · Page "
        f"{selected_page + 1} of {page_count}</p>"
    )
    rich_message = build_rich_message(body, language)
    keyboard = _block_list_keyboard(draft, language, page=selected_page)
    try:
        await message.edit_text(rich_message=rich_message, reply_markup=keyboard)
    except TelegramAPIError:
        await message.answer_rich(rich_message=rich_message, reply_markup=keyboard)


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


def _template_category_label(category: str, language: str) -> str:
    labels = TEMPLATE_CATEGORY_LABELS.get(category, TEMPLATE_CATEGORY_LABELS["general"])
    return labels[0 if language == "fa" else 1]


def _template_list_keyboard(
    templates: list[dict[str, Any]],
    language: str,
    *,
    page: int = 0,
    category_filter: str = "all",
    favorites_only: bool = False,
    sort: str = "newest",
    search_active: bool = False,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    page_count = max(1, (len(templates) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * LIST_PAGE_SIZE
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="🔎 جست‌وجو" if fa else "🔎 Search",
                callback_data="studio:tsearch",
                style="primary",
            ),
            InlineKeyboardButton(
                text="✖ پاک‌کردن جست‌وجو" if fa else "✖ Clear search",
                callback_data="studio:tclear",
                style="danger",
            ) if search_active else InlineKeyboardButton(
                text="⭐ فقط علاقه‌مندی‌ها" if fa else "⭐ Favorites only",
                callback_data="studio:tfavfilter",
                style="success" if favorites_only else "primary",
            ),
        ],
    ]
    if search_active:
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        ("⭐ علاقه‌مندی‌ها: روشن" if favorites_only else "⭐ علاقه‌مندی‌ها: خاموش")
                        if fa
                        else ("⭐ Favorites: on" if favorites_only else "⭐ Favorites: off")
                    ),
                    callback_data="studio:tfavfilter",
                    style="success" if favorites_only else "primary",
                )
            ]
        )

    sort_labels = {
        "newest": ("جدیدترین", "Newest"),
        "oldest": ("قدیمی‌ترین", "Oldest"),
        "name": ("نام", "Name"),
    }
    rows.append(
        [
            InlineKeyboardButton(
                text=(
                    ("↕ مرتب‌سازی: " if fa else "↕ Sort: ")
                    + sort_labels.get(sort, sort_labels["newest"])[0 if fa else 1]
                ),
                callback_data="studio:tsort",
                style="primary",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="📥 واردکردن قالب از فایل JSON" if fa else "📥 Import template from JSON",
                callback_data="studio:template-import",
                style="success",
            )
        ]
    )

    filter_categories = [("all", ("همه دسته‌ها", "All categories"))] + [
        (key, labels) for key, labels in TEMPLATE_CATEGORY_LABELS.items()
    ]
    for offset in range(0, len(filter_categories), 3):
        row: list[InlineKeyboardButton] = []
        for key, labels in filter_categories[offset : offset + 3]:
            row.append(
                InlineKeyboardButton(
                    text=("• " if category_filter == key else "") + labels[0 if fa else 1],
                    callback_data=f"studio:tfilter:{key}",
                    style="success" if category_filter == key else "primary",
                )
            )
        rows.append(row)

    for template in templates[start : start + LIST_PAGE_SIZE]:
        template_id = str(template["id"])
        title = str(template.get("title", "Untitled"))[:28]
        favorite = template.get("favorite") is True
        category = str(template.get("category", "general"))
        category_label = _template_category_label(category, language)
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📚 {title}",
                    callback_data=f"studio:template-use:{template_id}",
                    style="success",
                ),
                InlineKeyboardButton(
                    text="⭐" if favorite else "☆",
                    callback_data=f"studio:tfav:{template_id}",
                    style="success" if favorite else "primary",
                ),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=(
                        f"🏷 دسته: {category_label}"
                        if fa
                        else f"🏷 Category: {category_label}"
                    ),
                    callback_data=f"studio:tcatopen:{template_id}",
                    style="primary",
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="📤 خروجی JSON" if fa else "📤 Export JSON",
                    callback_data=f"studio:template-export:{template_id}",
                    style="primary",
                )
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="✏️ تغییر نام" if fa else "✏️ Rename",
                    callback_data=f"studio:template-rename:{template_id}:{selected_page}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="📑 کپی" if fa else "📑 Duplicate",
                    callback_data=f"studio:template-duplicate:{template_id}:{selected_page}",
                    style="success",
                ),
                InlineKeyboardButton(
                    text="🗑 حذف" if fa else "🗑 Delete",
                    callback_data=f"studio:template-delete:{template_id}:{selected_page}",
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


def _template_category_keyboard(
    template_id: str,
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    entries = list(TEMPLATE_CATEGORY_LABELS.items())
    for offset in range(0, len(entries), 2):
        rows.append(
            [
                InlineKeyboardButton(
                    text=labels[0 if fa else 1],
                    callback_data=f"studio:tcat:{template_id}:{key}",
                    style="primary",
                )
                for key, labels in entries[offset : offset + 2]
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 بازگشت" if fa else "🔙 Back",
                callback_data=f"studio:templates-page:{max(0, page)}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _template_delete_confirmation_keyboard(
    template_id: str,
    page: int,
    language: str,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="بله، حذف شود" if fa else "Yes, delete",
                    callback_data=f"studio:template-delete-yes:{template_id}:{page}",
                    style="danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="انصراف" if fa else "Cancel",
                    callback_data=f"studio:templates-page:{page}",
                    style="primary",
                )
            ],
        ]
    )


async def _show_templates_page(
    message: Message,
    user_id: int,
    language: str,
    *,
    page: int = 0,
    edit: bool = False,
    notice: str | None = None,
    state: FSMContext | None = None,
) -> None:
    state_data = await state.get_data() if state is not None else {}
    query = state_data.get("studio_template_search", "")
    if not isinstance(query, str):
        query = ""
    category_filter = state_data.get("studio_template_category_filter", "all")
    if category_filter != "all" and category_filter not in TEMPLATE_CATEGORIES:
        category_filter = "all"
    favorites_only = state_data.get("studio_template_favorites_only", False) is True
    sort = state_data.get("studio_template_sort", "newest")
    if sort not in {"newest", "oldest", "name"}:
        sort = "newest"

    templates = _store().list_templates(
        user_id,
        query=query or None,
        category=category_filter if category_filter != "all" else None,
        favorites_only=favorites_only,
        sort=sort,
    )
    page_count = max(1, (len(templates) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    if state is not None:
        await state.update_data(studio_template_page=selected_page)

    fa = language == "fa"
    title = "قالب‌های من" if fa else "My templates"
    notice_html = f"<p><b>{html.escape(notice)}</b></p>" if notice else ""
    if not templates:
        empty_text = (
            "<p>قالبی با این فیلترها پیدا نشد.</p>" if fa
            else "<p>No templates match these filters.</p>"
        ) if query or category_filter != "all" or favorites_only else (
            "<p>هنوز قالبی ذخیره نکرده‌ای.</p>" if fa
            else "<p>You have not saved any templates yet.</p>"
        )
        heading = _list_page_heading(language, title, 0, 1)
    else:
        heading = _list_page_heading(language, title, selected_page, page_count)
        heading += (
            f"<p>تعداد نتیجه: {len(templates)}</p>" if fa
            else f"<p>Results: {len(templates)}</p>"
        )
    filter_lines: list[str] = []
    if query:
        filter_lines.append(
            ("جست‌وجو: " if fa else "Search: ") + html.escape(query)
        )
    if category_filter != "all":
        filter_lines.append(
            ("دسته: " if fa else "Category: ")
            + html.escape(_template_category_label(category_filter, language))
        )
    if favorites_only:
        filter_lines.append("فقط علاقه‌مندی‌ها" if fa else "Favorites only")
    if filter_lines:
        heading += f"<p>{' · '.join(filter_lines)}</p>"
    body = notice_html + heading + (empty_text if not templates else "")
    rich_message = build_rich_message(body, language)
    keyboard = _template_list_keyboard(
        templates,
        language,
        page=selected_page,
        category_filter=category_filter,
        favorites_only=favorites_only,
        sort=sort,
        search_active=bool(query),
    )
    if edit:
        try:
            await message.edit_text(rich_message=rich_message, reply_markup=keyboard)
            return
        except TelegramAPIError:
            pass
    await message.answer_rich(rich_message=rich_message, reply_markup=keyboard)


def _list_page_heading(language: str, title: str, page: int, page_count: int) -> str:
    if language == "fa":
        return f"<h2>{html.escape(title)}</h2><p>صفحه {page + 1} از {page_count}</p>"
    return f"<h2>{html.escape(title)}</h2><p>Page {page + 1} of {page_count}</p>"


def _button_type_keyboard(
    draft_id: str,
    language: str,
    *,
    button_index: int | None = None,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    choices = (
        ("url", "🔗 لینک URL" if fa else "🔗 URL link"),
        ("callback", "⚙️ داده Callback" if fa else "⚙️ Callback data"),
        ("login_url", "🔐 ورود تلگرام" if fa else "🔐 Telegram Login URL"),
        ("inline_query", "🔎 جست‌وجوی Inline" if fa else "🔎 Inline query"),
        ("copy_text", "📋 کپی متن" if fa else "📋 Copy text"),
    )
    rows = []
    for kind, label in choices:
        callback_data = (
            f"studio:bts:{draft_id}:{button_index}:{kind}"
            if button_index is not None
            else f"studio:bta:{draft_id}:{kind}"
        )
        rows.append([
            InlineKeyboardButton(text=label, callback_data=callback_data, style="primary")
        ])
    rows.append([
        InlineKeyboardButton(
            text="انصراف" if fa else "Cancel",
            callback_data=f"studio:open:{draft_id}",
            style="danger",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _button_style_keyboard(
    draft_id: str,
    language: str,
    *,
    button_index: int | None = None,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    styles = (
        ("link", "🔗 لینک / پیش‌فرض" if fa else "🔗 Link / Default"),
        ("primary", "🔵 آبی" if fa else "🔵 Blue"),
        ("success", "🟢 سبز" if fa else "🟢 Green"),
        ("danger", "🔴 قرمز" if fa else "🔴 Red"),
    )
    rows = []
    for key, label in styles:
        callback_data = (
            f"studio:bs:{draft_id}:{button_index}:{key}"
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


def _button_payload_prompt(button_type: str, language: str) -> str:
    fa = language == "fa"
    prompts = {
        "url": (
            "لینک مقصد (HTTP، HTTPS یا Telegram) را ارسال کن."
            if fa else "Send the destination URL (HTTP, HTTPS or Telegram)."
        ),
        "callback": (
            "Callback Data را ارسال کن (۱ تا ۶۴ بایت UTF-8). "
            "برای اجرای عمل، این مقدار باید در Handler ربات مدیریت شود."
            if fa else "Send callback data (1–64 UTF-8 bytes). "
            "A matching bot handler must process this value."
        ),
        "login_url": (
            "آدرس HTTPS ورود را ارسال کن. دامنه باید به ربات متصل شده باشد."
            if fa else "Send the HTTPS login URL. Its domain must be linked to the bot."
        ),
        "inline_query": (
            "عبارت جست‌وجوی Inline را ارسال کن. Inline Mode باید در BotFather فعال باشد."
            if fa else "Send the inline query. Inline Mode must be enabled in BotFather."
        ),
        "copy_text": (
            "متنی را ارسال کن که با فشردن دکمه کپی شود (حداکثر ۲۵۶ نویسه)."
            if fa else "Send the text to copy when pressed (up to 256 characters)."
        ),
    }
    return prompts[button_type]


def _style_value(style_key: str) -> str | None:
    styles: dict[str, str | None] = {
        "link": None,
        "default": None,
        "primary": "primary",
        "success": "success",
        "danger": "danger",
    }
    if style_key not in styles:
        raise ValueError("Unsupported button style.")
    return styles[style_key]


def _list_type_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    choices = (
        ("bullet", "• فهرست نشانه‌دار" if fa else "• Bulleted list"),
        ("ordered-1", "1. شماره‌دار" if fa else "1. Numbered"),
        ("ordered-a", "a. حروفی کوچک" if fa else "a. Lowercase letters"),
        ("ordered-A", "A. حروفی بزرگ" if fa else "A. Uppercase letters"),
        ("ordered-i", "i. رومی کوچک" if fa else "i. Lowercase Roman"),
        ("ordered-I", "I. رومی بزرگ" if fa else "I. Uppercase Roman"),
        ("checklist", "☑️ چک‌لیست" if fa else "☑️ Checklist"),
    )
    rows = [
        [InlineKeyboardButton(
            text=label,
            callback_data=f"studio:list-type:{draft_id}:{value}",
            style="primary",
        )]
        for value, label in choices
    ]
    rows.append([InlineKeyboardButton(
        text="انصراف" if fa else "Cancel",
        callback_data=f"studio:open:{draft_id}",
        style="danger",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


TEXT_STYLE_OPTIONS = (
    ("bold", "b", "پررنگ", "Bold"),
    ("italic", "i", "کج", "Italic"),
    ("underline", "u", "زیرخط", "Underline"),
    ("strikethrough", "s", "خط‌خورده", "Strikethrough"),
    ("mark", "m", "هایلایت", "Highlight"),
    ("subscript", "sub", "زیرنویس", "Subscript"),
    ("superscript", "sup", "بالانویس", "Superscript"),
    ("spoiler", "sp", "اسپویلر", "Spoiler"),
)
_TEXT_STYLE_CODES = {code: style for style, code, _fa, _en in TEXT_STYLE_OPTIONS}


def _text_style_keyboard(
    draft_id: str,
    language: str,
    selected_styles: list[str],
    link_selected: bool = False,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for style, code, label_fa, label_en in TEXT_STYLE_OPTIONS:
        selected = style in selected_styles
        label = label_fa if fa else label_en
        prefix = "✅ " if selected else "▫️ "
        current_row.append(
            InlineKeyboardButton(
                text=f"{prefix}{label}",
                callback_data=f"studio:fmt:{draft_id}:{code}",
                style="success" if selected else "primary",
            )
        )
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    rows.append(
        [
            InlineKeyboardButton(
                text=("✅ 🔗 لینک داخل متن" if link_selected else "🔗 افزودن لینک داخل متن")
                if fa
                else ("✅ 🔗 Inline text link" if link_selected else "🔗 Add inline text link"),
                callback_data=f"studio:fmt-link:{draft_id}",
                style="success" if link_selected else "primary",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✅ تأیید قالب و ورود متن" if fa else "✅ Apply styles and enter text",
                callback_data=f"studio:fmt-apply:{draft_id}",
                style="success",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="لغو" if fa else "Cancel",
                callback_data=f"studio:open:{draft_id}",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _text_run_list_keyboard(
    draft_id: str,
    block_index: int,
    runs: list[dict[str, Any]],
    language: str,
    *,
    page: int = 0,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    page_count = max(1, (len(runs) + TEXT_RUN_PAGE_SIZE - 1) // TEXT_RUN_PAGE_SIZE)
    selected_page = min(max(page, 0), page_count - 1)
    start = selected_page * TEXT_RUN_PAGE_SIZE
    rows: list[list[InlineKeyboardButton]] = []
    for run_index, run in enumerate(runs[start : start + TEXT_RUN_PAGE_SIZE], start=start):
        text = str(run.get("text", "")).replace("\n", " ").strip() or (
            "قطعه خالی" if fa else "Empty segment"
        )
        marker = " 🔗" if "url" in run else ""
        label = f"{run_index + 1}. {text[:38]}{marker}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label[:64],
                    callback_data=f"studio:run-manage:{draft_id}:{block_index}:{run_index}",
                    style="primary",
                )
            ]
        )
    navigation: list[InlineKeyboardButton] = []
    if selected_page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ قبلی" if fa else "⬅️ Previous",
                callback_data=f"studio:run-list:{draft_id}:{block_index}:{selected_page - 1}",
                style="primary",
            )
        )
    if page_count > 1:
        navigation.append(
            InlineKeyboardButton(
                text=f"{selected_page + 1}/{page_count}",
                callback_data=f"studio:run-list:{draft_id}:{block_index}:{selected_page}",
                style="primary",
            )
        )
    if selected_page + 1 < page_count:
        navigation.append(
            InlineKeyboardButton(
                text="بعدی ➡️" if fa else "Next ➡️",
                callback_data=f"studio:run-list:{draft_id}:{block_index}:{selected_page + 1}",
                style="primary",
            )
        )
    if navigation:
        rows.append(navigation)
    rows.append(
        [
            InlineKeyboardButton(
                text="بازگشت به مدیریت بخش" if fa else "Back to block",
                callback_data=f"studio:block-manage:{draft_id}:{block_index}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _text_run_manage_keyboard(
    draft_id: str,
    block_index: int,
    run_index: int,
    language: str,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows = [
        [
            InlineKeyboardButton(
                text="✏️ ویرایش همین قطعه" if fa else "✏️ Edit this segment",
                callback_data=f"studio:run-edit:{draft_id}:{block_index}:{run_index}",
                style="success",
            )
        ],
        [
            InlineKeyboardButton(
                text="⬆️ جابه‌جایی به بالا" if fa else "⬆️ Move segment up",
                callback_data=f"studio:run-move:{draft_id}:{block_index}:{run_index}:up",
                style="primary",
            ),
            InlineKeyboardButton(
                text="⬇️ جابه‌جایی به پایین" if fa else "⬇️ Move segment down",
                callback_data=f"studio:run-move:{draft_id}:{block_index}:{run_index}:down",
                style="primary",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🗑 حذف همین قطعه" if fa else "🗑 Delete this segment",
                callback_data=f"studio:run-delete:{draft_id}:{block_index}:{run_index}",
                style="danger",
            )
        ],
        [
            InlineKeyboardButton(
                text="بازگشت به فهرست قطعه‌ها" if fa else "Back to segments",
                callback_data=f"studio:run-list:{draft_id}:{block_index}:0",
                style="primary",
            )
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _table_summary_text(table: dict[str, Any], language: str) -> str:
    fa = language == "fa"
    rows = len(table.get("rows", []))
    columns = int(table.get("columns", 0) or 0)
    caption = str(table.get("caption", "") or ("بدون عنوان" if fa else "No caption"))
    bordered = ("روشن" if table.get("is_bordered") else "خاموش") if fa else (
        "on" if table.get("is_bordered") else "off"
    )
    striped = ("روشن" if table.get("is_striped") else "خاموش") if fa else (
        "on" if table.get("is_striped") else "off"
    )
    compact = ("روشن" if table.get("is_compact") else "خاموش") if fa else (
        "on" if table.get("is_compact") else "off"
    )
    if fa:
        return (
            f"<h3>مدیریت جدول</h3><p>ابعاد: {rows} سطر × {columns} ستون</p>"
            f"<p>عنوان: {html.escape(caption)}</p>"
            f"<p>کادر: {bordered} · راه‌راه: {striped} · فشرده: {compact}</p>"
            "<p>برای ویرایش هر خانه، ابتدا سطر و سپس خانه را انتخاب کن.</p>"
        )
    return (
        f"<h3>Table manager</h3><p>Size: {rows} rows × {columns} columns</p>"
        f"<p>Caption: {html.escape(caption)}</p>"
        f"<p>Border: {bordered} · Striped: {striped} · Compact: {compact}</p>"
        "<p>To edit a cell, select its row and then the cell.</p>"
    )


def _table_manager_keyboard(
    draft_id: str, block_index: int, table: dict[str, Any], language: str
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(
            text=("✏️ عنوان جدول" if fa else "✏️ Table caption"),
            callback_data=f"studio:tcap:{draft_id}:{block_index}",
            style="primary",
        )],
        [InlineKeyboardButton(
            text=("🧩 انتخاب سطر و خانه" if fa else "🧩 Select row and cell"),
            callback_data=f"studio:trows:{draft_id}:{block_index}",
            style="primary",
        )],
        [
            InlineKeyboardButton(
                text=("➕ سطر" if fa else "➕ Row"),
                callback_data=f"studio:trowadd:{draft_id}:{block_index}",
                style="success",
            ),
            InlineKeyboardButton(
                text=("➖ سطر آخر" if fa else "➖ Last row"),
                callback_data=f"studio:trowdel:{draft_id}:{block_index}",
                style="danger",
            ),
        ],
        [
            InlineKeyboardButton(
                text=("➕ ستون" if fa else "➕ Column"),
                callback_data=f"studio:tcoladd:{draft_id}:{block_index}",
                style="success",
            ),
            InlineKeyboardButton(
                text=("➖ ستون آخر" if fa else "➖ Last column"),
                callback_data=f"studio:tcoldel:{draft_id}:{block_index}",
                style="danger",
            ),
        ],
        [
            InlineKeyboardButton(
                text=("☑️ تغییر سرستون‌های سطر اول" if fa else "☑️ Toggle first-row headers"),
                callback_data=f"studio:thdr:{draft_id}:{block_index}",
                style="primary",
            )
        ],
        [
            InlineKeyboardButton(
                text=(
                    ("کادر: روشن" if table.get("is_bordered") else "کادر: خاموش")
                    if fa else ("Border: on" if table.get("is_bordered") else "Border: off")
                ),
                callback_data=f"studio:ttog:{draft_id}:{block_index}:is_bordered",
                style="primary",
            ),
            InlineKeyboardButton(
                text=(
                    ("راه‌راه: روشن" if table.get("is_striped") else "راه‌راه: خاموش")
                    if fa else ("Striped: on" if table.get("is_striped") else "Striped: off")
                ),
                callback_data=f"studio:ttog:{draft_id}:{block_index}:is_striped",
                style="primary",
            ),
        ],
        [
            InlineKeyboardButton(
                text=(
                    ("فشرده: روشن" if table.get("is_compact") else "فشرده: خاموش")
                    if fa else ("Compact: on" if table.get("is_compact") else "Compact: off")
                ),
                callback_data=f"studio:ttog:{draft_id}:{block_index}:is_compact",
                style="primary",
            )
        ],
        [InlineKeyboardButton(
            text=("⬅️ بازگشت به پیام" if fa else "⬅️ Back to message"),
            callback_data=f"studio:open:{draft_id}",
            style="primary",
        )],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _table_rows_keyboard(
    draft_id: str, block_index: int, table: dict[str, Any], language: str
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows = [
        [InlineKeyboardButton(
            text=(f"سطر {index + 1}" if fa else f"Row {index + 1}"),
            callback_data=f"studio:trow:{draft_id}:{block_index}:{index}",
            style="primary",
        )]
        for index in range(len(table["rows"]))
    ]
    rows.append([InlineKeyboardButton(
        text=("⬅️ مدیریت جدول" if fa else "⬅️ Table manager"),
        callback_data=f"studio:tm:{draft_id}:{block_index}",
        style="primary",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _table_cells_keyboard(
    draft_id: str, block_index: int, row_index: int, table: dict[str, Any], language: str
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    row = table["rows"][row_index]
    buttons = []
    for column_index, cell in enumerate(row):
        text = " ".join(str(cell.get("text", "")).split())[:18]
        marker = "★ " if cell.get("is_header") else ""
        label = f"{marker}{column_index + 1}: {text or '—'}"
        buttons.append(InlineKeyboardButton(
            text=label[:64],
            callback_data=f"studio:tcell:{draft_id}:{block_index}:{row_index}:{column_index}",
            style="primary",
        ))
    rows = [buttons[index:index + 2] for index in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton(
        text=("⬅️ انتخاب سطر" if fa else "⬅️ Choose row"),
        callback_data=f"studio:trows:{draft_id}:{block_index}",
        style="primary",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _table_cell_keyboard(
    draft_id: str, block_index: int, row_index: int, column_index: int,
    cell: dict[str, Any], language: str,
) -> InlineKeyboardMarkup:
    fa = language == "fa"
    prefix = f"{draft_id}:{block_index}:{row_index}:{column_index}"
    colspan = int(cell.get("colspan", 1))
    rowspan = int(cell.get("rowspan", 1))
    align_labels = {"left": "چپ", "center": "وسط", "right": "راست"}
    valign_labels = {"top": "بالا", "middle": "میانه", "bottom": "پایین"}
    rows = [
        [InlineKeyboardButton(
            text=("✏️ ویرایش متن خانه" if fa else "✏️ Edit cell text"),
            callback_data=f"studio:tce:{prefix}",
            style="primary",
        )],
        [InlineKeyboardButton(
            text=(
                ("★ سرستون: بله" if cell.get("is_header") else "سرستون: خیر")
                if fa else ("★ Header: yes" if cell.get("is_header") else "Header: no")
            ),
            callback_data=f"studio:tch:{prefix}",
            style="primary",
        )],
        [InlineKeyboardButton(
            text=(
                f"تراز افقی: {align_labels[cell['align']]}"
                if fa else f"Horizontal: {cell['align']}"
            ),
            callback_data=f"studio:tal:{prefix}",
            style="primary",
        )],
        [InlineKeyboardButton(
            text=(
                f"تراز عمودی: {valign_labels[cell['valign']]}"
                if fa else f"Vertical: {cell['valign']}"
            ),
            callback_data=f"studio:tvl:{prefix}",
            style="primary",
        )],
        [
            InlineKeyboardButton(
                text=(f"ستون + ({colspan})" if fa else f"Col span + ({colspan})"),
                callback_data=f"studio:tsp:{prefix}:col:+",
                style="success",
            ),
            InlineKeyboardButton(
                text=("ستون −" if fa else "Col span −"),
                callback_data=f"studio:tsp:{prefix}:col:-",
                style="danger",
            ),
        ],
        [
            InlineKeyboardButton(
                text=(f"سطر + ({rowspan})" if fa else f"Row span + ({rowspan})"),
                callback_data=f"studio:tsp:{prefix}:row:+",
                style="success",
            ),
            InlineKeyboardButton(
                text=("سطر −" if fa else "Row span −"),
                callback_data=f"studio:tsp:{prefix}:row:-",
                style="danger",
            ),
        ],
        [InlineKeyboardButton(
            text=("⬅️ بازگشت به خانه‌ها" if fa else "⬅️ Back to cells"),
            callback_data=f"studio:trow:{draft_id}:{block_index}:{row_index}",
            style="primary",
        )],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _table_copy(block: dict[str, Any]) -> dict[str, Any]:
    copied = dict(block)
    copied["rows"] = [[dict(cell) for cell in row] for row in block["rows"]]
    return copied


def _owned_table(
    user_id: int, draft_id: str, block_index: int
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    draft = _store().get_draft(user_id, draft_id)
    if draft is None:
        return None
    blocks = draft.get("blocks")
    if not isinstance(blocks, list) or not 0 <= block_index < len(blocks):
        return None
    block = blocks[block_index]
    if not isinstance(block, dict) or block.get("type") != "table":
        return None
    return draft, _table_copy(block)


def _math_mode_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="∑ فرمول درون‌خطی" if fa else "∑ Inline formula",
                    callback_data=f"studio:math-mode:{draft_id}:inline",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="∫ فرمول بلوکی" if fa else "∫ Block formula",
                    callback_data=f"studio:math-mode:{draft_id}:block",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="انصراف" if fa else "Cancel",
                    callback_data=f"studio:open:{draft_id}",
                    style="danger",
                )
            ],
        ]
    )


async def _show_table_manager(
    message: Message, user_id: int, draft_id: str, block_index: int, language: str,
    *, edit: bool = True,
) -> None:
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None:
        await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
        return
    _draft, table = pair
    rich_message = build_rich_message(_table_summary_text(table, language), language)
    keyboard = _table_manager_keyboard(draft_id, block_index, table, language)
    if edit:
        await message.edit_text(rich_message=rich_message, reply_markup=keyboard)
    else:
        await message.answer_rich(rich_message=rich_message, reply_markup=keyboard)


async def _show_table_rows(
    message: Message, user_id: int, draft_id: str, block_index: int, language: str
) -> None:
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None:
        await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
        return
    _draft, table = pair
    title = "انتخاب سطر جدول" if language == "fa" else "Choose a table row"
    await message.edit_text(
        rich_message=build_rich_message(f"<h3>{title}</h3>", language),
        reply_markup=_table_rows_keyboard(draft_id, block_index, table, language),
    )


async def _show_table_cells(
    message: Message, user_id: int, draft_id: str, block_index: int,
    row_index: int, language: str,
) -> None:
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None:
        await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
        return
    _draft, table = pair
    if not 0 <= row_index < len(table["rows"]):
        await _send_prompt(message, language, "سطر جدول پیدا نشد.", "Table row not found.")
        return
    title = f"خانه‌های سطر {row_index + 1}" if language == "fa" else f"Cells in row {row_index + 1}"
    await message.edit_text(
        rich_message=build_rich_message(f"<h3>{title}</h3>", language),
        reply_markup=_table_cells_keyboard(draft_id, block_index, row_index, table, language),
    )


async def _show_table_cell(
    message: Message, user_id: int, draft_id: str, block_index: int,
    row_index: int, column_index: int, language: str,
) -> None:
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None:
        await _send_prompt(message, language, "خانه جدول پیدا نشد.", "Table cell not found.")
        return
    _draft, table = pair
    if not (0 <= row_index < len(table["rows"]) and 0 <= column_index < table["columns"]):
        await _send_prompt(message, language, "خانه جدول پیدا نشد.", "Table cell not found.")
        return
    if _table_cell_is_covered(table, row_index, column_index):
        await _send_prompt(
            message, language, "این خانه زیرمجموعه خانه ادغام‌شده است.",
            "This cell is covered by a merged cell.",
        )
        return
    cell = table["rows"][row_index][column_index]
    title = (
        f"<h3>ویرایش خانه {row_index + 1}.{column_index + 1}</h3>"
        f"<p>{html.escape(cell['text']) or '—'}</p>"
    ) if language == "fa" else (
        f"<h3>Edit cell {row_index + 1}.{column_index + 1}</h3>"
        f"<p>{html.escape(cell['text']) or '—'}</p>"
    )
    await message.edit_text(
        rich_message=build_rich_message(title, language),
        reply_markup=_table_cell_keyboard(
            draft_id, block_index, row_index, column_index, cell, language
        ),
    )


def _table_cell_is_covered(table: dict[str, Any], row_index: int, column_index: int) -> bool:
    rows = table.get("rows", [])
    if not (0 <= row_index < len(rows) and 0 <= column_index < table.get("columns", 0)):
        return True
    for anchor_row, row in enumerate(rows):
        for anchor_column, cell in enumerate(row):
            if anchor_row == row_index and anchor_column == column_index:
                continue
            row_end = anchor_row + int(cell.get("rowspan", 1))
            column_end = anchor_column + int(cell.get("colspan", 1))
            if anchor_row <= row_index < row_end and anchor_column <= column_index < column_end:
                return True
    return False


def _mutate_table(
    user_id: int, draft_id: str, block_index: int, transform: Any
) -> dict[str, Any]:
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None:
        raise RichMessageDraftNotFound("Table not found or access denied.")
    _draft, table = pair
    transform(table)
    return _store().update_block(user_id, draft_id, block_index, table)


def _details_open_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    """Ask whether a Details block should be expanded when the message is opened."""
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔒 بسته در ابتدا" if fa else "🔒 Closed initially",
                    callback_data=f"studio:details-open:{draft_id}:closed",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔓 باز در ابتدا" if fa else "🔓 Open initially",
                    callback_data=f"studio:details-open:{draft_id}:open",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="لغو" if fa else "Cancel",
                    callback_data=f"studio:open:{draft_id}",
                    style="danger",
                )
            ],
        ]
    )


async def _finish_pending_details(
    message: Message,
    state: FSMContext,
    user_id: int,
    language: str,
    *,
    is_open: bool,
) -> None:
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    summary = data.get("studio_pending_details_summary")
    body = data.get("studio_pending_details_body")
    block_index = data.get("studio_details_edit_index")
    if (
        await state.get_state() != RichMessageStudioStates.choosing_details_open.state
        or not isinstance(draft_id, str)
        or not isinstance(summary, str)
        or not isinstance(body, str)
        or (block_index is not None and (
            isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0
        ))
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "درخواست جزئیات منقضی شده است؛ دوباره تلاش کن.",
            "The details request expired. Start again.",
        )
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "جزئیات بازشونده در پلن فعلی فعال نیست.",
            "Details blocks are not enabled for your plan.",
        )
        return
    block = {
        "type": "details",
        "summary": summary,
        "body": body,
        "is_open": is_open,
    }
    try:
        if block_index is None:
            draft = _store().add_block(user_id, draft_id, block)
        else:
            draft = _store().update_block(user_id, draft_id, block_index, block)
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


def _quote_style_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    options = (
        ("standard", "❝ نقل‌قول استاندارد" if fa else "❝ Standard blockquote"),
        ("expandable", "➕ نقل‌قول بازشونده" if fa else "➕ Expandable blockquote"),
        ("pullquote", "✦ نقل‌قول برجسته" if fa else "✦ Pull quote"),
    )
    rows = [
        [
            InlineKeyboardButton(
                text=label,
                callback_data=f"studio:quote-style:{draft_id}:{style}",
                style="primary",
            )
        ]
        for style, label in options
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="لغو" if fa else "Cancel",
                callback_data=f"studio:open:{draft_id}",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _quote_credit_skip_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="بدون منبع" if language == "fa" else "Skip credit",
                    callback_data=f"studio:quote-credit-skip:{draft_id}",
                    style="primary",
                )
            ]
        ]
    )


def _heading_size_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    for first in (1, 3, 5):
        row = []
        for level in (first, first + 1):
            descriptor = (
                ("بزرگ‌ترین" if level == 1 else "کوچک‌ترین" if level == 6 else "عنوان")
                if fa
                else ("Largest" if level == 1 else "Smallest" if level == 6 else "Heading")
            )
            row.append(
                InlineKeyboardButton(
                    text=f"H{level} — {descriptor}",
                    callback_data=f"studio:heading-size:{draft_id}:{level}",
                    style="primary",
                )
            )
        rows.append(row)
    rows.append(
        [
            InlineKeyboardButton(
                text="لغو" if fa else "Cancel",
                callback_data=f"studio:open:{draft_id}",
                style="danger",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _begin_edit_formatted_run(
    message: Message,
    state: FSMContext,
    draft_id: str,
    language: str,
    user_id: int,
    block_index: int,
    run_index: int,
) -> None:
    draft = _store().get_draft(user_id, draft_id)
    if draft is None or block_index >= len(draft.get("blocks", [])):
        await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
        return
    block = draft["blocks"][block_index]
    runs = block.get("runs")
    if not isinstance(runs, list) or run_index >= len(runs):
        await _send_prompt(message, language, "قطعه متن پیدا نشد.", "Text segment not found.")
        return
    run = runs[run_index]
    if not _text_run_feature_allowed(user_id, block, run):
        await _send_prompt(
            message, language, "ویرایش این قطعه در پلن فعلی فعال نیست.",
            "Editing this segment is not enabled for your current plan.",
        )
        return
    await state.clear()
    await state.update_data(
        studio_draft_id=draft_id,
        studio_pending_type=block["type"],
        studio_pending_mode="update",
        studio_pending_block_index=block_index,
        studio_pending_run_index=run_index,
        studio_pending_level=block.get("level", 3) if block["type"] == "heading" else None,
        studio_pending_styles=list(run.get("styles", [])),
        studio_pending_link="url" in run,
    )
    await state.set_state(RichMessageStudioStates.choosing_text_styles)
    await _show_text_style_picker(message, state, draft_id, language)


async def _show_text_style_picker(
    message: Message,
    state: FSMContext,
    draft_id: str,
    language: str,
) -> None:
    data = await state.get_data()
    styles = data.get("studio_pending_styles", [])
    if not isinstance(styles, list):
        styles = []
    link_selected = data.get("studio_pending_link", False) is True
    prompt = (
        (
            "قالب‌بندی و لینک دلخواه را برای این قطعه انتخاب کن. "
            "برای لینک، گزینه «لینک داخل متن» را فعال کن؛ "
            "بعد از وارد کردن متن، آدرس مقصد پرسیده می‌شود."
        )
        if language == "fa"
        else (
            "Choose formatting and optional linking for this segment. "
            "Enable ‘Inline text link’; after entering the text, "
            "you will be asked for its destination URL."
        )
    )
    keyboard = _text_style_keyboard(draft_id, language, styles, link_selected)
    try:
        await message.edit_text(prompt, reply_markup=keyboard)
    except TelegramAPIError:
        await message.answer(prompt, reply_markup=keyboard)


async def _begin_formatted_block(
    message: Message,
    state: FSMContext,
    draft_id: str,
    language: str,
    *,
    block_type: str,
    mode: str = "create",
    block_index: int | None = None,
    level: int | None = None,
) -> None:
    await state.clear()
    await state.update_data(
        studio_draft_id=draft_id,
        studio_pending_type=block_type,
        studio_pending_mode=mode,
        studio_pending_block_index=block_index,
        studio_pending_level=level,
        studio_pending_styles=[],
        studio_pending_link=False,
    )
    await state.set_state(RichMessageStudioStates.choosing_text_styles)
    await _show_text_style_picker(message, state, draft_id, language)


async def _begin_heading_size_selection(
    message: Message,
    state: FSMContext,
    draft_id: str,
    language: str,
) -> None:
    await state.clear()
    await state.update_data(
        studio_draft_id=draft_id,
        studio_pending_type="heading",
        studio_pending_mode="create",
        studio_pending_block_index=None,
        studio_pending_level=3,
        studio_pending_styles=[],
    )
    await state.set_state(RichMessageStudioStates.choosing_heading_size)
    prompt = (
        "سطح تیتر را انتخاب کن؛ H1 بزرگ‌ترین و H6 کوچک‌ترین اندازه است."
        if language == "fa"
        else "Choose the heading level. H1 is the largest and H6 is the smallest."
    )
    try:
        await message.edit_text(
            prompt,
            reply_markup=_heading_size_keyboard(draft_id, language),
        )
    except TelegramAPIError:
        await message.answer(prompt, reply_markup=_heading_size_keyboard(draft_id, language))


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


async def _begin_quote_style_selection(
    message: Message,
    state: FSMContext,
    draft_id: str,
    language: str,
) -> None:
    await state.clear()
    await state.update_data(studio_draft_id=draft_id, studio_block_type="quote")
    await state.set_state(RichMessageStudioStates.choosing_quote_style)
    prompt = (
        "نوع نمایش نقل‌قول را انتخاب کن."
        if language == "fa"
        else "Choose the quotation display style."
    )
    await message.edit_text(prompt, reply_markup=_quote_style_keyboard(draft_id, language))


async def _finish_pending_quote(
    message: Message,
    state: FSMContext,
    user_id: int,
    language: str,
    *,
    credit: str | None = None,
) -> None:
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    quote_text = data.get("studio_pending_quote_text")
    quote_style = data.get("studio_pending_quote_style")
    if (
        await state.get_state() != RichMessageStudioStates.waiting_for_quote_credit.state
        or not isinstance(draft_id, str)
        or not isinstance(quote_text, str)
        or quote_style not in {"standard", "expandable", "pullquote"}
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "درخواست نقل‌قول منقضی شده است؛ دوباره آن را اضافه کن.",
            "The quotation request expired. Start adding it again.",
        )
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "نقل‌قول‌های پیشرفته دیگر در پلن فعلی فعال نیستند.",
            "Advanced quotations are no longer enabled for your plan.",
        )
        return
    block: dict[str, Any] = {
        "type": "quote",
        "text": quote_text,
        "quote_style": quote_style,
    }
    if credit is not None:
        block["credit"] = credit
    try:
        draft = _store().add_block(user_id, draft_id, block)
    except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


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
    if action not in {
        "button-style", "fmt", "fmt-link", "fmt-apply", "heading-size",
        "quote-style", "quote-credit-skip", "details-open", "math-mode",
    } and action not in TEMPLATE_FILTER_ACTIONS:
        await state.clear()

    if action in TEMPLATE_FILTER_ACTIONS and not _feature(
        user_id, "rich_message_templates"
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "مدیریت قالب‌ها در پلن فعلی فعال نیست.",
            "Template management is not enabled for your current plan.",
        )
        return

    if action == "home":
        await show_studio_menu(message, state, language, edit=True)
        return

    if action == "block-list" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        if draft is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        if not draft.get("blocks"):
            await _send_prompt(
                message,
                language,
                "هنوز هیچ بلوکی به این پیام اضافه نشده است.",
                "This draft does not contain any blocks yet.",
            )
            return
        await _show_block_list(message, draft, language, page=int(parts[3]))
        return

    if action == "visual" and len(parts) == 3:
        draft_id = parts[2]
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(
                message, language, "پیش‌نویس در دسترس نیست.", "Draft is not available."
            )
            return
        visual_prompt = (
            (
                "🧩 یک عنصر آماده انتخاب کن. پس از افزودن، می‌توانی "
                "همان عنصر را جداگانه ویرایش، جابه‌جا یا حذف کنی."
            )
            if language == "fa"
            else (
                "🧩 Choose a ready-made element. After adding it, "
                "you can edit, move, or delete it independently."
            )
        )
        await message.edit_text(
            visual_prompt,
            reply_markup=build_visual_elements_keyboard(draft_id, language),
        )
        return

    if action == "visual-type" and len(parts) == 4:
        block_type, draft_id = parts[2], parts[3]
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(
                message, language, "پیش‌نویس در دسترس نیست.", "Draft is not available."
            )
            return
        try:
            keyboard = build_visual_samples_keyboard(block_type, draft_id, language)
        except ValueError as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        category = {
            "paragraph": ("پاراگراف", "Paragraph"),
            "heading": ("تیتر", "Heading"),
            "quote": ("نقل‌قول‌ها", "Quotes"),
            "code": ("بلوک کد", "Code block"),
            "footer": ("پاورقی", "Footer"),
            "divider": ("جداکننده", "Divider"),
            "list": ("فهرست و چک‌لیست", "Lists and checklists"),
            "table": ("جدول‌های پیشرفته", "Advanced tables"),
            "math": ("فرمول‌های ریاضی و LaTeX", "Math formulas and LaTeX"),
        }.get(block_type)
        if category is None:
            await _send_prompt(
                message, language, "دسته‌بندی پیدا نشد.", "Category not found."
            )
            return
        title = category[0] if language == "fa" else category[1]
        prompt = (
            f"<b>{html.escape(title)}</b>\\nنمونه موردنظر را انتخاب کن."
            if language == "fa"
            else f"<b>{html.escape(title)}</b>\\nChoose an example."
        )
        await message.edit_text(prompt, reply_markup=keyboard)
        return

    if action == "visual-add" and len(parts) == 4:
        slug, draft_id = parts[2], parts[3]
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(
                message, language, "پیش‌نویس در دسترس نیست.", "Draft is not available."
            )
            return
        try:
            sample = get_visual_sample(slug)
            if not _feature(user_id, sample["feature"]):
                await _send_prompt(
                    message,
                    language,
                    "این عنصر در پلن فعلی فعال نیست.",
                    "This element is not enabled for your plan.",
                )
                return
            draft = _store().add_block(user_id, draft_id, sample["block"])
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_draft(message, draft, language, user_id=user_id)
        if sample["type"] == "table":
            await _show_table_manager(
                message, user_id, draft_id, len(draft.get("blocks", [])) - 1,
                language, edit=False,
            )
        return

    if action == "tm" and len(parts) == 4 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "جدول در پلن فعلی فعال نیست.",
                "Tables are not enabled for your plan.",
            )
            return
        await _show_table_manager(message, user_id, parts[2], int(parts[3]), language)
        return

    if action == "trows" and len(parts) == 4 and parts[3].isdigit():
        await _show_table_rows(message, user_id, parts[2], int(parts[3]), language)
        return

    if action == "trow" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        await _show_table_cells(
            message, user_id, parts[2], int(parts[3]), int(parts[4]), language
        )
        return

    if action == "tcell" and len(parts) == 6 and all(item.isdigit() for item in parts[3:]):
        await _show_table_cell(
            message, user_id, parts[2], int(parts[3]), int(parts[4]),
            int(parts[5]), language,
        )
        return

    if action == "tce" and len(parts) == 6 and all(item.isdigit() for item in parts[3:]):
        draft_id, block_index, row_index, column_index = parts[2], *map(int, parts[3:])
        pair = _owned_table(user_id, draft_id, block_index)
        if (
            pair is None
            or not (0 <= row_index < len(pair[1]["rows"]))
            or not (0 <= column_index < pair[1]["columns"])
            or _table_cell_is_covered(pair[1], row_index, column_index)
        ):
            await _send_prompt(message, language, "خانه جدول پیدا نشد.", "Table cell not found.")
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=draft_id,
            studio_table_block_index=block_index,
            studio_table_row_index=row_index,
            studio_table_column_index=column_index,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_table_cell_text)
        prompt = (
            "متن ساده این خانه را بفرست (حداکثر ۱۰۰۰ نویسه)."
            if language == "fa"
            else "Send plain text for this cell (up to 1,000 characters)."
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "tcap" and len(parts) == 4 and parts[3].isdigit():
        pair = _owned_table(user_id, parts[2], int(parts[3]))
        if pair is None:
            await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=parts[2], studio_table_block_index=int(parts[3])
        )
        await state.set_state(RichMessageStudioStates.waiting_for_table_caption)
        prompt = (
            "عنوان جدول را بفرست (حداکثر ۲۰۰ نویسه؛ برای حذف، - بفرست)."
            if language == "fa"
            else "Send a table caption (up to 200 characters; send - to clear it)."
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if (
        action == "ttog"
        and len(parts) == 5
        and parts[3].isdigit()
        and parts[4] in {"is_bordered", "is_striped", "is_compact"}
    ):
        draft_id, block_index, key = parts[2], int(parts[3]), parts[4]
        try:
            _mutate_table(
                user_id, draft_id, block_index,
                lambda table: table.__setitem__(key, not table[key]),
            )
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_manager(message, user_id, draft_id, block_index, language)
        return

    if action == "thdr" and len(parts) == 4 and parts[3].isdigit():
        draft_id, block_index = parts[2], int(parts[3])
        pair = _owned_table(user_id, draft_id, block_index)
        if pair is None:
            await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
            return
        first_row = pair[1]["rows"][0]
        header_cells = [
            cell for column_index, cell in enumerate(first_row)
            if not _table_cell_is_covered(pair[1], 0, column_index)
        ]
        new_header_state = not all(cell["is_header"] for cell in header_cells)
        try:
            _mutate_table(
                user_id, draft_id, block_index,
                lambda table: [
                    cell.__setitem__("is_header", new_header_state)
                    for column_index, cell in enumerate(table["rows"][0])
                    if not _table_cell_is_covered(table, 0, column_index)
                ],
            )
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_manager(message, user_id, draft_id, block_index, language)
        return

    if (
        action in {"trowadd", "trowdel", "tcoladd", "tcoldel"}
        and len(parts) == 4
        and parts[3].isdigit()
    ):
        draft_id, block_index = parts[2], int(parts[3])
        def resize_table(table: dict[str, Any]) -> None:
            rows = table["rows"]
            columns = table["columns"]
            if any(
                cell["colspan"] != 1 or cell["rowspan"] != 1
                for row in rows for cell in row
            ):
                raise ValueError(
                    "Reset all cell spans to 1 before resizing the table grid."
                )
            def blank() -> dict[str, Any]:
                return {
                    "text": "",
                    "is_header": False,
                    "colspan": 1,
                    "rowspan": 1,
                    "align": "left",
                    "valign": "middle",
                }
            if action == "trowadd":
                if len(rows) >= 50 or (len(rows) + 1) * columns > 300:
                    raise RichMessageStudioLimitError("The table row limit has been reached.")
                rows.append([blank() for _ in range(columns)])
            elif action == "trowdel":
                if len(rows) <= 1:
                    raise ValueError("A table must keep at least one row.")
                rows.pop()
            elif action == "tcoladd":
                if columns >= 20 or len(rows) * (columns + 1) > 300:
                    raise RichMessageStudioLimitError(
                        "The table column or cell limit has been reached."
                    )
                for row in rows:
                    row.append(blank())
                table["columns"] = columns + 1
            else:
                if columns <= 1:
                    raise ValueError("A table must keep at least one column.")
                for row in rows:
                    row.pop()
                table["columns"] = columns - 1
        try:
            _mutate_table(user_id, draft_id, block_index, resize_table)
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_manager(message, user_id, draft_id, block_index, language)
        return

    if action in {"tal", "tvl"} and len(parts) == 6 and all(item.isdigit() for item in parts[3:]):
        draft_id, block_index, row_index, column_index = parts[2], *map(int, parts[3:])
        pair = _owned_table(user_id, draft_id, block_index)
        if (
            pair is None
            or not (0 <= row_index < len(pair[1]["rows"]))
            or not (0 <= column_index < pair[1]["columns"])
            or _table_cell_is_covered(pair[1], row_index, column_index)
        ):
            await _send_prompt(message, language, "خانه جدول پیدا نشد.", "Table cell not found.")
            return
        order = ["left", "center", "right"] if action == "tal" else ["top", "middle", "bottom"]
        key = "align" if action == "tal" else "valign"
        current = pair[1]["rows"][row_index][column_index][key]
        next_value = order[(order.index(current) + 1) % len(order)]
        try:
            _mutate_table(
                user_id, draft_id, block_index,
                lambda table: table["rows"][row_index][column_index].__setitem__(key, next_value),
            )
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_cell(
            message, user_id, draft_id, block_index, row_index, column_index, language
        )
        return

    if action == "tch" and len(parts) == 6 and all(item.isdigit() for item in parts[3:]):
        draft_id, block_index, row_index, column_index = parts[2], *map(int, parts[3:])
        pair = _owned_table(user_id, draft_id, block_index)
        if (
            pair is None
            or not (0 <= row_index < len(pair[1]["rows"]))
            or not (0 <= column_index < pair[1]["columns"])
            or _table_cell_is_covered(pair[1], row_index, column_index)
        ):
            await _send_prompt(message, language, "خانه جدول پیدا نشد.", "Table cell not found.")
            return
        try:
            _mutate_table(
                user_id, draft_id, block_index,
                lambda table: table["rows"][row_index][column_index].__setitem__(
                    "is_header", not table["rows"][row_index][column_index]["is_header"]
                ),
            )
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_cell(
            message, user_id, draft_id, block_index, row_index, column_index, language
        )
        return

    if (
        action == "tsp"
        and len(parts) == 8
        and all(item.isdigit() for item in parts[3:6])
        and parts[6] in {"col", "row"}
        and parts[7] in {"+", "-"}
    ):
        draft_id, block_index, row_index, column_index = parts[2], *map(int, parts[3:6])
        dimension = "colspan" if parts[6] == "col" else "rowspan"
        delta = 1 if parts[7] == "+" else -1
        try:
            def adjust_span(table: dict[str, Any]) -> None:
                if _table_cell_is_covered(table, row_index, column_index):
                    raise ValueError("This cell is covered by a merged cell.")
                cell = table["rows"][row_index][column_index]
                cell[dimension] += delta
            _mutate_table(user_id, draft_id, block_index, adjust_span)
        except (
            IndexError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError
        ) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_table_cell(
            message, user_id, draft_id, block_index, row_index, column_index, language
        )
        return

    if action == "details-open" and len(parts) == 4:
        data = await state.get_data()
        selection = parts[3]
        if (
            await state.get_state() != RichMessageStudioStates.choosing_details_open.state
            or data.get("studio_draft_id") != parts[2]
            or selection not in {"open", "closed"}
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "انتخاب وضعیت اولیه جزئیات معتبر نیست؛ دوباره تلاش کن.",
                "The initial Details state selection is invalid. Try again.",
            )
            return
        await _finish_pending_details(
            message, state, user_id, language, is_open=(selection == "open")
        )
        return

    if action == "quote-style" and len(parts) == 4:
        data = await state.get_data()
        quote_style = parts[3]
        if (
            await state.get_state() != RichMessageStudioStates.choosing_quote_style.state
            or data.get("studio_draft_id") != parts[2]
            or data.get("studio_block_type") != "quote"
            or quote_style not in {"standard", "expandable", "pullquote"}
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "انتخاب نوع نقل‌قول معتبر نیست؛ دوباره تلاش کن.",
                "The quotation style selection is invalid. Try again.",
            )
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "نقل‌قول‌های پیشرفته در پلن فعلی فعال نیستند.",
                "Advanced quotations are not enabled for your plan.",
            )
            return
        await state.update_data(studio_pending_quote_style=quote_style)
        await state.set_state(RichMessageStudioStates.waiting_for_block_text)
        prompts = {
            "standard": (
                "متن نقل‌قول استاندارد را ارسال کن.",
                "Send the standard quotation text.",
            ),
            "expandable": (
                "متن نقل‌قول بازشونده را ارسال کن.",
                "Send the expandable quotation text.",
            ),
            "pullquote": (
                "متن نقل‌قول برجسته را ارسال کن.",
                "Send the pull-quote text.",
            ),
        }
        fa_prompt, en_prompt = prompts[quote_style]
        await _send_prompt(message, language, fa_prompt, en_prompt)
        return

    if action == "quote-credit-skip" and len(parts) == 3:
        data = await state.get_data()
        if (
            await state.get_state() != RichMessageStudioStates.waiting_for_quote_credit.state
            or data.get("studio_draft_id") != parts[2]
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "درخواست افزودن منبع منقضی شده است.",
                "The quotation-credit request expired.",
            )
            return
        await _finish_pending_quote(message, state, user_id, language)
        return

    if action == "heading-size" and len(parts) == 4 and parts[3].isdigit():
        data = await state.get_data()
        if (
            await state.get_state() != RichMessageStudioStates.choosing_heading_size.state
            or data.get("studio_draft_id") != parts[2]
            or data.get("studio_pending_type") != "heading"
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "درخواست انتخاب تیتر منقضی شده است؛ دوباره تیتر را اضافه کن.",
                "The heading selection expired. Start adding the heading again.",
            )
            return
        level = int(parts[3])
        if not 1 <= level <= 6 or not _feature(user_id, "rich_message_advanced_blocks"):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "این سطح تیتر در پلن فعلی فعال نیست.",
                "Heading levels are not enabled for your current plan.",
            )
            return
        await state.update_data(
            studio_pending_level=level,
            studio_pending_styles=[],
            studio_pending_link=False,
        )
        await state.set_state(RichMessageStudioStates.choosing_text_styles)
        await _show_text_style_picker(message, state, parts[2], language)
        return

    if action == "fmt" and len(parts) == 4:
        data = await state.get_data()
        if (
            await state.get_state() != RichMessageStudioStates.choosing_text_styles.state
            or data.get("studio_draft_id") != parts[2]
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "مرحله انتخاب قالب‌بندی منقضی شده است؛ دوباره شروع کن.",
                "The formatting selection expired. Start again.",
            )
            return
        style = _TEXT_STYLE_CODES.get(parts[3])
        selected = data.get("studio_pending_styles", [])
        if style is None or not isinstance(selected, list):
            await _send_prompt(
                message,
                language,
                "گزینه قالب‌بندی معتبر نیست.",
                "Invalid formatting option.",
            )
            return
        selected = list(selected)
        if style in selected:
            selected.remove(style)
        else:
            if data.get("studio_pending_link") is True and style in {
                "mark", "subscript", "superscript"
            }:
                await _send_prompt(
                    message,
                    language,
                    "این قالب‌بندی با لینک داخل متن قابل ترکیب نیست.",
                    "This formatting style cannot be combined with an inline text link.",
                )
                return
            if style == "subscript" and "superscript" in selected:
                selected.remove("superscript")
            elif style == "superscript" and "subscript" in selected:
                selected.remove("subscript")
            selected.append(style)
        await state.update_data(studio_pending_styles=selected)
        await _show_text_style_picker(message, state, parts[2], language)
        return

    if action == "fmt-link" and len(parts) == 3:
        data = await state.get_data()
        if (
            await state.get_state() != RichMessageStudioStates.choosing_text_styles.state
            or data.get("studio_draft_id") != parts[2]
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "مرحله انتخاب لینک منقضی شده است؛ دوباره شروع کن.",
                "The link selection expired. Start again.",
            )
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message,
                language,
                "لینک داخل متن در پلن فعلی فعال نیست.",
                "Inline text links are not enabled for your plan.",
            )
            return
        incompatible_styles = {"mark", "subscript", "superscript"}
        if (
            data.get("studio_pending_link") is not True
            and incompatible_styles.intersection(data.get("studio_pending_styles", []))
        ):
            await _send_prompt(
                message,
                language,
                (
                    "برای لینک‌دار کردن متن، ابتدا هایلایت، زیرنویس یا بالانویس را "
                    "از قالب‌بندی حذف کن."
                ),
                "Remove highlight, subscript, or superscript before enabling an inline link.",
            )
            return
        await state.update_data(studio_pending_link=data.get("studio_pending_link") is not True)
        await _show_text_style_picker(message, state, parts[2], language)
        return

    if action == "fmt-apply" and len(parts) == 3:
        data = await state.get_data()
        pending_type = data.get("studio_pending_type")
        pending_mode = data.get("studio_pending_mode")
        required_feature = (
            "rich_message_text" if pending_type == "paragraph"
            else "rich_message_advanced_blocks"
        )
        if (
            await state.get_state() != RichMessageStudioStates.choosing_text_styles.state
            or data.get("studio_draft_id") != parts[2]
            or pending_type not in {"paragraph", "heading", "footer"}
            or pending_mode not in {"create", "append", "update"}
            or not _feature(user_id, required_feature)
            or _store().get_draft(user_id, parts[2]) is None
        ):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "اطلاعات ساخت این بخش ناقص است یا پلن اجازه آن را نمی‌دهد.",
                "The text block setup is incomplete or not allowed by your plan.",
            )
            return
        await state.set_state(RichMessageStudioStates.waiting_for_formatted_run_text)
        prompt = (
            "متن این بخش را ارسال کن. فقط متن ساده بفرست؛ قالب‌بندی به‌صورت خودکار اعمال می‌شود."
            if language == "fa"
            else (
                "Send the text for this segment. Enter plain text; "
                "the selected formatting is applied automatically."
            )
        )
        await message.edit_text(prompt)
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
        await _show_templates_page(message, user_id, language, page=0, state=state)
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
        await _show_templates_page(
            message, user_id, language, page=int(parts[2]), edit=True, state=state
        )
        return

    if action == "tsearch":
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها فعال نیست.",
                "Template management is not enabled.",
            )
            return
        await state.set_state(RichMessageStudioStates.waiting_for_template_search)
        await _send_prompt(
            message,
            language,
            "عبارت جست‌وجو را بفرست (حداکثر ۶۴ نویسه).",
            "Send a search phrase (up to 64 characters).",
        )
        return

    if action == "tclear":
        await state.update_data(studio_template_search="")
        await _show_templates_page(message, user_id, language, page=0, edit=True, state=state)
        return

    if action == "tfilter" and len(parts) == 3:
        category_filter = parts[2]
        if category_filter != "all" and category_filter not in TEMPLATE_CATEGORIES:
            await _send_prompt(
                message,
                language,
                "دسته‌بندی معتبر نیست.",
                "Invalid category.",
            )
            return
        await state.update_data(studio_template_category_filter=category_filter)
        await _show_templates_page(message, user_id, language, page=0, edit=True, state=state)
        return

    if action == "tfavfilter":
        data = await state.get_data()
        await state.update_data(
            studio_template_favorites_only=data.get("studio_template_favorites_only") is not True
        )
        await _show_templates_page(message, user_id, language, page=0, edit=True, state=state)
        return

    if action == "tsort":
        data = await state.get_data()
        current_sort = data.get("studio_template_sort", "newest")
        next_sort = {"newest": "oldest", "oldest": "name", "name": "newest"}.get(
            current_sort, "newest"
        )
        await state.update_data(studio_template_sort=next_sort)
        await _show_templates_page(message, user_id, language, page=0, edit=True, state=state)
        return

    if action == "tfav" and len(parts) == 3:
        try:
            _store().toggle_template_favorite(user_id, parts[2])
        except RichMessageDraftNotFound:
            await _send_prompt(
                message,
                language,
                "قالب پیدا نشد.",
                "Template not found.",
            )
            return
        data = await state.get_data()
        page = data.get("studio_template_page", 0)
        await _show_templates_page(
            message, user_id, language, page=page if isinstance(page, int) else 0,
            edit=True, state=state
        )
        return

    if action == "template-import":
        await state.set_state(RichMessageStudioStates.waiting_for_template_import_file)
        await _send_prompt(
            message,
            language,
            (
                "فایل JSON قالب را ارسال کن. فقط فایل‌های خروجی Q Button "
                "تا سقف ۲۵۶ کیلوبایت پذیرفته می‌شوند."
            ),
            "Send a template JSON file. Only Q Button exports up to 256 KB are accepted.",
        )
        return

    if action == "template-export" and len(parts) == 3:
        template = _store().get_template(user_id, parts[2])
        if template is None:
            await _send_prompt(message, language, "قالب پیدا نشد.", "Template not found.")
            return
        try:
            content = _store().export_template(user_id, parts[2])
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        filename = f"qbutton-template-{parts[2][:8]}.json"
        caption = (
            f"خروجی قالب: {html.escape(str(template['title']))}"
            if language == "fa"
            else f"Template export: {html.escape(str(template['title']))}"
        )
        await message.answer_document(
            document=BufferedInputFile(content, filename=filename),
            caption=caption,
        )
        return

    if action == "tcatopen" and len(parts) == 3:
        template = _store().get_template(user_id, parts[2])
        if template is None:
            await _send_prompt(
                message,
                language,
                "قالب پیدا نشد.",
                "Template not found.",
            )
            return
        data = await state.get_data()
        selected_page = data.get("studio_template_page", 0)
        category_prompt = (
            "دسته‌بندی قالب را انتخاب کن."
            if language == "fa"
            else "Choose a template category."
        )
        await message.edit_text(
            category_prompt,
            reply_markup=_template_category_keyboard(
                parts[2],
                language,
                page=selected_page if isinstance(selected_page, int) else 0,
            ),
        )
        return

    if action == "tcat" and len(parts) == 4:
        try:
            template = _store().set_template_category(user_id, parts[2], parts[3])
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        data = await state.get_data()
        page = data.get("studio_template_page", 0)
        category_label = _template_category_label(template["category"], language)
        notice = (
            f"دسته «{category_label}» ثبت شد."
            if language == "fa"
            else f"Category set to “{category_label}”."
        )
        await _show_templates_page(
            message,
            user_id,
            language,
            page=page if isinstance(page, int) else 0,
            edit=True,
            state=state,
            notice=notice,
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

    if (
        action == "block-manage"
        and len(parts) in {4, 5}
        and parts[3].isdigit()
        and (len(parts) == 4 or parts[4].isdigit())
    ):
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        list_page = int(parts[4]) if len(parts) == 5 else 0
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        fa = language == "fa"
        block = draft["blocks"][index]
        buttons = []
        if block.get("type") == "list":
            buttons.append(
                [InlineKeyboardButton(
                    text="✏️ ویرایش موارد فهرست" if fa else "✏️ Edit list items",
                    callback_data=f"studio:block-list-edit:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        elif block.get("type") == "details":
            buttons.append(
                [InlineKeyboardButton(
                    text="✏️ ویرایش جزئیات" if fa else "✏️ Edit details",
                    callback_data=f"studio:details-edit:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        elif block.get("type") == "table":
            buttons.append(
                [InlineKeyboardButton(
                    text="▦ مدیریت جدول" if fa else "▦ Manage table",
                    callback_data=f"studio:tm:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        elif block.get("type") == "math":
            buttons.append(
                [InlineKeyboardButton(
                    text="✏️ ویرایش فرمول" if fa else "✏️ Edit formula",
                    callback_data=f"studio:math-edit:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        elif block.get("type") != "divider" and not isinstance(block.get("runs"), list):
            buttons.append(
                [InlineKeyboardButton(
                    text="✏️ ویرایش متن" if fa else "✏️ Edit text",
                    callback_data=f"studio:block-edit:{parts[2]}:{index}",
                    style="primary",
                )]
            )
        if block.get("type") == "quote":
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=("✍️ ویرایش منبع" if block.get("credit") else "➕ افزودن منبع")
                        if fa
                        else ("✍️ Edit credit" if block.get("credit") else "➕ Add credit"),
                        callback_data=f"studio:quote-credit-edit:{parts[2]}:{index}",
                        style="primary",
                    )
                ]
            )
            if block.get("credit"):
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text="🗑 حذف منبع" if fa else "🗑 Remove credit",
                            callback_data=f"studio:quote-credit-remove:{parts[2]}:{index}",
                            style="danger",
                        )
                    ]
                )
        if block.get("type") in {"paragraph", "heading", "footer"}:
            buttons.append(
                [InlineKeyboardButton(
                    text="➕ افزودن بخش با قالب جدید" if fa else "➕ Add formatted segment",
                    callback_data=f"studio:block-run-add:{parts[2]}:{index}",
                    style="success",
                )]
            )
            runs = block.get("runs")
            if isinstance(runs, list) and runs:
                buttons.append(
                    [InlineKeyboardButton(
                        text=(
                            f"🧩 مدیریت جداگانه قطعه‌ها ({len(runs)})"
                            if fa
                            else f"🧩 Manage individual segments ({len(runs)})"
                        ),
                        callback_data=f"studio:run-list:{parts[2]}:{index}:0",
                        style="primary",
                    )]
                )
        buttons.append(
            [
                InlineKeyboardButton(
                    text="⬆️ بالا" if fa else "⬆️ Move up",
                    callback_data=f"studio:block-move:{parts[2]}:{index}:up:{list_page}",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="⬇️ پایین" if fa else "⬇️ Move down",
                    callback_data=f"studio:block-move:{parts[2]}:{index}:down:{list_page}",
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
                callback_data=f"studio:block-list:{parts[2]}:{list_page}",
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
        button = draft["buttons"][index]
        button_type = button.get("type", "url")
        action_label_fa = {
            "url": "ویرایش مقصد URL",
            "login_url": "ویرایش آدرس ورود",
            "callback": "ویرایش Callback Data",
            "inline_query": "ویرایش عبارت Inline",
            "copy_text": "ویرایش متن کپی",
        }.get(button_type, "ویرایش مقدار")
        action_label_en = {
            "url": "Edit URL destination",
            "login_url": "Edit login URL",
            "callback": "Edit callback data",
            "inline_query": "Edit inline query",
            "copy_text": "Edit copied text",
        }.get(button_type, "Edit action value")
        enabled_label = (
            ("✅ فعال‌کردن دکمه" if button.get("disabled") else "⏸ غیرفعال‌کردن دکمه")
            if fa
            else ("✅ Enable button" if button.get("disabled") else "⏸ Disable button")
        )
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
                    text=action_label_fa if fa else action_label_en,
                    callback_data=f"studio:button-url-edit:{parts[2]}:{index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔀 تغییر نوع دکمه" if fa else "🔀 Change button type",
                    callback_data=f"studio:bte:{parts[2]}:{index}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text=enabled_label,
                    callback_data=f"studio:btd:{parts[2]}:{index}",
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

    if action in {"bta", "button-type"} and len(parts) == 4:
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message, language, "دکمه‌های پیام فعال نیستند.", "Message buttons are not enabled."
            )
            return
        draft_id, button_type = parts[2], parts[3]
        if button_type not in {"url", "callback", "login_url", "inline_query", "copy_text"}:
            await _send_prompt(message, language, "نوع دکمه معتبر نیست.", "Invalid button type.")
            return
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        await state.clear()
        await state.update_data(studio_draft_id=draft_id, studio_button_type=button_type)
        await state.set_state(RichMessageStudioStates.waiting_for_button_title)
        await _send_prompt(
            message,
            language,
            "عنوان دکمه را ارسال کن (حداکثر ۶۴ نویسه).",
            "Send the button label (up to 64 characters).",
        )
        return

    if action in {"bte", "button-type-edit"} and len(parts) == 4 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message, language, "ویرایش دکمه‌ها فعال نیست.", "Button editing is not enabled."
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        if draft is None or int(parts[3]) >= len(draft.get("buttons", [])):
            await _send_prompt(message, language, "دکمه پیدا نشد.", "Button not found.")
            return
        await message.answer_rich(
            rich_message=build_rich_message(
                "نوع جدید عملکرد دکمه را انتخاب کن."
                if language == "fa"
                else "Choose the new button action type.",
                language,
            ),
            reply_markup=_button_type_keyboard(
                parts[2], language, button_index=int(parts[3])
            ),
        )
        return

    if action in {"bts", "button-type-set"} and len(parts) == 5 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message, language, "ویرایش دکمه‌ها فعال نیست.", "Button editing is not enabled."
            )
            return
        draft_id = parts[2]
        index = int(parts[3])
        button_type = parts[4]
        draft = _store().get_draft(user_id, draft_id)
        if (
            draft is None
            or index >= len(draft.get("buttons", []))
            or button_type not in {
                "url", "callback", "login_url", "inline_query", "copy_text"
            }
        ):
            await _send_prompt(
                message,
                language,
                "دکمه یا نوع آن پیدا نشد.",
                "Button or type not found.",
            )
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=draft_id,
            studio_button_index=index,
            studio_button_type=button_type,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_button_url_update)
        prompt = _button_payload_prompt(button_type, language)
        await _send_prompt(message, language, prompt, prompt)
        return

    if action in {"btd", "button-disabled-toggle"} and len(parts) == 4 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_buttons"):
            await _send_prompt(
                message, language, "ویرایش دکمه‌ها فعال نیست.", "Button editing is not enabled."
            )
            return
        draft_id = parts[2]
        index = int(parts[3])
        draft = _store().get_draft(user_id, draft_id)
        if draft is None or index >= len(draft.get("buttons", [])):
            await _send_prompt(message, language, "دکمه پیدا نشد.", "Button not found.")
            return
        current_disabled = draft["buttons"][index].get("disabled", False)
        try:
            updated = _store().update_button(
                user_id, draft_id, index, disabled=not current_disabled
            )
            await _show_draft(message, updated, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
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
        button_type = data.get("studio_button_type", "url")
        button_payload = data.get("studio_button_payload")
        if (
            not isinstance(draft_id, str)
            or draft_id != parts[2]
            or not isinstance(title, str)
            or not isinstance(button_type, str)
            or not isinstance(button_payload, str)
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
            button_limit = _studio_button_limit(user_id)
            if button_limit < 1:
                raise RichMessageStudioLimitError(
                    "The active plan does not allow message buttons."
                )
            draft = _store().add_button(
                user_id,
                draft_id,
                title,
                style=_style_value(parts[3]),
                max_buttons=button_limit,
                button_type=button_type,
                payload=button_payload,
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

    if action in {"bs", "button-style-set"} and len(parts) == 5 and parts[3].isdigit():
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

    if (
        action == "block-move"
        and len(parts) in {5, 6}
        and parts[3].isdigit()
        and (len(parts) == 5 or parts[5].isdigit())
    ):
        try:
            draft = _store().move_block(user_id, parts[2], int(parts[3]), parts[4])
            if len(parts) == 6:
                await _show_block_list(message, draft, language, page=int(parts[5]))
            else:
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

    if action == "run-list" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        block_index = int(parts[3])
        page = int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if not isinstance(runs, list) or not runs or not _text_run_feature_allowed(user_id, block):
            await _send_prompt(
                message, language, "قطعه‌های مستقل این بخش در پلن فعلی قابل مدیریت نیستند.",
                "Individual segments in this block are not available on your current plan.",
            )
            return
        prompt = (
            f"قطعه‌ای را برای ویرایش، جابه‌جایی یا حذف انتخاب کن. تعداد کل: {len(runs)}"
            if language == "fa"
            else f"Choose a segment to edit, move, or delete. Total: {len(runs)}"
        )
        await message.answer_rich(
            rich_message=build_rich_message(f"<p>{html.escape(prompt)}</p>", language),
            reply_markup=_text_run_list_keyboard(parts[2], block_index, runs, language, page=page),
        )
        return

    if action == "run-manage" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        block_index, run_index = int(parts[3]), int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if not isinstance(runs, list) or run_index >= len(runs):
            await _send_prompt(message, language, "قطعه متن پیدا نشد.", "Text segment not found.")
            return
        run = runs[run_index]
        if not _text_run_feature_allowed(user_id, block, run):
            await _send_prompt(
                message, language, "مدیریت این قطعه در پلن فعلی فعال نیست.",
                "Managing this segment is not enabled for your current plan.",
            )
            return
        label = (
            "لینک‌دار" if "url" in run else "متن ساده" if not run.get("styles") else "قالب‌بندی‌شده"
        ) if language == "fa" else (
            "Linked" if "url" in run else "Plain text" if not run.get("styles") else "Formatted"
        )
        detail = f"{label} — {run.get('text', '')}"
        if "url" in run:
            detail += f"\nURL: {run['url']}"
        await message.answer_rich(
            rich_message=build_rich_message(f"<p>{html.escape(detail)}</p>", language),
            reply_markup=_text_run_manage_keyboard(parts[2], block_index, run_index, language),
        )
        return

    if action == "run-edit" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        block_index, run_index = int(parts[3]), int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if not isinstance(runs, list) or run_index >= len(runs):
            await _send_prompt(message, language, "قطعه متن پیدا نشد.", "Text segment not found.")
            return
        run = runs[run_index]
        if not _text_run_feature_allowed(user_id, block, run):
            await _send_prompt(
                message, language, "ویرایش این قطعه در پلن فعلی فعال نیست.",
                "Editing this segment is not enabled for your current plan.",
            )
            return
        await _begin_edit_formatted_run(
            message, state, parts[2], language, user_id, block_index, run_index
        )
        return

    if action == "run-move" and len(parts) == 6 and parts[3].isdigit() and parts[4].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        block_index, run_index = int(parts[3]), int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if (
            not isinstance(runs, list)
            or run_index >= len(runs)
            or not _text_run_feature_allowed(user_id, block, runs[run_index])
        ):
            await _send_prompt(
                message, language, "قطعه متن در دسترس نیست.", "Text segment is not available."
            )
            return
        direction = parts[5]
        target_index = (
            run_index - 1 if direction == "up"
            else run_index + 1 if direction == "down"
            else None
        )
        if (
            target_index is not None
            and 0 <= target_index < len(runs)
            and "url" in runs[target_index]
            and not _feature(user_id, "rich_message_advanced_blocks")
        ):
            await _send_prompt(
                message,
                language,
                "برای جابه‌جایی از کنار لینک داخل متن، دسترسی بلوک‌های پیشرفته لازم است.",
                "Moving a segment across an inline link requires advanced-block access.",
            )
            return
        try:
            updated = _store().move_text_run(
                user_id, parts[2], block_index, run_index, direction
            )
            await _show_draft(message, updated, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "run-delete" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        block_index, run_index = int(parts[3]), int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if (
            not isinstance(runs, list)
            or run_index >= len(runs)
            or not _text_run_feature_allowed(user_id, block, runs[run_index])
        ):
            await _send_prompt(
                message, language, "قطعه متن در دسترس نیست.", "Text segment is not available."
            )
            return
        if len(runs) == 1:
            await _send_prompt(
                message,
                language,
                (
                    "این بلوک باید حداقل یک قطعه داشته باشد؛ "
                    "برای حذف کامل متن، خود بلوک را حذف کن."
                ),
                (
                    "A text block must keep one segment. "
                    "Delete the whole block to remove all its text."
                ),
            )
            return
        confirm = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text=(
                        "بله، همین قطعه حذف شود"
                        if language == "fa"
                        else "Yes, delete this segment"
                    ),
                    callback_data=f"studio:run-delete-confirm:{parts[2]}:{block_index}:{run_index}",
                    style="danger",
                )],
                [InlineKeyboardButton(
                    text="انصراف" if language == "fa" else "Cancel",
                    callback_data=f"studio:run-manage:{parts[2]}:{block_index}:{run_index}",
                    style="primary",
                )],
            ]
        )
        await message.answer_rich(
            rich_message=build_rich_message(
                (
                    "فقط همین قطعه از متن حذف شود؟"
                    if language == "fa"
                    else "Delete only this text segment?"
                ),
                language,
            ),
            reply_markup=confirm,
        )
        return

    if (
        action == "run-delete-confirm"
        and len(parts) == 5
        and parts[3].isdigit()
        and parts[4].isdigit()
    ):
        draft = _store().get_draft(user_id, parts[2])
        block_index, run_index = int(parts[3]), int(parts[4])
        if draft is None or block_index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][block_index]
        runs = block.get("runs")
        if (
            not isinstance(runs, list)
            or run_index >= len(runs)
            or not _text_run_feature_allowed(user_id, block, runs[run_index])
        ):
            await _send_prompt(
                message, language, "قطعه متن در دسترس نیست.", "Text segment is not available."
            )
            return
        try:
            updated = _store().delete_text_run(user_id, parts[2], block_index, run_index)
            await _show_draft(message, updated, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "block-run-add" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][index]
        block_type = block.get("type")
        if block_type not in {"paragraph", "heading", "footer"}:
            await _send_prompt(
                message,
                language,
                "افزودن بخش قالب‌بندی‌شده فقط برای متن، تیتر و پاورقی فعال است.",
                "Formatted segments can only be added to paragraphs, headings, and footers.",
            )
            return
        required_feature = (
            "rich_message_text" if block_type == "paragraph"
            else "rich_message_advanced_blocks"
        )
        if not _feature(user_id, required_feature):
            await _send_prompt(
                message,
                language,
                "این قابلیت در پلن فعلی فعال نیست.",
                "This feature is not enabled for your plan.",
            )
            return
        await _begin_formatted_block(
            message,
            state,
            parts[2],
            language,
            block_type=block_type,
            mode="append",
            block_index=index,
            level=block.get("level", 3) if block_type == "heading" else None,
        )
        return

    if action == "block-list-edit" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if (
            draft is None
            or index >= len(draft.get("blocks", []))
            or draft["blocks"][index].get("type") != "list"
        ):
            await _send_prompt(message, language, "فهرست پیدا نشد.", "List block not found.")
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "فهرست در پلن فعلی فعال نیست.",
                "Lists are not enabled for your plan.",
            )
            return
        block = draft["blocks"][index]
        style = block.get("list_style", "bullet")
        await state.clear()
        await state.update_data(
            studio_draft_id=parts[2],
            studio_list_style=style,
            studio_list_edit_index=index,
            studio_list_ordered_type=block.get("ordered_type", "1"),
            studio_list_start=block.get("start", 1),
        )
        await state.set_state(RichMessageStudioStates.waiting_for_list_content)
        prompt = (
            (
                "موارد فهرست را دوباره بفرست؛ هر مورد در یک خط و "
                "برای زیرمجموعه دو فاصله ابتدای خط بگذار."
            )
            if language == "fa"
            else "Send the list items again, one per line. Indent nested items with two spaces."
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "details-edit" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if (
            draft is None
            or index >= len(draft.get("blocks", []))
            or draft["blocks"][index].get("type") != "details"
        ):
            await _send_prompt(message, language, "جزئیات پیدا نشد.", "Details block not found.")
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message,
                language,
                "جزئیات بازشونده در پلن فعلی فعال نیست.",
                "Details blocks are not enabled for your plan.",
            )
            return
        block = draft["blocks"][index]
        await state.clear()
        await state.update_data(
            studio_draft_id=parts[2],
            studio_details_edit_index=index,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_details_summary)
        prompt = (
            f"عنوان نمایشی جدید را ارسال کن (۱ تا ۱۲۰ نویسه).\nعنوان فعلی: {block['summary']}"
            if language == "fa"
            else f"Send the new summary (1–120 characters).\nCurrent: {block['summary']}"
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "quote-credit-edit" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "نقل‌قول پیدا نشد.", "Quotation not found.")
            return
        block = draft["blocks"][index]
        if block.get("type") != "quote":
            await _send_prompt(
                message,
                language,
                "این بخش نقل‌قول نیست.",
                "This block is not a quotation.",
            )
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "نقل‌قول‌ها در پلن فعلی فعال نیستند.",
                "Quotations are not enabled for your plan."
            )
            return
        await state.clear()
        await state.update_data(studio_draft_id=parts[2], studio_block_index=index)
        await state.set_state(RichMessageStudioStates.waiting_for_quote_credit_update)
        prompt = (
            "نام گوینده یا منبع را ارسال کن (۱ تا ۱۲۰ نویسه)."
            if language == "fa"
            else "Send the author or source credit (1–120 characters)."
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "quote-credit-remove" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "نقل‌قول پیدا نشد.", "Quotation not found.")
            return
        block = draft["blocks"][index]
        if block.get("type") != "quote":
            await _send_prompt(
                message,
                language,
                "این بخش نقل‌قول نیست.",
                "This block is not a quotation.",
            )
            return
        updated_block = {
            "type": "quote",
            "text": block["text"],
            "quote_style": block.get("quote_style", "standard"),
        }
        try:
            updated = _store().update_block(user_id, parts[2], index, updated_block)
        except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await _show_draft(message, updated, language, user_id=user_id)
        return

    if action == "math-edit" and len(parts) == 4 and parts[3].isdigit():
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "فرمول‌های ریاضی در پلن فعلی فعال نیستند.",
                "Math formulas are not enabled for your plan."
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "فرمول پیدا نشد.", "Formula not found.")
            return
        block = draft["blocks"][index]
        if block.get("type") != "math":
            await _send_prompt(
                message,
                language,
                "این بخش فرمول نیست.",
                "This block is not a formula.",
            )
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=parts[2],
            studio_math_mode=block.get("math_mode", "block"),
            studio_math_edit_index=index,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_math_expression)
        prompt = (
            "فرمول LaTeX جدید را بدون علامت‌های $ ارسال کن.\n"
            r"نمونه: \frac{-b \pm \sqrt{b^2-4ac}}{2a}"
            if language == "fa"
            else "Send the new LaTeX expression without $ delimiters.\n"
            r"Example: \frac{-b \pm \sqrt{b^2-4ac}}{2a}"
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "block-edit" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        block = draft["blocks"][index]
        if block.get("type") == "details":
            await _send_prompt(
                message,
                language,
                "برای ویرایش این بخش از گزینه «ویرایش جزئیات» استفاده کن.",
                "Use the Edit details action to update this block.",
            )
            return
        if block.get("type") == "math":
            await _send_prompt(
                message,
                language,
                "برای ویرایش فرمول از گزینه «ویرایش فرمول» استفاده کن.",
                "Use the Edit formula action to update this block.",
            )
            return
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

    if (
        action == "block-delete"
        and len(parts) in {4, 5}
        and parts[3].isdigit()
        and (len(parts) == 4 or parts[4].isdigit())
    ):
        draft = _store().get_draft(user_id, parts[2])
        index = int(parts[3])
        list_page = int(parts[4]) if len(parts) == 5 else 0
        if draft is None or index >= len(draft.get("blocks", [])):
            await _send_prompt(message, language, "بخش پیام پیدا نشد.", "Message block not found.")
            return
        fa = language == "fa"
        confirm = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(
                    text="بله، حذف شود" if fa else "Yes, delete",
                    callback_data=f"studio:block-delete-confirm:{parts[2]}:{index}:{list_page}",
                    style="danger",
                )],
                [InlineKeyboardButton(
                    text="انصراف" if fa else "Cancel",
                    callback_data=f"studio:block-list:{parts[2]}:{list_page}",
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

    if (
        action == "block-delete-confirm"
        and len(parts) in {4, 5}
        and parts[3].isdigit()
        and (len(parts) == 4 or parts[4].isdigit())
    ):
        try:
            draft = _store().delete_block(user_id, parts[2], int(parts[3]))
            if len(parts) == 5:
                await _show_block_list(message, draft, language, page=int(parts[4]))
            else:
                await _show_draft(message, draft, language, user_id=user_id)
        except (ValueError, RichMessageDraftNotFound) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
        return

    if action == "list-type" and len(parts) == 4:
        draft_id, choice = parts[2], parts[3]
        draft = _store().get_draft(user_id, draft_id)
        if draft is None:
            await _send_prompt(
                message, language, "پیش‌نویس در دسترس نیست.", "Draft is not available."
            )
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "فهرست در پلن فعلی فعال نیست.",
                "Lists are not enabled for your plan.",
            )
            return
        style = "ordered" if choice.startswith("ordered-") else choice
        if style not in {"bullet", "ordered", "checklist"}:
            await _send_prompt(message, language, "نوع فهرست نامعتبر است.", "Invalid list type.")
            return
        ordered_type = choice.split("-", 1)[1] if style == "ordered" else "1"
        if ordered_type not in {"1", "a", "A", "i", "I"}:
            await _send_prompt(
                message, language, "نوع شماره‌گذاری نامعتبر است.", "Invalid numbering style."
            )
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=draft_id,
            studio_list_style=style,
            studio_list_edit_index=None,
            studio_list_ordered_type=ordered_type,
            studio_list_start=1,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_list_content)
        prompt = (
            "هر مورد را در یک خط ارسال کن. برای زیرمجموعه، دو فاصله ابتدای خط بگذار. "
            "در چک‌لیست از [x] برای انجام‌شده و [ ] برای انجام‌نشده استفاده کن."
            if language == "fa"
            else "Send one item per line. Indent nested items with two spaces. "
            "In checklists, use [x] for completed and [ ] for pending items."
        )
        await _send_prompt(message, language, prompt, prompt)
        return

    if action == "math-mode" and len(parts) == 4 and parts[3] in {"inline", "block"}:
        draft_id, math_mode = parts[2], parts[3]
        if _store().get_draft(user_id, draft_id) is None:
            await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
            return
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await _send_prompt(
                message, language, "فرمول‌های ریاضی در پلن فعلی فعال نیستند.",
                "Math formulas are not enabled for your plan."
            )
            return
        await state.clear()
        await state.update_data(
            studio_draft_id=draft_id,
            studio_math_mode=math_mode,
            studio_math_edit_index=None,
        )
        await state.set_state(RichMessageStudioStates.waiting_for_math_expression)
        prompt = (
            "فرمول LaTeX را بدون علامت‌های $ ارسال کن.\n"
            r"نمونه: \frac{-b \pm \sqrt{b^2-4ac}}{2a}" + "\n"
            "حداکثر ۲۰۴۸ نویسه. برای فرمول درون‌خطی، آن را در یک خط بنویس."
            if language == "fa"
            else "Send the LaTeX expression without $ delimiters.\n"
            r"Example: \frac{-b \pm \sqrt{b^2-4ac}}{2a}" + "\n"
            "Maximum 2,048 characters. Inline formulas must use one line."
        )
        await _send_prompt(message, language, prompt, prompt)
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
        if block_type not in {
            "paragraph", "heading", "quote", "code", "footer", "link",
            "button", "list", "details", "table", "math",
        }:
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
        if block_type in {
            "heading",
            "quote",
            "code",
            "footer",
            "link",
            "list",
            "details",
            "table",
            "math",
        } and not _feature(user_id, "rich_message_advanced_blocks"):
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
            current_buttons = draft.get("buttons", [])
            button_limit = _studio_button_limit(user_id)
            if not isinstance(current_buttons, list) or len(current_buttons) >= button_limit:
                await _send_prompt(
                    message,
                    language,
                    f"سهمیه دکمه‌های این پلن تکمیل شده است ({button_limit}).",
                    f"This plan's message-button limit has been reached ({button_limit}).",
                )
                return
            await state.clear()
            await message.edit_text(
                "نوع عملکرد دکمه را انتخاب کن."
                if language == "fa"
                else "Choose the button action type.",
                reply_markup=_button_type_keyboard(draft_id, language),
            )
            return

        if block_type == "paragraph":
            await _begin_formatted_block(
                message, state, draft_id, language, block_type="paragraph"
            )
            return
        if block_type == "heading":
            await _begin_heading_size_selection(message, state, draft_id, language)
            return
        if block_type == "quote":
            await _begin_quote_style_selection(message, state, draft_id, language)
            return
        if block_type == "footer":
            await _begin_formatted_block(
                message, state, draft_id, language, block_type="footer"
            )
            return
        if block_type == "list":
            await message.edit_text(
                "نوع فهرست را انتخاب کن." if language == "fa" else "Choose a list type.",
                reply_markup=_list_type_keyboard(draft_id, language),
            )
            return
        if block_type == "details":
            await state.clear()
            await state.update_data(studio_draft_id=draft_id, studio_details_edit_index=None)
            await state.set_state(RichMessageStudioStates.waiting_for_details_summary)
            prompt = (
                "عنوانی را که همیشه دیده می‌شود ارسال کن (۱ تا ۱۲۰ نویسه)."
                if language == "fa"
                else "Send the summary that will always remain visible (1–120 characters)."
            )
            await _send_prompt(message, language, prompt, prompt)
            return
        if block_type == "math":
            prompt = (
                "نوع نمایش فرمول را انتخاب کن."
                if language == "fa"
                else "Choose the formula display mode."
            )
            await message.edit_text(
                prompt,
                reply_markup=_math_mode_keyboard(draft_id, language),
            )
            return
        if block_type == "table":
            await state.clear()
            await state.update_data(studio_draft_id=draft_id)
            await state.set_state(RichMessageStudioStates.waiting_for_table_content)
            prompt = (
                "جدول را به‌صورت متن ساده ارسال کن: هر سطر در یک خط و خانه‌ها با | جدا شوند. "
                "سطر اول به‌عنوان سرستون ساخته می‌شود.\n"
                "نمونه:\nنام | قیمت | وضعیت\nپلن پایه | ۹۹ | فعال\nپلن ویژه | ۱۹۹ | پیشنهاد"
                if language == "fa"
                else "Send the table as plain text: one row per line and cells separated by |. "
                "The first row becomes the header row.\n"
                "Example:\nName | Price | Status\nBasic | 99 | Active\nPro | 199 | Featured"
            )
            await _send_prompt(message, language, prompt, prompt)
            return

        await state.clear()
        await state.update_data(studio_draft_id=draft_id, studio_block_type=block_type)
        await state.set_state(RichMessageStudioStates.waiting_for_block_text)
        prompts = {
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
            await message.answer_rich(
                rich_message=build_rich_message(
                    _preview_review_report(draft, language), language
                ),
                reply_markup=_preview_review_keyboard(draft["id"], language),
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
        await _show_publish_channel_picker(
            message, parts[2], user_id, language
        )
        return

    if action == "pubpage" and len(parts) == 4 and parts[3].isdigit():
        draft = _store().get_draft(user_id, parts[2])
        if (
            draft is None
            or not _feature(user_id, "rich_message_preview")
            or not _draft_entitlements_allow(user_id, draft)
            or not _store().has_current_preview(user_id, parts[2])
        ):
            await _send_prompt(
                message,
                language,
                "پیش‌نویس یا پیش‌نمایش معتبر نیست؛ ابتدا آخرین نسخه را پیش‌نمایش بگیر.",
                "The draft or preview is no longer current. Preview the latest revision first.",
            )
            return
        await _show_publish_channel_picker(
            message,
            parts[2],
            user_id,
            language,
            page=int(parts[3]),
            edit=True,
        )
        return

    if action == "pub" and len(parts) == 4:
        try:
            chat_id = int(parts[3])
        except ValueError:
            await _send_prompt(
                message, language, "شناسه مقصد معتبر نیست.", "The selected destination is invalid."
            )
            return
        available_channels = _valid_publish_channels(
            ChannelOwnershipStore().list_for_user(user_id)
        )
        selected = next(
            (item for item in available_channels if item["chat_id"] == chat_id),
            None,
        )
        if selected is None:
            await _send_prompt(
                message,
                language,
                "این کانال در فهرست کانال‌های مجاز Q Diamond شما نیست.",
                "This channel is not in your authorized Q Diamond channel list.",
            )
            return
        draft = _store().get_draft(user_id, parts[2])
        if (
            draft is None
            or not _feature(user_id, "rich_message_preview")
            or not _draft_entitlements_allow(user_id, draft)
            or not _store().has_current_preview(user_id, parts[2])
        ):
            await _send_prompt(
                message,
                language,
                "پیش‌نویس یا پیش‌نمایش معتبر نیست؛ ابتدا آخرین نسخه را پیش‌نمایش بگیر.",
                "The draft or preview is no longer current. Preview the latest revision first.",
            )
            return
        title = html.escape(selected["title"])
        username = selected["username"]
        suffix = f" (@{html.escape(username)})" if username else ""
        confirmation = (
            f"پیام با عنوان «{html.escape(str(draft.get('title', '')))}» در کانال "
            f"<b>{title}</b>{suffix} منتشر شود؟"
            if language == "fa"
            else (
                f"Publish “{html.escape(str(draft.get('title', '')))}” to "
                f"<b>{title}</b>{suffix}?"
            )
        )
        await message.answer_rich(
            rich_message=build_rich_message(f"<p>{confirmation}</p>", language),
            reply_markup=_publish_confirmation_keyboard(parts[2], chat_id, language),
        )
        return

    if action == "pb" and len(parts) == 3:
        draft = _store().get_draft(user_id, parts[2])
        if (
            draft is None
            or not _feature(user_id, "rich_message_preview")
            or not _draft_entitlements_allow(user_id, draft)
            or not _store().has_current_preview(user_id, parts[2])
        ):
            await _send_prompt(
                message,
                language,
                "پیش‌نویس یا پیش‌نمایش معتبر نیست؛ ابتدا آخرین نسخه را پیش‌نمایش بگیر.",
                "The draft or preview is no longer current. Preview the latest revision first.",
            )
            return
        await _show_publish_channel_picker(message, parts[2], user_id, language)
        return

    if action == "pc" and len(parts) == 4:
        try:
            chat_id = int(parts[3])
        except ValueError:
            await _send_prompt(
                message, language, "شناسه مقصد معتبر نیست.", "The selected destination is invalid."
            )
            return
        available_ids = {
            item["chat_id"]
            for item in _valid_publish_channels(ChannelOwnershipStore().list_for_user(user_id))
        }
        if chat_id >= 0 or chat_id not in available_ids:
            await _send_prompt(
                message,
                language,
                "این کانال در فهرست کانال‌های مجاز Q Diamond شما نیست.",
                "This channel is not in your authorized Q Diamond channel list.",
            )
            return
        await _publish_studio_draft_to_channel(
            message, state, user_id, parts[2], chat_id, language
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

    if action in {"template-rename", "template-duplicate"} and len(parts) == 4:
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها فعال نیست.",
                "Template management is not enabled.",
            )
            return
        template = _store().get_template(user_id, parts[2])
        if template is None:
            await _send_prompt(
                message,
                language,
                "قالب پیدا نشد.",
                "Template not found.",
            )
            return
        await state.update_data(
            studio_template_id=parts[2],
            studio_template_page=max(0, int(parts[3])) if parts[3].isdigit() else 0,
        )
        if action == "template-rename":
            await state.set_state(RichMessageStudioStates.waiting_for_template_rename)
            await _send_prompt(
                message,
                language,
                "نام جدید قالب را ارسال کن (۲ تا ۸۰ نویسه).",
                "Send the new template name (2–80 characters).",
            )
        else:
            await state.set_state(RichMessageStudioStates.waiting_for_template_duplicate_title)
            await _send_prompt(
                message,
                language,
                "نام قالب کپی‌شده را ارسال کن (۲ تا ۸۰ نویسه).",
                "Send a name for the duplicate template (2–80 characters).",
            )
        return

    if action == "template-delete" and len(parts) in {3, 4}:
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها فعال نیست.",
                "Template management is not enabled.",
            )
            return
        template = _store().get_template(user_id, parts[2])
        if template is None:
            await _send_prompt(
                message,
                language,
                "قالب پیدا نشد.",
                "Template not found.",
            )
            return
        page = (
            max(0, int(parts[3]))
            if len(parts) == 4 and parts[3].isdigit()
            else 0
        )
        confirmation = _template_delete_confirmation_keyboard(parts[2], page, language)
        await message.answer_rich(
            rich_message=build_rich_message(
                "<p>این قالب حذف شود؟ پیش‌نویس‌هایی که قبلاً از آن ساخته شده‌اند باقی می‌مانند.</p>"
                if language == "fa"
                else (
                    "<p>Delete this template? Drafts already created from it will "
                    "remain unchanged.</p>"
                ),
                language,
            ),
            reply_markup=confirmation,
        )
        return

    if action == "template-delete-yes" and len(parts) == 4:
        if not _feature(user_id, "rich_message_templates"):
            await _send_prompt(
                message,
                language,
                "مدیریت قالب‌ها فعال نیست.",
                "Template management is not enabled.",
            )
            return
        deleted = _store().delete_template(user_id, parts[2])
        await _show_templates_page(
            message,
            user_id,
            language,
            page=max(0, int(parts[3])) if parts[3].isdigit() else 0,
            state=state,
            notice=(
                "قالب حذف شد." if deleted else "قالب پیدا نشد."
            ) if language == "fa" else (
                "Template deleted." if deleted else "Template not found."
            ),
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
                **(
                    {"level": existing.get("level", 3)}
                    if existing.get("type") == "heading"
                    else {}
                ),
                **({"url": existing["url"]} if existing.get("type") == "link" else {}),
                **(
                    {
                        "quote_style": existing.get("quote_style", "standard"),
                        **({"credit": existing["credit"]} if existing.get("credit") else {}),
                    }
                    if existing.get("type") == "quote"
                    else {}
                ),
            },
        )
    except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, updated, language, user_id=user_id)


def _persist_formatted_segment(
    user_id: int,
    data: dict[str, Any],
    text: str,
    *,
    url: str | None = None,
) -> dict[str, Any]:
    draft_id = data.get("studio_draft_id")
    block_type = data.get("studio_pending_type")
    mode = data.get("studio_pending_mode")
    styles = data.get("studio_pending_styles", [])
    block_index = data.get("studio_pending_block_index")
    level = data.get("studio_pending_level")
    if (
        not isinstance(draft_id, str)
        or block_type not in {"paragraph", "heading", "footer"}
        or mode not in {"create", "append", "update"}
        or not isinstance(styles, list)
    ):
        raise ValueError("The formatted segment details are incomplete.")

    if mode == "create":
        run: dict[str, Any] = {"text": text, "styles": styles}
        if url is not None:
            run["url"] = url
        block: dict[str, Any] = {"type": block_type, "runs": [run]}
        if block_type == "heading":
            if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 6:
                raise ValueError("A valid heading level (H1–H6) is required.")
            block["level"] = level
        return _store().add_block(user_id, draft_id, block)

    if isinstance(block_index, bool) or not isinstance(block_index, int) or block_index < 0:
        raise ValueError("The target text block is invalid.")
    if mode == "update":
        run_index = data.get("studio_pending_run_index")
        if isinstance(run_index, bool) or not isinstance(run_index, int) or run_index < 0:
            raise ValueError("The target text segment is invalid.")
        run: dict[str, Any] = {"text": text, "styles": styles}
        if url is not None:
            run["url"] = url
        return _store().update_text_run(
            user_id, draft_id, block_index, run_index, run
        )
    return _store().append_text_run(
        user_id,
        draft_id,
        block_index,
        text,
        styles,
        url=url,
    )


@router.message(RichMessageStudioStates.waiting_for_formatted_run_text)
async def receive_formatted_run_text(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    block_type = data.get("studio_pending_type")
    mode = data.get("studio_pending_mode")
    styles = data.get("studio_pending_styles", [])
    required_feature = (
        "rich_message_text" if block_type == "paragraph"
        else "rich_message_advanced_blocks"
    )
    if (
        not isinstance(draft_id, str)
        or block_type not in {"paragraph", "heading", "footer"}
        or mode not in {"create", "append", "update"}
        or not isinstance(styles, list)
        or not _feature(user_id, required_feature)
        or _store().get_draft(user_id, draft_id) is None
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "وضعیت ساخت متن معتبر نیست یا پلن اجازه آن را نمی‌دهد.",
            "The text editor state is invalid or not enabled for your plan.",
        )
        return

    if data.get("studio_pending_link") is True:
        if not _feature(user_id, "rich_message_advanced_blocks"):
            await state.clear()
            await _send_prompt(
                message,
                language,
                "لینک داخل متن در پلن فعلی فعال نیست.",
                "Inline text links are not enabled for your plan.",
            )
            return
        try:
            validate_studio_run({"text": message.text, "styles": styles})
        except (TypeError, ValueError) as exc:
            await _send_prompt(message, language, str(exc), str(exc))
            return
        await state.update_data(studio_pending_text=message.text)
        await state.set_state(RichMessageStudioStates.waiting_for_formatted_run_url)
        await _send_prompt(
            message,
            language,
            "آدرس کامل مقصد این قطعه از متن را ارسال کن (HTTP، HTTPS یا Telegram).",
            "Send the full destination URL for this text segment (HTTP, HTTPS, or Telegram).",
        )
        return

    try:
        draft = _persist_formatted_segment(user_id, data, message.text)
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return

    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_formatted_run_url)
async def receive_formatted_run_url(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    text = data.get("studio_pending_text")
    if (
        not isinstance(text, str)
        or data.get("studio_pending_link") is not True
        or not isinstance(data.get("studio_draft_id"), str)
        or not _feature(user_id, "rich_message_advanced_blocks")
    ):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "اطلاعات لینک ناقص است یا پلن اجازه افزودن آن را نمی‌دهد.",
            "The link details are incomplete or not enabled for your plan.",
        )
        return

    try:
        draft = _persist_formatted_segment(user_id, data, text, url=message.text)
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return

    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_list_content)
async def receive_list_content(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    list_style = data.get("studio_list_style")
    edit_index = data.get("studio_list_edit_index")
    if (
        not isinstance(draft_id, str)
        or list_style not in {"bullet", "ordered", "checklist"}
        or (
            edit_index is not None
            and (isinstance(edit_index, bool) or not isinstance(edit_index, int))
        )
    ):
        await state.clear()
        await _send_prompt(
            message, language, "وضعیت ویرایش فهرست معتبر نیست؛ دوباره /studio را باز کن.",
            "The list editor state is invalid. Open /studio again.",
        )
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message, language, "فهرست در پلن فعلی فعال نیست.",
            "Lists are not enabled for your plan.",
        )
        return
    try:
        items = parse_studio_list_text(message.text, list_style)
        block = {
            "type": "list",
            "list_style": list_style,
            "items": items,
        }
        if list_style == "ordered":
            ordered_type = data.get("studio_list_ordered_type", "1")
            start = data.get("studio_list_start", 1)
            block["ordered_type"] = ordered_type
            block["start"] = start
        if edit_index is None:
            draft = _store().add_block(user_id, draft_id, block)
        else:
            draft = _store().update_block(user_id, draft_id, edit_index, block)
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_table_content)
async def receive_table_content(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    if not isinstance(draft_id, str) or _store().get_draft(user_id, draft_id) is None:
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message, language, "جدول در پلن فعلی فعال نیست.",
            "Tables are not enabled for your plan.",
        )
        return
    try:
        table = parse_studio_table_text(message.text)
        draft = _store().add_block(user_id, draft_id, table)
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    block_index = len(draft.get("blocks", [])) - 1
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)
    await _show_table_manager(
        message, user_id, draft_id, block_index, language, edit=False
    )


@router.message(RichMessageStudioStates.waiting_for_table_cell_text)
async def receive_table_cell_text(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    block_index = data.get("studio_table_block_index")
    row_index = data.get("studio_table_row_index")
    column_index = data.get("studio_table_column_index")
    if (
        not isinstance(draft_id, str)
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (block_index, row_index, column_index)
        )
    ):
        await state.clear()
        await _send_prompt(
            message, language, "وضعیت ویرایش خانه معتبر نیست.",
            "The cell editor state is invalid.",
        )
        return
    pair = _owned_table(user_id, draft_id, block_index)
    if pair is None or _table_cell_is_covered(pair[1], row_index, column_index):
        await state.clear()
        await _send_prompt(
            message, language, "خانه جدول در دسترس نیست.",
            "Table cell is not available.",
        )
        return
    value = message.text.strip()
    if len(value) > 1000:
        await _send_prompt(
            message, language, "متن خانه نباید بیشتر از ۱۰۰۰ نویسه باشد.",
            "Cell text cannot exceed 1,000 characters.",
        )
        return
    try:
        _mutate_table(
            user_id, draft_id, block_index,
            lambda table: table["rows"][row_index][column_index].__setitem__("text", value),
        )
    except (IndexError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_table_cell(
        message, user_id, draft_id, block_index, row_index, column_index, language
    )


@router.message(RichMessageStudioStates.waiting_for_table_caption)
async def receive_table_caption(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    block_index = data.get("studio_table_block_index")
    if (
        not isinstance(draft_id, str)
        or isinstance(block_index, bool)
        or not isinstance(block_index, int)
    ):
        await state.clear()
        await _send_prompt(
            message, language, "وضعیت عنوان جدول معتبر نیست.",
            "The table caption state is invalid.",
        )
        return
    if _owned_table(user_id, draft_id, block_index) is None:
        await state.clear()
        await _send_prompt(message, language, "جدول پیدا نشد.", "Table not found.")
        return
    caption = "" if message.text.strip() == "-" else message.text.strip()
    if len(caption) > 200:
        await _send_prompt(
            message, language, "عنوان جدول نباید بیشتر از ۲۰۰ نویسه باشد.",
            "Table caption cannot exceed 200 characters.",
        )
        return
    try:
        _mutate_table(
            user_id, draft_id, block_index,
            lambda table: (
                table.pop("caption", None)
                if not caption else table.__setitem__("caption", caption)
            ),
        )
    except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_table_manager(
        message, user_id, draft_id, block_index, language, edit=False
    )


@router.message(RichMessageStudioStates.waiting_for_details_summary)
async def receive_details_summary(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    summary = message.text.strip()
    if not isinstance(draft_id, str) or _store().get_draft(user_id, draft_id) is None:
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "جزئیات بازشونده در پلن فعلی فعال نیست.",
            "Details blocks are not enabled for your plan.",
        )
        return
    if not 1 <= len(summary) <= 120:
        await _send_prompt(
            message,
            language,
            "عنوان باید ۱ تا ۱۲۰ نویسه باشد.",
            "The summary must contain 1–120 characters.",
        )
        return
    await state.update_data(studio_pending_details_summary=summary)
    await state.set_state(RichMessageStudioStates.waiting_for_details_body)
    prompt = (
        (
            "متن داخل بخش بازشونده را ارسال کن (۱ تا ۵۰۰۰ نویسه). "
            "برای چند پاراگراف، بین آن‌ها یک خط خالی بگذار."
        )
        if language == "fa"
        else (
            "Send the expandable content (1–5,000 characters). "
            "Separate paragraphs with a blank line."
        )
    )
    await _send_prompt(message, language, prompt, prompt)


@router.message(RichMessageStudioStates.waiting_for_details_body)
async def receive_details_body(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    body = message.text.strip()
    if not isinstance(draft_id, str) or _store().get_draft(user_id, draft_id) is None:
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "جزئیات بازشونده در پلن فعلی فعال نیست.",
            "Details blocks are not enabled for your plan.",
        )
        return
    if not 1 <= len(body) <= 5000:
        await _send_prompt(
            message,
            language,
            "متن جزئیات باید ۱ تا ۵۰۰۰ نویسه باشد.",
            "Details content must contain 1–5,000 characters.",
        )
        return
    await state.update_data(studio_pending_details_body=body)
    await state.set_state(RichMessageStudioStates.choosing_details_open)
    prompt = (
        "وضعیت اولیه این بخش را انتخاب کن؛ آیا هنگام نمایش پیام باز باشد؟"
        if language == "fa"
        else "Choose the initial state. Should this section be expanded when the message is shown?"
    )
    await message.answer(prompt, reply_markup=_details_open_keyboard(draft_id, language))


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
    if block_type == "quote":
        quote_style = data.get("studio_pending_quote_style", "standard")
        if quote_style not in {"standard", "expandable", "pullquote"}:
            await state.clear()
            await _send_prompt(
                message, language, "نوع نقل‌قول معتبر نیست.", "The quotation style is invalid."
            )
            return
        if not message.text.strip() or len(message.text) > 5000:
            await _send_prompt(
                message,
                language,
                "متن نقل‌قول باید ۱ تا ۵۰۰۰ نویسه باشد.",
                "Quotation text must contain 1–5,000 characters.",
            )
            return
        await state.update_data(studio_pending_quote_text=message.text)
        await state.set_state(RichMessageStudioStates.waiting_for_quote_credit)
        prompt = (
            "نام گوینده یا منبع را بفرست؛ اگر نمی‌خواهی منبع نمایش داده شود، "
            "«بدون منبع» را انتخاب کن."
            if language == "fa"
            else "Send the author/source credit, or choose Skip credit to omit it."
        )
        await message.answer(prompt, reply_markup=_quote_credit_skip_keyboard(draft_id, language))
        return

    try:
        draft = _store().add_block(user_id, draft_id, {"type": block_type, "text": message.text})
    except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_math_expression)
async def receive_math_expression(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    math_mode = data.get("studio_math_mode", "block")
    edit_index = data.get("studio_math_edit_index")
    if not isinstance(draft_id, str) or _store().get_draft(user_id, draft_id) is None:
        await state.clear()
        await _send_prompt(message, language, "پیش‌نویس پیدا نشد.", "Draft not found.")
        return
    if not _feature(user_id, "rich_message_advanced_blocks"):
        await state.clear()
        await _send_prompt(
            message, language, "فرمول‌های ریاضی در پلن فعلی فعال نیستند.",
            "Math formulas are not enabled for your plan."
        )
        return
    try:
        expression = validate_studio_math_expression(message.text, math_mode)
        if edit_index is None:
            updated = _store().add_block(
                user_id,
                draft_id,
                {"type": "math", "math_mode": math_mode, "expression": expression},
            )
        else:
            if isinstance(edit_index, bool) or not isinstance(edit_index, int) or edit_index < 0:
                raise ValueError("Invalid formula block index.")
            updated = _store().update_block(
                user_id,
                draft_id,
                edit_index,
                {"type": "math", "math_mode": math_mode, "expression": expression},
            )
    except (TypeError, ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, updated, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_quote_credit)
async def receive_quote_credit(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    credit = message.text.strip()
    language = _language(message.from_user.id)
    if not 1 <= len(credit) <= 120:
        await _send_prompt(
            message,
            language,
            "منبع باید ۱ تا ۱۲۰ نویسه باشد؛ یا گزینه بدون منبع را انتخاب کن.",
            "Credit must contain 1–120 characters, or choose Skip credit.",
        )
        return
    await _finish_pending_quote(
        message, state, message.from_user.id, language, credit=credit
    )


@router.message(RichMessageStudioStates.waiting_for_quote_credit_update)
async def receive_updated_quote_credit(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    credit = message.text.strip()
    if not 1 <= len(credit) <= 120:
        await _send_prompt(
            message,
            language,
            "منبع باید ۱ تا ۱۲۰ نویسه باشد.",
            "Credit must contain 1–120 characters.",
        )
        return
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
        await _send_prompt(message, language, "نقل‌قول پیدا نشد.", "Quotation not found.")
        return
    block = draft["blocks"][block_index]
    if block.get("type") != "quote":
        await state.clear()
        await _send_prompt(
            message,
            language,
            "این بخش نقل‌قول نیست.",
            "This block is not a quotation.",
        )
        return
    try:
        updated = _store().update_block(
            user_id,
            draft_id,
            block_index,
            {
                "type": "quote",
                "text": block["text"],
                "quote_style": block.get("quote_style", "standard"),
                "credit": credit,
            },
        )
    except (ValueError, RichMessageDraftNotFound, RichMessageStudioLimitError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, updated, language, user_id=user_id)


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
    data = await state.get_data()
    button_type = data.get("studio_button_type", "url")
    if button_type not in {"url", "callback", "login_url", "inline_query", "copy_text"}:
        await state.clear()
        await _send_prompt(message, language, "نوع دکمه معتبر نیست.", "Invalid button type.")
        return
    await state.update_data(studio_button_title=title)
    await state.set_state(RichMessageStudioStates.waiting_for_button_url)
    prompt = _button_payload_prompt(button_type, language)
    await _send_prompt(message, language, prompt, prompt)


@router.message(RichMessageStudioStates.waiting_for_button_url)
async def receive_button_url(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    draft_id = data.get("studio_draft_id")
    title = data.get("studio_button_title")
    button_type = data.get("studio_button_type", "url")
    if (
        not isinstance(draft_id, str)
        or not isinstance(title, str)
        or button_type not in {"url", "callback", "login_url", "inline_query", "copy_text"}
    ):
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
        validate_studio_button(
            {
                "text": title,
                "type": button_type,
                "style": None,
                "disabled": False,
                **({
                    "url": message.text,
                } if button_type in {"url", "login_url"} else {
                    "callback_data": message.text,
                } if button_type == "callback" else {
                    "switch_inline_query": message.text,
                } if button_type == "inline_query" else {
                    "copy_text": message.text,
                }),
            }
        )
    except (TypeError, ValueError, KeyError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.update_data(studio_button_payload=message.text.strip())
    await state.set_state(RichMessageStudioStates.waiting_for_button_style)
    await message.answer_rich(
        rich_message=build_rich_message(
            "ظاهر دکمه را انتخاب کن." if language == "fa" else "Choose the button appearance.",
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
    data = await state.get_data()
    button_type = data.get("studio_button_type")
    if not isinstance(button_type, str):
        current = _store().get_draft(user_id, draft_id)
        if current is None or index >= len(current.get("buttons", [])):
            await _send_prompt(message, language, "دکمه پیدا نشد.", "Button not found.")
            return
        button_type = current["buttons"][index].get("type", "url")
    try:
        draft = _store().update_button(
            user_id,
            draft_id,
            index,
            button_type=button_type,
            payload=message.text,
        )
    except (TypeError, ValueError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.clear()
    await _show_draft(message, draft, language, user_id=user_id)


@router.message(RichMessageStudioStates.waiting_for_template_search)
async def receive_template_search(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    query = " ".join(message.text.split())
    if not query or len(query) > 64:
        await _send_prompt(
            message,
            language,
            "عبارت جست‌وجو باید بین ۱ تا ۶۴ نویسه باشد.",
            "Search phrase must contain 1–64 characters.",
        )
        return
    if not _feature(user_id, "rich_message_templates"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "مدیریت قالب‌ها فعال نیست.",
            "Template management is not enabled.",
        )
        return
    await state.set_state(None)
    await state.update_data(studio_template_search=query)
    await _show_templates_page(message, user_id, language, page=0, state=state)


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


@router.message(RichMessageStudioStates.waiting_for_template_import_file)
async def receive_template_import_file(message: Message, state: FSMContext) -> None:
    if message.from_user is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    document = message.document
    if document is None:
        await _send_prompt(
            message,
            language,
            "لطفاً فایل JSON قالب را به‌صورت Document ارسال کن.",
            "Please send the template JSON as a document.",
        )
        return
    if not _feature(user_id, "rich_message_templates"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "مدیریت قالب‌ها در پلن فعلی فعال نیست.",
            "Template management is not enabled for your plan.",
        )
        return
    filename = document.file_name or ""
    if not filename.casefold().endswith(".json"):
        await _send_prompt(
            message,
            language,
            "فقط فایل با پسوند .json پذیرفته می‌شود.",
            "Only .json files are accepted.",
        )
        return
    if document.file_size is not None and document.file_size > MAX_TEMPLATE_EXPORT_BYTES:
        await _send_prompt(
            message,
            language,
            "حجم فایل نباید بیشتر از ۲۵۶ کیلوبایت باشد.",
            "The file must not exceed 256 KB.",
        )
        return

    buffer = io.BytesIO()
    try:
        await message.bot.download(document.file_id, destination=buffer)
        content = buffer.getvalue()
        template = _store().import_template(
            user_id,
            content,
            max_templates=_limit(user_id, "templates"),
            max_buttons=_studio_button_limit(user_id),
        )
    except (ValueError, TypeError, RichMessageDraftNotFound, RichMessageStudioError) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    except TelegramAPIError:
        logger.exception("Template file download failed for user %s", user_id)
        await _send_prompt(
            message,
            language,
            "دریافت فایل از تلگرام ناموفق بود؛ دوباره تلاش کن.",
            "Telegram could not download the file. Please try again.",
        )
        return
    finally:
        buffer.close()

    await state.set_state(None)
    await state.update_data(
        studio_template_search="",
        studio_template_category_filter="all",
        studio_template_favorites_only=False,
        studio_template_sort="newest",
    )
    await _show_templates_page(
        message,
        user_id,
        language,
        page=0,
        state=state,
        notice=(
            f"قالب «{html.escape(template['title'])}» وارد شد."
            if language == "fa"
            else f"Template “{html.escape(template['title'])}” imported."
        ),
    )


@router.message(RichMessageStudioStates.waiting_for_template_rename)
async def receive_template_rename(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    template_id = data.get("studio_template_id")
    page = data.get("studio_template_page", 0)
    if not isinstance(template_id, str):
        await state.clear()
        await _send_prompt(message, language, "قالب پیدا نشد.", "Template not found.")
        return
    if not _feature(user_id, "rich_message_templates"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "مدیریت قالب‌ها فعال نیست.",
            "Template management is not enabled.",
        )
        return
    try:
        template = _store().update_template_title(user_id, template_id, message.text)
    except (ValueError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.set_state(None)
    await _show_templates_page(
        message,
        user_id,
        language,
        page=page if isinstance(page, int) else 0,
        state=state,
        notice=(
            f"نام قالب به «{html.escape(template['title'])}» تغییر کرد."
            if language == "fa"
            else f"Template renamed to “{html.escape(template['title'])}”."
        ),
    )


@router.message(RichMessageStudioStates.waiting_for_template_duplicate_title)
async def receive_template_duplicate_title(message: Message, state: FSMContext) -> None:
    if message.from_user is None or message.text is None:
        return
    user_id = message.from_user.id
    language = _language(user_id)
    data = await state.get_data()
    template_id = data.get("studio_template_id")
    page = data.get("studio_template_page", 0)
    if not isinstance(template_id, str):
        await state.clear()
        await _send_prompt(message, language, "قالب پیدا نشد.", "Template not found.")
        return
    if not _feature(user_id, "rich_message_templates"):
        await state.clear()
        await _send_prompt(
            message,
            language,
            "مدیریت قالب‌ها فعال نیست.",
            "Template management is not enabled.",
        )
        return
    try:
        template = _store().duplicate_template(
            user_id,
            template_id,
            message.text,
            max_templates=_limit(user_id, "templates"),
        )
    except (ValueError, RichMessageStudioLimitError, RichMessageDraftNotFound) as exc:
        await _send_prompt(message, language, str(exc), str(exc))
        return
    await state.set_state(None)
    await _show_templates_page(
        message,
        user_id,
        language,
        page=page if isinstance(page, int) else 0,
        state=state,
        notice=(
            f"کپی قالب «{html.escape(template['title'])}» ساخته شد."
            if language == "fa"
            else f"Template copy “{html.escape(template['title'])}” created."
        ),
    )


async def _publish_studio_draft_to_channel(
    message: Message,
    state: FSMContext,
    user_id: int,
    draft_id: str,
    chat_id: int,
    language: str,
) -> None:
    """Publish only after live Q Diamond authorization and a current preview check."""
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
        chat = await message.bot.get_chat(chat_id=chat_id)
        chat_type = getattr(getattr(chat, "type", None), "value", getattr(chat, "type", None))
        if chat_type != "channel" or not isinstance(chat.id, int) or chat.id >= 0:
            raise ChannelAccessDenied("The selected chat is not a Telegram channel.")
        await ChannelAccessService().verify_can_post(message.bot, chat.id, user_id)
        bot_info = await message.bot.get_me()

        # Permission checks involve network calls; re-read to avoid publishing
        # a revision edited after its last preview.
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
            "انتشار انجام نشد. دسترسی ادمین ربات و وضعیت ثبت کانال در Q Diamond را بررسی کن.",
            (
                "Publishing failed. Check the bot's admin permissions and the channel's "
                "Q Diamond registration."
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


@router.message(RichMessageStudioStates.waiting_for_channel)
async def receive_publish_channel(message: Message, state: FSMContext) -> None:
    """Keep the old input path, but require Q Diamond registration for authorization."""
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
    try:
        chat = await message.bot.get_chat(channel_ref)
        chat_type = getattr(getattr(chat, "type", None), "value", getattr(chat, "type", None))
        if chat_type != "channel" or not isinstance(chat.id, int) or chat.id >= 0:
            raise ValueError("The selected chat is not a channel.")
    except (TelegramAPIError, ValueError, TypeError):
        await _send_prompt(
            message,
            language,
            "کانال قابل شناسایی نیست. از فهرست کانال‌های Q Diamond انتخاب کن.",
            (
                "The channel could not be identified. Choose a destination from your "
                "Q Diamond channel list."
            ),
        )
        return
    await _publish_studio_draft_to_channel(
        message, state, user_id, draft_id, chat.id, language
    )

# DISCUSSION_COMMENTS_STAGE07
