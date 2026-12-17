from aiogram.types import (
    InputRichBlockDetails,
    InputRichBlockDivider,
    InputRichBlockExpandableBlockQuotation,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichMessage,
)

from bot.services.rich_message_service import (
    build_dashboard_message,
    build_help_message,
    build_rich_message,
    rich_blockquote,
    rich_bold,
    rich_code_block,
    rich_details,
    rich_divider,
    rich_expandable_quote,
    rich_expandable_quote_with_photo,
    rich_inline_code,
    rich_italic,
    rich_link,
    rich_marked,
    rich_paragraph,
    rich_pull_quote,
    rich_quote_with_photo,
    rich_spoiler,
    rich_strikethrough,
    rich_subscript,
    rich_superscript,
    rich_underline,
)


def test_build_rich_message_farsi_is_rtl():
    result = build_rich_message("<b>????</b>", "fa")
    assert isinstance(result, InputRichMessage)
    assert result.html == "<b>????</b>"
    assert result.is_rtl is True


def test_build_rich_message_english_is_ltr():
    result = build_rich_message("<b>Hello</b>", "en-US")
    assert result.html == "<b>Hello</b>"
    assert result.is_rtl is False


def test_build_rich_message_rejects_empty_content():
    try:
        build_rich_message(" ")
    except ValueError:
        pass
    else:
        raise AssertionError("Empty content was accepted.")


def test_rich_text_escapes_user_content():
    assert rich_bold("<script>") == "<b>&lt;script&gt;</b>"
    assert rich_italic("&") == "<i>&amp;</i>"
    assert rich_underline("<value>") == "<u>&lt;value&gt;</u>"


def test_rich_formatting_helpers():
    assert rich_strikethrough("old") == "<s>old</s>"
    assert rich_spoiler("hidden") == "<tg-spoiler>hidden</tg-spoiler>"
    assert rich_marked("important") == "<mark>important</mark>"
    assert rich_subscript("2") == "<sub>2</sub>"
    assert rich_superscript("2") == "<sup>2</sup>"


def test_rich_code_helpers():
    assert rich_inline_code("print") == "<code>print</code>"
    assert rich_code_block("print('ok')") == ("<pre>print(&#x27;ok&#x27;)</pre>")
    assert 'class="language-python"' in rich_code_block("print('ok')", "python")


def test_rich_code_language_validation():
    try:
        rich_code_block("text", 'python" onclick="bad')
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid language identifier was accepted.")


def test_rich_quote_helpers():
    assert rich_blockquote("quoted") == "<blockquote>quoted</blockquote>"
    assert rich_expandable_quote("details") == ("<blockquote expandable>details</blockquote>")
    assert rich_pull_quote("quote", "author") == ("<aside>quote<cite>author</cite></aside>")


def test_rich_details():
    assert rich_details("More", "<b>content</b>") == (
        "<details><summary>More</summary><b>content</b></details>"
    )
    assert rich_details("More", "Content", expanded=True) == (
        "<details open><summary>More</summary>Content</details>"
    )


def test_rich_link_restricts_schemes():
    assert rich_link("Telegram", "https://t.me") == ('<a href="https://t.me">Telegram</a>')

    try:
        rich_link("bad", "javascript:alert(1)")
    except ValueError:
        pass
    else:
        raise AssertionError("Unsafe link scheme was accepted.")


def test_rich_layout_helpers():
    assert rich_divider() == "<hr/>"
    assert rich_paragraph("text") == "<p>text</p>"


def test_rich_quote_can_contain_photo():
    result = rich_quote_with_photo(
        "Quoted text",
        "existing-telegram-file-id",
        language="en-US",
    )

    assert result.html is None
    assert result.markdown is None
    assert result.is_rtl is False
    assert len(result.blocks) == 1

    quote = result.blocks[0]
    assert quote.type == "blockquote"
    assert len(quote.blocks) == 2
    assert quote.blocks[0].text == "Quoted text"
    assert quote.blocks[1].type == "photo"
    assert quote.blocks[1].photo.media == "existing-telegram-file-id"


def test_expandable_rich_quote_can_contain_photo():
    result = rich_expandable_quote_with_photo(
        "Expandable quoted text",
        "existing-telegram-file-id",
        language="fa",
        credit="Q BUTTON",
    )

    assert result.is_rtl is True
    quote = result.blocks[0]

    assert quote.type == "expandable_blockquote"
    assert quote.credit == "Q BUTTON"
    assert quote.blocks[0].text == "Expandable quoted text"
    assert quote.blocks[1].type == "photo"


def test_rich_photo_quote_rejects_empty_photo_reference():
    try:
        rich_quote_with_photo("Quote", "")
    except ValueError:
        pass
    else:
        raise AssertionError("Empty photo reference was accepted.")


def test_rich_photo_quote_serializes_as_structured_blocks():
    result = rich_expandable_quote_with_photo(
        "Quoted media",
        "existing-telegram-file-id",
    )

    payload = result.model_dump(exclude_none=True)

    assert "html" not in payload
    assert "markdown" not in payload
    assert payload["blocks"][0]["type"] == "expandable_blockquote"
    assert payload["blocks"][0]["blocks"][1]["type"] == "photo"


def test_structured_help_message_farsi():
    result = build_help_message("fa")

    assert isinstance(result, InputRichMessage)
    assert result.is_rtl is True
    assert result.html is None
    assert result.markdown is None
    assert result.blocks[0].type == "heading"
    assert result.blocks[0].text == "راهنمای Q BUTTON"

    assert any(block.type == "expandable_blockquote" for block in result.blocks)
    assert any(block.type == "details" for block in result.blocks)
    assert any(block.type == "divider" for block in result.blocks)


def test_structured_help_message_english():
    result = build_help_message("en-US")

    assert isinstance(result, InputRichMessage)
    assert result.is_rtl is False
    assert result.blocks[0].text == "Q BUTTON Guide"


def test_help_message_contains_all_creation_steps():
    result = build_help_message("fa")

    def collect_paragraphs(blocks):
        paragraphs = []
        for block in blocks:
            if isinstance(block, InputRichBlockParagraph):
                paragraphs.append(block.text)
            paragraphs.extend(collect_paragraphs(getattr(block, "blocks", None) or []))
        return paragraphs

    paragraphs = collect_paragraphs(result.blocks)
    expected_post_link = (
        "\u0644\u06cc\u0646\u06a9 "
        "\u0645\u0633\u062a\u0642\u06cc\u0645 "
        "\u067e\u0633\u062a "
        "\u06a9\u0627\u0646\u0627\u0644 "
        "\u062a\u0644\u06af\u0631\u0627\u0645"
    )
    expected_title = "\u0639\u0646\u0648\u0627\u0646 \u062f\u0644\u062e\u0648\u0627\u0647"
    assert len(paragraphs) >= 9
    assert any(expected_post_link in text for text in paragraphs)
    assert any(expected_title in text for text in paragraphs)


def test_help_message_plan_limits_are_collapsible():
    result = build_help_message("fa")

    details = [block for block in result.blocks if isinstance(block, InputRichBlockDetails)]

    assert len(details) == 3
    assert all(block.is_open is False for block in details)
    plan_details = details[1]
    assert len(plan_details.blocks) == 3

    plan_text = " ".join(
        block.text for block in plan_details.blocks if isinstance(block, InputRichBlockParagraph)
    )

    assert (
        "\u06f3 \u067e\u0633\u062a \u062c\u062f\u06cc\u062f \u062f\u0631 \u0631\u0648\u0632"
        in plan_text
    )
    assert "VIP \u0633\u06cc\u200c\u0631\u0648\u0632\u0647" in plan_text


def test_help_creation_progress_and_customization_sections_are_collapsible():
    result = build_help_message("fa")
    details = [block for block in result.blocks if isinstance(block, InputRichBlockDetails)]
    summaries = [block.summary for block in details]
    headings = [
        block.text for block in result.blocks if isinstance(block, InputRichBlockSectionHeading)
    ]

    assert summaries == ["مشاهده مراحل", "مشاهده محدودیت‌ها", "مشاهده امکانات"]
    for heading in (
        "ساخت دکمه‌های اختصاصی",
        "نمایش مراحل ساخت",
        "مدیریت پروژه‌ها",
        "محدودیت پلن‌ها",
        "امکانات شخصی‌سازی دکمه‌ها",
    ):
        assert heading in headings
    assert all(block.is_open is False for block in details)

    creation_text = " ".join(block.text for block in details[0].blocks)
    advanced_text = " ".join(block.text for block in details[2].blocks)
    assert "لینک مستقیم پست" in creation_text
    assert "رنگ" in advanced_text
    assert "عنوان نمایشی" in advanced_text
    assert "قالب‌بندی ساختاریافته تلگرام" not in advanced_text


def test_help_message_has_expandable_channel_and_payment_note():
    result = build_help_message("en-US")

    quotations = [
        block
        for block in result.blocks
        if isinstance(block, InputRichBlockExpandableBlockQuotation)
    ]

    assert len(quotations) == 1
    assert len(quotations[0].blocks) == 2


def test_dashboard_rich_message_farsi():
    result = build_dashboard_message(
        "Help center\n\nFirst instructions.",
        "fa",
    )

    assert isinstance(result, InputRichMessage)
    assert result.is_rtl is True
    assert result.blocks[0].type == "heading"
    assert result.blocks[0].text == "Help center"
    assert isinstance(result.blocks[1], InputRichBlockParagraph)


def test_dashboard_rich_message_english():
    result = build_dashboard_message(
        "Q BUTTON Settings\n\nChoose your interface language.",
        "en-US",
    )

    assert result.is_rtl is False
    assert result.blocks[0].text == "Q BUTTON Settings"
    assert result.blocks[1].text == "Choose your interface language."


def test_dashboard_rich_message_dividers_separate_later_sections():
    result = build_dashboard_message(
        "Activity\n\nFirst section.\n\nSecond section.",
        "en-US",
    )

    assert isinstance(result.blocks[1], InputRichBlockParagraph)
    assert isinstance(result.blocks[2], InputRichBlockDivider)
    assert isinstance(result.blocks[3], InputRichBlockParagraph)


def test_dashboard_rich_message_notice_is_expandable():
    result = build_dashboard_message(
        "Channel access\n\nNote: The bot must be an administrator.",
        "en-US",
    )

    assert any(isinstance(block, InputRichBlockExpandableBlockQuotation) for block in result.blocks)


def test_dashboard_rich_message_rejects_empty_content():
    try:
        build_dashboard_message("  ")
    except ValueError:
        pass
    else:
        raise AssertionError("Empty dashboard message was accepted.")


def test_help_message_contains_current_plan_limits():
    result = build_help_message("fa")

    details = [block for block in result.blocks if isinstance(block, InputRichBlockDetails)]

    assert len(details) == 3
    plan_details = details[1]

    plan_text = " ".join(
        block.text for block in plan_details.blocks if isinstance(block, InputRichBlockParagraph)
    )

    assert (
        "\u06f3 \u067e\u0633\u062a \u062c\u062f\u06cc\u062f \u062f\u0631 \u0631\u0648\u0632"
        in plan_text
    )
    assert "VIP \u0633\u06cc\u200c\u0631\u0648\u0632\u0647" in plan_text
    assert "\u06f5 \u062f\u06a9\u0645\u0647" in plan_text
    assert "\u06f1\u06f0 \u062f\u06a9\u0645\u0647" in plan_text
