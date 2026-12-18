from __future__ import annotations

import pytest

from bot.services.rich_html_catalog import (
    HTML_TEMPLATES,
    build_capabilities_html,
    build_template_html,
    build_template_index_html,
    get_capability_features,
    get_html_template,
    get_template_slugs,
)
from bot.services.rich_html_validation import (
    MAX_RICH_HTML_LENGTH,
    SUPPORTED_TAGS,
    RichHTMLValidationError,
    validate_rich_html,
)


def test_catalog_contains_broad_capability_set() -> None:
    assert len(get_capability_features("fa")) >= 16
    assert len(HTML_TEMPLATES) >= 16
    assert "tg-button-row" in SUPPORTED_TAGS
    assert "tg-slideshow" in SUPPORTED_TAGS
    assert "tg-map" in SUPPORTED_TAGS


@pytest.mark.parametrize("language", ["fa", "en"])
def test_capability_guide_is_valid(language: str) -> None:
    value = build_capabilities_html(language)
    assert value.startswith("<h1>")
    assert "/richpost" in value


@pytest.mark.parametrize("language", ["fa", "en"])
def test_template_index_is_valid(language: str) -> None:
    value = build_template_index_html(language)
    assert value.startswith("<h1>")


@pytest.mark.parametrize("slug", list(HTML_TEMPLATES))
def test_every_template_is_valid(slug: str) -> None:
    assert validate_rich_html(HTML_TEMPLATES[slug]["html"])
    assert build_template_html(slug, "fa").startswith("<h2>")
    assert build_template_html(slug, "en").startswith("<h2>")


def test_get_template_returns_copy() -> None:
    original = get_html_template("article")
    assert original is not None
    original["html"] = "changed"
    assert get_html_template("article")["html"] != "changed"  # type: ignore[index]


def test_template_slugs_match_catalog() -> None:
    assert set(get_template_slugs()) == set(HTML_TEMPLATES)


def test_valid_supported_formatting_and_custom_emoji() -> None:
    value = (
        "<p><b>bold</b> <tg-spoiler>secret</tg-spoiler> "
        '<img src="tg://emoji?id=5368324170671202286"/></p>'
    )
    assert validate_rich_html(value) == value


def test_rejects_unknown_tag() -> None:
    with pytest.raises(RichHTMLValidationError, match="Unsupported HTML tag"):
        validate_rich_html("<script>alert(1)</script>")


def test_rejects_script_url() -> None:
    with pytest.raises(RichHTMLValidationError, match=r"HTTP\(S\)"):
        validate_rich_html('<a href="javascript:alert(1)">bad</a>')


def test_rejects_unsupported_css_attributes() -> None:
    with pytest.raises(RichHTMLValidationError, match="Attribute 'style'"):
        validate_rich_html('<p style="color:red">not supported</p>')


def test_rejects_private_only_web_app_button_in_channel_post() -> None:
    with pytest.raises(RichHTMLValidationError, match="private-chat-only"):
        validate_rich_html(
            '<p><tg-button type="web_app" url="https://example.com">Open</tg-button></p>'
        )


def test_rejects_invalid_button_style() -> None:
    with pytest.raises(RichHTMLValidationError, match="button style"):
        validate_rich_html(
            '<p><tg-button type="url" style="purple" url="https://example.com">Open</tg-button></p>'
        )


def test_rejects_mismatched_tags() -> None:
    with pytest.raises(RichHTMLValidationError, match="does not match"):
        validate_rich_html("<p><b>bad</p></b>")


def test_rejects_overwide_table() -> None:
    cells = "".join("<td>x</td>" for _ in range(21))
    with pytest.raises(RichHTMLValidationError, match="20 columns"):
        validate_rich_html(f"<table><tr>{cells}</tr></table>")


def test_rejects_oversized_content() -> None:
    with pytest.raises(RichHTMLValidationError, match=str(MAX_RICH_HTML_LENGTH)):
        validate_rich_html("x" * (MAX_RICH_HTML_LENGTH + 1))


def test_rejects_unsupported_named_entity() -> None:
    with pytest.raises(RichHTMLValidationError, match="Named HTML entity"):
        validate_rich_html("<p>&copy;</p>")


def test_rejects_input_outside_list_item() -> None:
    with pytest.raises(RichHTMLValidationError, match="not allowed inside"):
        validate_rich_html('<p><input type="checkbox"/></p>')


def test_valid_anchor_and_table_cell_alignment() -> None:
    html = (
        '<a name="top"></a><p><a href="#top">Back</a></p>'
        '<table bordered striped><tr><th align="center">A</th></tr>'
        '<tr><td valign="middle">B</td></tr></table>'
    )
    assert validate_rich_html(html) == html


def test_rejects_html_comments():
    with pytest.raises(RichHTMLValidationError, match="comments are not supported"):
        validate_rich_html("<p>Text</p><!-- comment -->")


def test_rejects_event_handler_attributes():
    with pytest.raises(RichHTMLValidationError, match="Attribute 'onerror'"):
        validate_rich_html('<img src="https://example.com/image.jpg" onerror="alert(1)"/>')


def test_rejects_oversized_callback_data():
    data = "x" * 65
    with pytest.raises(RichHTMLValidationError, match="64 bytes"):
        validate_rich_html(f'<p><tg-button type="callback_data" data="{data}">Run</tg-button></p>')


def test_rejects_utf8_byte_limit_even_when_python_character_count_is_lower() -> None:
    value = "ش" * (MAX_RICH_HTML_LENGTH // 2 + 1)
    assert len(value) < MAX_RICH_HTML_LENGTH
    with pytest.raises(RichHTMLValidationError, match="UTF-8 bytes"):
        validate_rich_html(value)


def test_map_accepts_official_max_zoom() -> None:
    assert validate_rich_html('<tg-map lat="0" long="0" zoom="24"/>')


def test_map_rejects_zoom_above_official_range() -> None:
    with pytest.raises(RichHTMLValidationError, match="zoom must be between 0 and 24"):
        validate_rich_html('<tg-map lat="0" long="0" zoom="25"/>')


def test_map_rejects_excessive_aspect_ratio() -> None:
    with pytest.raises(RichHTMLValidationError, match="ratio cannot exceed 20"):
        validate_rich_html('<tg-map lat="0" long="0" width="1000" height="10"/>')


def test_rejects_more_than_eight_buttons_in_a_row() -> None:
    buttons = "".join(f'<tg-button type="disabled">{i}</tg-button>' for i in range(9))
    with pytest.raises(RichHTMLValidationError, match="more than 8 buttons"):
        validate_rich_html(f"<tg-button-row>{buttons}</tg-button-row>")


def test_rejects_invalid_date_time_format() -> None:
    with pytest.raises(RichHTMLValidationError, match="date-time format grammar"):
        validate_rich_html('<tg-time unix="1647531900" format="invalid">Time</tg-time>')
