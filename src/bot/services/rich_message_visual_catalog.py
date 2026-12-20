from __future__ import annotations

from copy import deepcopy
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

# Each entry is a ready-to-use example for an existing Rich Message block.
# Text-link and inline-keyboard-button flows intentionally remain separate.
VISUAL_BLOCKS: tuple[dict[str, Any], ...] = (
    {
        "slug": "paragraph",
        "type": "paragraph",
        "feature": "rich_message_text",
        "label_fa": "متن ساده",
        "label_en": "Plain paragraph",
        "sample": "متن نمونه را انتخاب کن و سپس آن را ویرایش کن.",
    },
    {
        "slug": "p_announce",
        "type": "paragraph",
        "feature": "rich_message_text",
        "label_fa": "متن اطلاعیه",
        "label_en": "Announcement paragraph",
        "sample": "اطلاعیه مهم: تغییرات جدید از امروز اجرا می‌شوند.",
    },
    {
        "slug": "p_description",
        "type": "paragraph",
        "feature": "rich_message_text",
        "label_fa": "معرفی و توضیحات",
        "label_en": "Description paragraph",
        "sample": "در این بخش، توضیح کوتاهی درباره موضوع یا خدمات ارائه می‌شود.",
    },
    {
        "slug": "p_callout",
        "type": "paragraph",
        "feature": "rich_message_text",
        "label_fa": "دعوت به اقدام",
        "label_en": "Call-to-action paragraph",
        "sample": "برای دریافت جزئیات بیشتر، ادامه مطلب را دنبال کن.",
    },
    {
        "slug": "heading",
        "type": "heading",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "تیتر استاندارد",
        "label_en": "Standard heading",
        "sample": "عنوان بخش",
        "level": 3,
    },
    {
        "slug": "h_main",
        "type": "heading",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "عنوان اصلی",
        "label_en": "Main title",
        "sample": "عنوان اصلی پیام",
        "level": 1,
    },
    {
        "slug": "h_section",
        "type": "heading",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "عنوان بخش",
        "label_en": "Section heading",
        "sample": "عنوان یک بخش",
        "level": 2,
    },
    {
        "slug": "h_subtitle",
        "type": "heading",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "زیرعنوان",
        "label_en": "Subheading",
        "sample": "زیرعنوان تکمیلی",
        "level": 4,
    },
    {
        "slug": "quote",
        "type": "quote",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نقل‌قول استاندارد",
        "label_en": "Standard quote",
        "sample": "متن نقل‌قول نمونه؛ برای نمایش یک نکته مهم.",
    },
    {
        "slug": "q_notice",
        "type": "quote",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نکته برجسته",
        "label_en": "Highlighted note",
        "sample": "نکته مهم: این بخش را پیش از ادامه مطالعه کن.",
    },
    {
        "slug": "q_testimonial",
        "type": "quote",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نقل‌قول مشتری",
        "label_en": "Testimonial quote",
        "sample": "تجربه استفاده از این سرویس برای من ساده و کاربردی بود.",
    },
    {
        "slug": "q_expandable",
        "type": "quote",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نقل‌قول بازشونده",
        "label_en": "Expandable blockquote",
        "sample": "این یک نقل‌قول بلند است که می‌توان آن را باز و بسته کرد.",
        "quote_style": "expandable",
        "credit": "منبع: یادداشت تکمیلی",
    },
    {
        "slug": "q_pull_quote",
        "type": "quote",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نقل‌قول برجسته با منبع",
        "label_en": "Pull quote with credit",
        "sample": "یک جمله کلیدی که باید در پیام بیشتر دیده شود.",
        "quote_style": "pullquote",
        "credit": "نویسنده / منبع",
    },
    {
        "slug": "code",
        "type": "code",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "بلوک کد عمومی",
        "label_en": "General code block",
        "sample": 'print("Hello, world!")',
    },
    {
        "slug": "c_python",
        "type": "code",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نمونه Python",
        "label_en": "Python example",
        "sample": 'message = "Hello, world!"\nprint(message)',
    },
    {
        "slug": "c_json",
        "type": "code",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "نمونه JSON",
        "label_en": "JSON example",
        "sample": '{\n  "status": "success"\n}',
    },
    {
        "slug": "c_command",
        "type": "code",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "دستور ترمینال",
        "label_en": "Terminal command",
        "sample": "python -m pytest -q",
    },
    {
        "slug": "list_bullets",
        "type": "list",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "فهرست نشانه‌دار",
        "label_en": "Bulleted list",
        "sample": None,
        "list_style": "bullet",
        "items": [
            {"text": "مورد اول"},
            {"text": "مورد دوم", "children": [{"text": "زیرمورد"}]},
            {"text": "مورد سوم"},
        ],
    },
    {
        "slug": "list_ordered",
        "type": "list",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "فهرست شماره‌دار",
        "label_en": "Numbered list",
        "sample": None,
        "list_style": "ordered",
        "ordered_type": "1",
        "items": [
            {"text": "مرحله اول"},
            {"text": "مرحله دوم"},
            {"text": "مرحله سوم"},
        ],
    },
    {
        "slug": "list_checklist",
        "type": "list",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "چک‌لیست",
        "label_en": "Checklist",
        "sample": None,
        "list_style": "checklist",
        "items": [
            {"text": "انجام شده", "checked": True},
            {"text": "در حال انجام", "checked": False},
            {"text": "باقی‌مانده", "checked": False},
        ],
    },
    {
        "slug": "details_faq",
        "type": "details",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "پرسش و پاسخ بازشونده",
        "label_en": "Expandable FAQ",
        "sample": None,
        "summary": "پاسخ این پرسش چیست؟",
        "body": "پاسخ کامل پرسش در این قسمت نمایش داده می‌شود.",
        "is_open": False,
    },
    {
        "slug": "details_open_note",
        "type": "details",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "یادداشت باز در ابتدا",
        "label_en": "Initially open note",
        "sample": None,
        "summary": "توضیحات تکمیلی",
        "body": "این توضیح هنگام نمایش پیام از ابتدا باز است.\n\nمی‌توان چند پاراگراف داشت.",
        "is_open": True,
    },
    {
        "slug": "details_policy",
        "type": "details",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "قوانین و شرایط",
        "label_en": "Terms and conditions",
        "sample": None,
        "summary": "قوانین استفاده را بخوان",
        "body": "شرایط کامل استفاده در این بخش قرار می‌گیرد.",
        "is_open": False,
    },
    {
        "slug": "table_pricing",
        "type": "table",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "جدول مقایسه قیمت",
        "label_en": "Pricing comparison table",
        "sample": None,
        "columns": 3,
        "rows": [
            ["محصول", "قیمت", "وضعیت"],
            ["اشتراک پایه", "۹۹", "فعال"],
            ["اشتراک ویژه", "۱۹۹", "پیشنهاد"],
        ],
        "is_bordered": True,
        "is_striped": True,
        "is_compact": False,
        "caption": "مقایسه پلن‌ها",
    },
    {
        "slug": "table_feature_matrix",
        "type": "table",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "جدول مقایسه امکانات",
        "label_en": "Feature matrix",
        "sample": None,
        "columns": 3,
        "rows": [
            ["قابلیت", "پایه", "پیشرفته"],
            ["گزارش", "محدود", "کامل"],
            ["پشتیبانی", "استاندارد", "اولویت‌دار"],
        ],
        "is_bordered": True,
        "is_striped": False,
        "is_compact": True,
        "caption": "مقایسه امکانات",
    },
    {
        "slug": "table_schedule",
        "type": "table",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "برنامه زمانی",
        "label_en": "Schedule table",
        "sample": None,
        "columns": 3,
        "rows": [
            ["روز", "زمان", "موضوع"],
            ["شنبه", "۱۰:۰۰", "معرفی"],
            ["یکشنبه", "۱۲:۰۰", "پرسش و پاسخ"],
        ],
        "is_bordered": True,
        "is_striped": True,
        "is_compact": True,
    },
    {
        "slug": "math_inline_square",
        "type": "math",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "توان و ریشه (درون‌خطی)",
        "label_en": "Powers and roots (inline)",
        "sample": None,
        "expression": r"x^2 + y^2 = z^2",
        "math_mode": "inline",
    },
    {
        "slug": "math_quadratic",
        "type": "math",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "فرمول درجه دوم (بلوک)",
        "label_en": "Quadratic formula (block)",
        "sample": None,
        "expression": r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}",
        "math_mode": "block",
    },
    {
        "slug": "math_integral",
        "type": "math",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "انتگرال (بلوک)",
        "label_en": "Integral (block)",
        "sample": None,
        "expression": r"\int_0^1 x^2 \, dx = \frac{1}{3}",
        "math_mode": "block",
    },
    {
        "slug": "divider",
        "type": "divider",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "جداکننده",
        "label_en": "Divider",
        "sample": None,
    },
    {
        "slug": "footer",
        "type": "footer",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "پاورقی استاندارد",
        "label_en": "Standard footer",
        "sample": "اطلاعات تکمیلی یا توضیح کوتاه در انتهای پیام.",
    },
    {
        "slug": "f_note",
        "type": "footer",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "یادداشت پایانی",
        "label_en": "Closing note",
        "sample": "توجه: جزئیات این پیام ممکن است به‌روزرسانی شود.",
    },
    {
        "slug": "f_contact",
        "type": "footer",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "راه ارتباطی",
        "label_en": "Contact footer",
        "sample": "برای پشتیبانی با تیم ما در ارتباط باش.",
    },
    {
        "slug": "f_copyright",
        "type": "footer",
        "feature": "rich_message_advanced_blocks",
        "label_fa": "حق نشر",
        "label_en": "Copyright footer",
        "sample": "© تمامی حقوق این محتوا محفوظ است.",
    },
)

VISUAL_TYPES: tuple[dict[str, str], ...] = (
    {"type": "paragraph", "label_fa": "پاراگراف", "label_en": "Paragraph"},
    {"type": "heading", "label_fa": "تیتر", "label_en": "Heading"},
    {"type": "quote", "label_fa": "نقل‌قول", "label_en": "Quote"},
    {"type": "code", "label_fa": "بلوک کد", "label_en": "Code block"},
    {"type": "footer", "label_fa": "پاورقی", "label_en": "Footer"},
    {"type": "divider", "label_fa": "جداکننده", "label_en": "Divider"},
    {"type": "list", "label_fa": "فهرست و چک‌لیست", "label_en": "Lists and checklists"},
    {"type": "details", "label_fa": "جزئیات بازشونده", "label_en": "Details / Summary"},
    {"type": "table", "label_fa": "جدول پیشرفته", "label_en": "Advanced table"},
    {"type": "math", "label_fa": "فرمول ریاضی و LaTeX", "label_en": "Math formulas and LaTeX"},
)

_VISUAL_BLOCKS_BY_SLUG = {item["slug"]: item for item in VISUAL_BLOCKS}
_VISUAL_TYPES_BY_NAME = {item["type"]: item for item in VISUAL_TYPES}


def get_visual_samples(block_type: str) -> list[dict[str, Any]]:
    """Return defensive copies of all available examples for one block type."""
    if not isinstance(block_type, str) or block_type not in _VISUAL_TYPES_BY_NAME:
        raise ValueError("Unknown visual block category.")
    return [get_visual_sample(item["slug"]) for item in VISUAL_BLOCKS if item["type"] == block_type]


def get_visual_sample(slug: str) -> dict[str, Any]:
    """Return a defensive copy of one supported visual block example."""
    if not isinstance(slug, str) or slug not in _VISUAL_BLOCKS_BY_SLUG:
        raise ValueError("Unknown visual block example.")
    item = _VISUAL_BLOCKS_BY_SLUG[slug]
    block: dict[str, Any] = {"type": item["type"]}
    if item["sample"] is not None:
        block["text"] = item["sample"]
    if item["type"] == "heading":
        block["level"] = item.get("level", 3)
    if item["type"] == "quote":
        block["quote_style"] = item.get("quote_style", "standard")
        if item.get("credit") is not None:
            block["credit"] = item["credit"]
    if item["type"] == "list":
        block["list_style"] = item["list_style"]
        block["items"] = deepcopy(item["items"])
        if item["list_style"] == "ordered":
            block["ordered_type"] = item.get("ordered_type", "1")
            block["start"] = 1
    if item["type"] == "details":
        block["summary"] = item["summary"]
        block["body"] = item["body"]
        block["is_open"] = item.get("is_open", False)
    if item["type"] == "math":
        block["expression"] = item["expression"]
        block["math_mode"] = item.get("math_mode", "block")
    if item["type"] == "table":
        block["columns"] = item["columns"]
        block["rows"] = [
            [
                {
                    "text": text,
                    "is_header": row_index == 0,
                    "colspan": 1,
                    "rowspan": 1,
                    "align": "left",
                    "valign": "middle",
                }
                for text in row
            ]
            for row_index, row in enumerate(item["rows"])
        ]
        block["is_bordered"] = item.get("is_bordered", True)
        block["is_striped"] = item.get("is_striped", False)
        block["is_compact"] = item.get("is_compact", False)
        if item.get("caption"):
            block["caption"] = item["caption"]
    return {
        "slug": item["slug"],
        "type": item["type"],
        "feature": item["feature"],
        "label_fa": item["label_fa"],
        "label_en": item["label_en"],
        "block": deepcopy(block),
    }


def build_visual_elements_keyboard(draft_id: str, language: str) -> InlineKeyboardMarkup:
    """Build the first stage of the visual picker: choose an element category."""
    if not isinstance(draft_id, str) or not draft_id or len(draft_id) > 40:
        raise ValueError("Invalid draft identifier.")
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    for item in VISUAL_TYPES:
        label = item["label_fa"] if fa else item["label_en"]
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"studio:visual-type:{item['type']}:{draft_id}",
                    style="primary",
                )
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="🔗 لینک متنی (نمایش + آدرس)" if fa else "🔗 Clickable text link",
                    callback_data=f"studio:add:link:{draft_id}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔘 دکمه زیر پیام" if fa else "🔘 Inline keyboard button",
                    callback_data=f"studio:add:button:{draft_id}",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ بازگشت به پیش‌نویس" if fa else "⬅️ Back to draft",
                    callback_data=f"studio:open:{draft_id}",
                    style="primary",
                )
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_visual_samples_keyboard(
    block_type: str, draft_id: str, language: str
) -> InlineKeyboardMarkup:
    """Build the second stage of the visual picker for one element category."""
    if not isinstance(draft_id, str) or not draft_id or len(draft_id) > 40:
        raise ValueError("Invalid draft identifier.")
    fa = language == "fa"
    samples = get_visual_samples(block_type)
    rows: list[list[InlineKeyboardButton]] = []
    for item in samples:
        label = item["label_fa"] if fa else item["label_en"]
        rows.append(
            [
                InlineKeyboardButton(
                    text=label[:48],
                    callback_data=f"studio:visual-add:{item['slug']}:{draft_id}",
                    style="primary",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به دسته‌بندی‌ها" if fa else "⬅️ Back to categories",
                callback_data=f"studio:visual:{draft_id}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


__all__ = [
    "VISUAL_BLOCKS",
    "VISUAL_TYPES",
    "get_visual_sample",
    "get_visual_samples",
    "build_visual_elements_keyboard",
    "build_visual_samples_keyboard",
]
