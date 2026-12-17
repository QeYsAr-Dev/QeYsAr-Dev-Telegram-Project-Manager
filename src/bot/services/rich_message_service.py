from __future__ import annotations

import re
from html import escape
from typing import Any
from urllib.parse import urlsplit

from aiogram.types import InputRichMessage


def build_rich_message(
    html_content: str,
    language: str = "fa",
) -> InputRichMessage:
    if not isinstance(html_content, str):
        raise TypeError("Rich message content must be a string.")

    if not html_content.strip():
        raise ValueError("Rich message content cannot be empty.")

    if len(html_content.encode("utf-8")) > 32768:
        raise ValueError("Rich message exceeds Telegram's text limit.")

    return InputRichMessage(
        html=html_content,
        is_rtl=(language == "fa"),
    )


def rich_bold(value: object) -> str:
    return f"<b>{escape(str(value))}</b>"


def rich_italic(value: object) -> str:
    return f"<i>{escape(str(value))}</i>"


def rich_underline(value: object) -> str:
    return f"<u>{escape(str(value))}</u>"


def rich_strikethrough(value: object) -> str:
    return f"<s>{escape(str(value))}</s>"


def rich_spoiler(value: object) -> str:
    return f"<tg-spoiler>{escape(str(value))}</tg-spoiler>"


def rich_marked(value: object) -> str:
    return f"<mark>{escape(str(value))}</mark>"


def rich_subscript(value: object) -> str:
    return f"<sub>{escape(str(value))}</sub>"


def rich_superscript(value: object) -> str:
    return f"<sup>{escape(str(value))}</sup>"


def rich_inline_code(value: object) -> str:
    return f"<code>{escape(str(value))}</code>"


def rich_code_block(
    value: object,
    language: str | None = None,
) -> str:
    content = escape(str(value))

    if language is None:
        return f"<pre>{content}</pre>"

    if not re.fullmatch(r"[A-Za-z0-9_+-]{1,32}", language):
        raise ValueError("Invalid programming language identifier.")

    return f'<pre><code class="language-{language}">{content}</code></pre>'


def rich_blockquote(value: object) -> str:
    return f"<blockquote>{escape(str(value))}</blockquote>"


def rich_expandable_quote(value: object) -> str:
    return f"<blockquote expandable>{escape(str(value))}</blockquote>"


def rich_pull_quote(
    value: object,
    credit: object | None = None,
) -> str:
    result = f"<aside>{escape(str(value))}"
    if credit is not None:
        result += f"<cite>{escape(str(credit))}</cite>"
    return result + "</aside>"


def rich_details(
    summary: object,
    content_html: str,
    *,
    expanded: bool = False,
) -> str:
    if not isinstance(content_html, str):
        raise TypeError("Details content must be HTML text.")

    open_attribute = " open" if expanded else ""
    return (
        f"<details{open_attribute}>"
        f"<summary>{escape(str(summary))}</summary>"
        f"{content_html}</details>"
    )


def rich_link(label: object, url: str) -> str:
    if not isinstance(url, str):
        raise TypeError("URL must be a string.")

    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https", "tg", "mailto", "tel"}:
        raise ValueError("Unsupported URL scheme.")

    return f'<a href="{escape(url, quote=True)}">{escape(str(label))}</a>'


def rich_divider() -> str:
    return "<hr/>"


def rich_paragraph(value: object) -> str:
    return f"<p>{escape(str(value))}</p>"


def rich_quote_with_photo(
    text: object,
    photo_reference: str,
    *,
    language: str = "fa",
    credit: object | None = None,
    expandable: bool = False,
) -> InputRichMessage:
    """
    Build a native Telegram Rich Message with a photo nested inside a quote.

    photo_reference may be a Telegram file_id or an HTTP(S) URL.
    The returned InputRichMessage uses structured blocks, not HTML.
    """
    from aiogram.types import (
        InputMediaPhoto,
        InputRichBlockBlockQuotation,
        InputRichBlockExpandableBlockQuotation,
        InputRichBlockParagraph,
        InputRichBlockPhoto,
        InputRichMessage,
    )

    if not isinstance(photo_reference, str) or not photo_reference.strip():
        raise ValueError("A non-empty photo file_id or URL is required.")

    if len(photo_reference) > 2048:
        raise ValueError("Photo reference is too long.")

    photo_media = InputMediaPhoto(media=photo_reference.strip())

    nested_blocks: list[Any] = [
        InputRichBlockParagraph(text=str(text)),
        InputRichBlockPhoto(photo=photo_media),
    ]

    credit_text = str(credit) if credit is not None else None
    quotation: InputRichBlockBlockQuotation | InputRichBlockExpandableBlockQuotation
    if expandable:
        if credit_text is None:
            quotation = InputRichBlockExpandableBlockQuotation(blocks=nested_blocks)
        else:
            quotation = InputRichBlockExpandableBlockQuotation(
                blocks=nested_blocks,
                credit=credit_text,
            )
    elif credit_text is None:
        quotation = InputRichBlockBlockQuotation(blocks=nested_blocks)
    else:
        quotation = InputRichBlockBlockQuotation(
            blocks=nested_blocks,
            credit=credit_text,
        )

    return InputRichMessage(
        blocks=[quotation],
        is_rtl=(language == "fa"),
    )


def rich_expandable_quote_with_photo(
    text: object,
    photo_reference: str,
    *,
    language: str = "fa",
    credit: object | None = None,
) -> InputRichMessage:
    """Build an expandable native quotation containing text and a photo."""
    return rich_quote_with_photo(
        text,
        photo_reference,
        language=language,
        credit=credit,
        expandable=True,
    )


def build_help_message(language: str = "fa") -> InputRichMessage:
    """Build the structured bilingual Q BUTTON help center."""
    from aiogram.types import (
        InputRichBlockDetails,
        InputRichBlockDivider,
        InputRichBlockExpandableBlockQuotation,
        InputRichBlockFooter,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichMessage,
    )

    from bot.services.language_service import get_text

    is_farsi = language == "fa"
    build_details_label = get_text(language, "help_details_build")
    plan_details_label = get_text(language, "help_details_plans")
    customization_details_label = get_text(language, "help_details_customization")

    if is_farsi:
        title = "راهنمای Q BUTTON"
        introduction = (
            "با Q BUTTON می‌توانید برای پست‌های کانال تلگرام "
            "دکمه‌های اختصاصی بسازید و هر زمان که خواستید آن‌ها را مدیریت کنید."
        )

        creation_heading = "ساخت دکمه‌های اختصاصی"
        creation_overview = (
            "برای هر پست می‌توانید دکمه‌هایی با عنوان، لینک مقصد، رنگ و چیدمان دلخواه بسازید. "
            "مراحل زیر مسیر ساخت و ثبت دکمه‌ها را نشان می‌دهد."
        )
        creation_steps = [
            "۱. از داشبورد، گزینه ساخت دکمه‌های جدید را انتخاب کنید.",
            "۲. لینک مستقیم پست کانال تلگرام را ارسال کنید.",
            "۳. ربات دسترسی لازم برای ویرایش پست را بررسی می‌کند.",
            "۴. تعداد دکمه‌های موردنیاز را انتخاب کنید.",
            "۵. عنوان دلخواه و لینک مقصد هر دکمه را وارد کنید.",
            "۶. چیدمان افقی، عمودی یا ترکیبی را انتخاب کنید.",
            "۷. رنگ دکمه‌ها را مشخص و پیش‌نمایش را بررسی کنید.",
            "۸. با تأیید نهایی، دکمه‌ها روی پست قرار می‌گیرند.",
        ]

        management_heading = "مدیریت پروژه‌ها"
        management_text = (
            "از بخش پروژه‌های من، پست ذخیره‌شده را باز کنید. "
            "می‌توانید عنوان، لینک یا رنگ هر دکمه را جداگانه تغییر دهید، "
            "فقط همان دکمه را حذف کنید، دکمه جدید اضافه کنید "
            "و چیدمان دکمه‌های پست را تغییر دهید."
        )

        plan_heading = "محدودیت پلن‌ها"
        plan_details = [
            "پلن رایگان: حداکثر ۳ پست جدید در روز و ۵ دکمه برای هر پروژه.",
            "پلن VIP سی‌روزه: ثبت نامحدود پست در مدت اعتبار و حداکثر ۱۰ دکمه برای هر پروژه.",
            "ویرایش پست‌های قبلی و مدیریت دکمه‌های آن‌ها سهمیه روزانه ثبت پست را مصرف نمی‌کند.",
        ]

        progress_heading = "نمایش مراحل ساخت"
        progress_text = (
            "اطلاعات هر دکمه به‌ترتیب عنوان، لینک مقصد و رنگ دریافت می‌شود. "
            "وقتی بیش از یک دکمه می‌سازید، شماره دکمه‌ای که در حال ویرایش آن هستید "
            "همراه با تعداد کل مشخص می‌شود. با گزینه بازگشت می‌توانید انتخاب قبلی را اصلاح کنید."
        )
        preview_text = "پیش از تأیید نهایی، ترتیب، چیدمان و ظاهر دکمه‌ها را در پیش‌نمایش بررسی کنید."

        advanced_heading = "امکانات شخصی‌سازی دکمه‌ها"
        advanced_text = (
            "برای هر دکمه می‌توانید عنوان نمایشی، لینک مقصد و رنگ را جداگانه تعیین کنید. "
            "رنگ‌های قابل انتخاب شامل حالت پیش‌فرض، آبی، سبز و قرمز هستند. "
            "چیدمان دکمه‌ها نیز می‌تواند افقی، عمودی یا ترکیبی باشد. "
            "پس از ذخیره پروژه، عنوان، لینک و رنگ هر دکمه را مستقل ویرایش کنید "
            "یا فقط همان دکمه را حذف کنید."
        )

        channel_note = (
            "برای تغییر دکمه‌های یک پست، ربات باید در کانال مدیر باشد "
            "و مجوز ویرایش پیام‌های کانال را داشته باشد."
        )

        payment_note = (
            "پرداخت و فعال‌سازی VIP باید از مسیر Q MEMBER انجام شود. "
            "اتصال پرداخت و فعال‌سازی خودکار هنوز در این نسخه راه‌اندازی نشده است."
        )

        footer = "Q BUTTON • راهنمای ساخت و مدیریت دکمه‌ها"

    else:
        title = "Q BUTTON Guide"
        introduction = (
            "Build custom Telegram buttons, attach them to channel "
            "posts, and manage them whenever you need."
        )

        creation_heading = "Creating Custom Buttons"
        creation_overview = (
            "Create buttons for each post with your own titles, destination links, colors, "
            "and layout. The steps below walk through the complete creation process."
        )
        creation_steps = [
            "1. Select Create New Buttons from the dashboard.",
            "2. Send the direct link to your Telegram channel post.",
            "3. The bot checks whether it can edit the selected post.",
            "4. Choose how many buttons you want to create.",
            "5. Enter your own title and destination URL for each button.",
            "6. Choose horizontal, vertical, or mixed layout.",
            "7. Select button colors and review the preview.",
            "8. Confirm to apply the buttons to the selected post.",
        ]

        management_heading = "Managing Projects"
        management_text = (
            "Open a saved post under My Projects. You can edit each "
            "button's title, URL, or color independently, delete only "
            "the selected button, add buttons, and change the layout."
        )

        plan_heading = "Plan Limits"
        plan_details = [
            "Free plan: up to 3 new post registrations per day and 5 buttons per project.",
            "30-day VIP: unlimited new post registrations while active "
            "and up to 10 buttons per project.",
            "Editing existing posts and managing their buttons do not consume "
            "the daily post quota.",
        ]

        progress_heading = "Build Progress and Preview"
        progress_text = (
            "For each button, enter its title, destination link, and color. When you are "
            "creating multiple buttons, the current button number and total are shown. "
            "Use Back to revise your previous choice."
        )
        preview_text = (
            "Before confirming, review the button order, layout, and appearance in the preview."
        )

        advanced_heading = "Button Customization Features"
        advanced_text = (
            "Set a separate visible title, destination URL, and color for each button. "
            "Available colors are default, blue, green, and red. Choose a horizontal, "
            "vertical, or mixed layout. After saving a project, you can edit the title, "
            "link, or color of each button independently, or delete only that button."
        )

        channel_note = (
            "The bot must be a channel administrator with permission to edit channel messages."
        )

        payment_note = (
            "VIP payment and activation are intended to use Q MEMBER. "
            "Payment integration and automatic activation are not enabled yet."
        )

        footer = "Q BUTTON • Custom Telegram Button Builder"

    blocks: list[Any] = [
        InputRichBlockSectionHeading(text=title, size=1),
        InputRichBlockParagraph(text=introduction),
        InputRichBlockDivider(),
        InputRichBlockSectionHeading(text=creation_heading, size=2),
        InputRichBlockParagraph(text=creation_overview),
        InputRichBlockDivider(),
        InputRichBlockSectionHeading(text=progress_heading, size=2),
        InputRichBlockDetails(
            summary=build_details_label,
            blocks=[
                *[InputRichBlockParagraph(text=step) for step in creation_steps],
                InputRichBlockParagraph(text=progress_text),
                InputRichBlockParagraph(text=preview_text),
            ],
            is_open=False,
        ),
        InputRichBlockDivider(),
        InputRichBlockSectionHeading(text=management_heading, size=2),
        InputRichBlockParagraph(text=management_text),
        InputRichBlockDivider(),
        InputRichBlockSectionHeading(text=plan_heading, size=2),
        InputRichBlockDetails(
            summary=plan_details_label,
            blocks=[InputRichBlockParagraph(text=item) for item in plan_details],
            is_open=False,
        ),
        InputRichBlockDivider(),
        InputRichBlockSectionHeading(text=advanced_heading, size=2),
        InputRichBlockDetails(
            summary=customization_details_label,
            blocks=[InputRichBlockParagraph(text=advanced_text)],
            is_open=False,
        ),
        InputRichBlockExpandableBlockQuotation(
            blocks=[
                InputRichBlockParagraph(text=channel_note),
                InputRichBlockParagraph(text=payment_note),
            ],
            credit="Q BUTTON",
        ),
        InputRichBlockFooter(text=footer),
    ]

    return InputRichMessage(
        blocks=blocks,
        is_rtl=is_farsi,
    )


def build_dashboard_message(
    content: str,
    language: str = "fa",
) -> InputRichMessage:
    from aiogram.types import (
        InputRichBlockDivider,
        InputRichBlockExpandableBlockQuotation,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichMessage,
    )

    if not isinstance(content, str) or not content.strip():
        raise ValueError("Dashboard message cannot be empty.")

    if len(content.encode("utf-8")) > 32768:
        raise ValueError("Dashboard message exceeds Telegram's text limit.")

    sections = [item.strip() for item in content.strip().split("\n\n") if item.strip()]

    heading_section = sections.pop(0)
    heading_lines = heading_section.splitlines()

    blocks: list[Any] = [
        InputRichBlockSectionHeading(
            text=heading_lines[0].strip(),
            size=1,
        )
    ]

    heading_body = "\n".join(line.strip() for line in heading_lines[1:] if line.strip())

    if heading_body:
        blocks.append(InputRichBlockParagraph(text=heading_body))

    for index, section in enumerate(sections):
        section = section.strip()
        if not section:
            continue

        if index > 0 or heading_body:
            blocks.append(InputRichBlockDivider())

        is_notice = section.startswith(
            (
                "Note:",
                "Important:",
                "\u0646\u06a9\u062a\u0647:",
            )
        )

        if is_notice:
            blocks.append(
                InputRichBlockExpandableBlockQuotation(
                    blocks=[InputRichBlockParagraph(text=section)]
                )
            )
        else:
            blocks.append(InputRichBlockParagraph(text=section))

    return InputRichMessage(
        blocks=blocks,
        is_rtl=(language == "fa"),
    )


def build_plain_rich_message(
    content: str,
    language: str = "fa",
) -> InputRichMessage:
    from aiogram.types import (
        InputRichBlockParagraph,
        InputRichMessage,
    )

    if not isinstance(content, str):
        raise TypeError("Message content must be a string.")

    if not content.strip():
        raise ValueError("Message content cannot be empty.")

    if len(content.encode("utf-8")) > 32768:
        raise ValueError("Message exceeds Telegram's text limit.")

    paragraphs = [part.strip() for part in content.strip().split("\n\n") if part.strip()]

    return InputRichMessage(
        blocks=[InputRichBlockParagraph(text=part) for part in paragraphs],
        is_rtl=(language == "fa"),
    )
