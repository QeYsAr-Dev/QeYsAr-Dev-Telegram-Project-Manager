from __future__ import annotations

import asyncio

from aiogram.methods import SendMessage, SendPhoto
from aiogram.types import InputRichBlockSectionHeading, MessageEntity

from bot.services.outgoing_style import WarmBoldMessagesMiddleware
from bot.services.rich_message_service import build_help_message


def _run_middleware(method):
    middleware = WarmBoldMessagesMiddleware()
    captured = {}

    async def make_request(bot, outgoing_method):
        captured["method"] = outgoing_method
        return outgoing_method

    async def run():
        await middleware(make_request, object(), method)

    asyncio.run(run())
    return captured["method"]


def test_single_line_notification_remains_emphasized():
    original = SendMessage(chat_id=123, text="✅ Changes saved.")
    result = _run_middleware(original)

    assert result.text == "<b>✅ Changes saved.</b>"
    assert result.parse_mode == "HTML"


def test_multiline_message_emphasizes_only_first_nonempty_line():
    original = SendMessage(
        chat_id=123,
        text="\n✅ Project saved.\nThe updated buttons are now available.",
    )
    result = _run_middleware(original)

    assert result.text == ("\n<b>✅ Project saved.</b>\nThe updated buttons are now available.")
    assert result.parse_mode == "HTML"


def test_photo_caption_uses_the_same_heading_body_hierarchy():
    original = SendPhoto(
        chat_id=123,
        photo="existing-file-id",
        caption="📌 Project preview\nReview the layout below.",
    )
    result = _run_middleware(original)

    assert result.caption == "<b>📌 Project preview</b>\nReview the layout below."
    assert result.parse_mode == "HTML"


def test_existing_telegram_entities_are_not_rewritten():
    original = SendMessage(
        chat_id=123,
        text="Already formatted",
        entities=[MessageEntity(type="bold", offset=0, length=7)],
    )
    result = _run_middleware(original)

    assert result is original
    assert result.text == "Already formatted"
    # aiogram 3.34 exposes the unset parse_mode as a Default sentinel, not None.
    # The important contract is that middleware leaves it unchanged.
    assert result.parse_mode == original.parse_mode


def test_multiline_message_content_is_html_escaped():
    original = SendMessage(chat_id=123, text="<Status>\nA & B")
    result = _run_middleware(original)

    assert result.text == "<b>&lt;Status&gt;</b>\nA &amp; B"


def test_help_center_explains_builder_progress_in_both_languages():
    persian = build_help_message("fa")
    english = build_help_message("en-US")

    persian_text = " ".join(
        block_text
        for block in persian.blocks
        if isinstance((block_text := getattr(block, "text", None)), str)
    )
    english_text = " ".join(
        block_text
        for block in english.blocks
        if isinstance((block_text := getattr(block, "text", None)), str)
    )

    persian_headings = [
        block.text for block in persian.blocks if isinstance(block, InputRichBlockSectionHeading)
    ]
    english_headings = [
        block.text for block in english.blocks if isinstance(block, InputRichBlockSectionHeading)
    ]

    assert "نمایش مراحل ساخت" in persian_headings
    assert "Build Progress and Preview" in english_headings
    assert "مرحله ۱ از ۴" not in persian_text
    assert "Step 1 of 4" not in english_text
