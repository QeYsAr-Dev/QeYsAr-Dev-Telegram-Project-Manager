from __future__ import annotations

import pytest

from bot.services.rich_message_visual_catalog import (
    VISUAL_BLOCKS,
    VISUAL_TYPES,
    build_visual_elements_keyboard,
    build_visual_samples_keyboard,
    get_visual_sample,
    get_visual_samples,
)


def test_visual_catalog_contains_only_supported_studio_block_types():
    allowed = {
        "paragraph", "heading", "quote", "code", "divider", "footer",
        "list", "details", "table", "math",
    }
    assert {item["type"] for item in VISUAL_BLOCKS} <= allowed
    assert {item["type"] for item in VISUAL_TYPES} == allowed
    assert len({item["slug"] for item in VISUAL_BLOCKS}) == len(VISUAL_BLOCKS)


@pytest.mark.parametrize(
    "block_type",
    [
        "paragraph", "heading", "quote", "code", "divider", "footer",
        "list", "details", "table", "math",
    ],
)
def test_each_visual_category_has_valid_examples(block_type):
    examples = get_visual_samples(block_type)
    assert examples
    for result in examples:
        block = result["block"]
        assert block["type"] == block_type
        if block_type == "divider":
            assert set(block) == {"type"}
        elif block_type == "details":
            assert block["summary"] and block["body"]
            assert isinstance(block["is_open"], bool)
        elif block_type == "table":
            assert 1 <= block["columns"] <= 20
            assert block["rows"] and all(len(row) == block["columns"] for row in block["rows"])
        elif block_type == "math":
            assert block["expression"]
            assert block["math_mode"] in {"inline", "block"}
        elif block_type == "list":
            assert block["list_style"] in {"bullet", "ordered", "checklist"}
            assert block["items"]
        else:
            assert isinstance(block["text"], str) and block["text"]
        if block_type == "heading":
            assert 1 <= block["level"] <= 6
        if block_type == "details":
            assert block["summary"] and block["body"]
            assert isinstance(block["is_open"], bool)


def test_catalog_provides_multiple_examples_for_every_textual_category():
    for block_type in (
        "paragraph", "heading", "quote", "code", "footer", "list", "details", "table"
    ):
        assert len(get_visual_samples(block_type)) >= 3
    assert len(get_visual_samples("divider")) == 1


def test_visual_examples_do_not_require_user_written_html():
    for item in VISUAL_BLOCKS:
        result = get_visual_sample(item["slug"])
        assert "<" not in str(result["block"])
        assert ">" not in str(result["block"])


def test_unknown_visual_example_or_category_is_rejected():
    with pytest.raises(ValueError):
        get_visual_sample("not-a-real-block")
    with pytest.raises(ValueError):
        get_visual_samples("unknown")


def test_visual_sample_is_returned_as_a_copy():
    first = get_visual_sample("paragraph")
    first["block"]["text"] = "changed"
    second = get_visual_sample("paragraph")
    assert second["block"]["text"] != "changed"


def test_visual_heading_sample_defaults_to_h3_until_user_selects_another_level():
    sample = get_visual_sample("heading")
    assert sample["block"]["level"] == 3


def test_visual_category_keyboard_shows_supported_element_types():
    keyboard = build_visual_elements_keyboard("d" * 32, "en")
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert callbacks[:len(VISUAL_TYPES)] == [
        f"studio:visual-type:{item['type']}:{'d' * 32}" for item in VISUAL_TYPES
    ]
    assert callbacks[-1] == f"studio:open:{'d' * 32}"


@pytest.mark.parametrize(
    "block_type", ["paragraph", "heading", "quote", "code", "divider", "footer", "list"]
)
def test_visual_sample_keyboard_uses_individual_example_callbacks(block_type):
    keyboard = build_visual_samples_keyboard(block_type, "d" * 32, "en")
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    expected = [
        f"studio:visual-add:{item['slug']}:{'d' * 32}"
        for item in get_visual_samples(block_type)
    ]
    assert callbacks[:-1] == expected
    assert callbacks[-1] == f"studio:visual:{'d' * 32}"


def test_visual_list_sample_returns_nested_data_as_a_defensive_copy():
    first = get_visual_sample("list_bullets")
    first["block"]["items"][0]["text"] = "changed"
    second = get_visual_sample("list_bullets")
    assert second["block"]["items"][0]["text"] == "مورد اول"


@pytest.mark.parametrize(
    ("slug", "quote_style", "has_credit"),
    [
        ("quote", "standard", False),
        ("q_expandable", "expandable", True),
        ("q_pull_quote", "pullquote", True),
    ],
)
def test_visual_quote_examples_include_the_selected_style_and_optional_credit(
    slug, quote_style, has_credit
):
    block = get_visual_sample(slug)["block"]
    assert block["quote_style"] == quote_style
    assert ("credit" in block) is has_credit


@pytest.mark.parametrize("slug", ["details_faq", "details_open_note"])
def test_visual_details_examples_include_summary_body_and_open_state(slug):
    block = get_visual_sample(slug)["block"]
    assert block["type"] == "details"
    assert block["summary"]
    assert block["body"]
    assert isinstance(block["is_open"], bool)


def test_visual_details_category_is_available_in_picker():
    assert "details" in {item["type"] for item in VISUAL_TYPES}
    keyboard = build_visual_samples_keyboard("details", "d" * 32, "en-US")
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard]
    assert callbacks[0] == "studio:visual-add:details_faq:" + "d" * 32
    assert callbacks[1] == "studio:visual-add:details_open_note:" + "d" * 32


@pytest.mark.parametrize("slug", ["table_pricing", "table_feature_matrix", "table_schedule"])
def test_visual_table_examples_are_complete_rectangular_grids(slug):
    block = get_visual_sample(slug)["block"]
    assert block["type"] == "table"
    assert block["rows"]
    assert all(len(row) == block["columns"] for row in block["rows"])
    assert all(isinstance(cell["text"], str) for row in block["rows"] for cell in row)


def test_visual_table_examples_are_returned_as_defensive_copies():
    first = get_visual_sample("table_pricing")
    first["block"]["rows"][0][0]["text"] = "changed"
    second = get_visual_sample("table_pricing")
    assert second["block"]["rows"][0][0]["text"] != "changed"



def test_math_visual_examples_are_available_in_separate_category():
    from bot.services.rich_message_visual_catalog import (
        get_visual_sample,
        get_visual_samples,
    )

    samples = get_visual_samples("math")
    assert {item["slug"] for item in samples} == {
        "math_inline_square", "math_quadratic", "math_integral"
    }
    assert get_visual_sample("math_inline_square")["block"]["math_mode"] == "inline"
    assert get_visual_sample("math_quadratic")["block"]["math_mode"] == "block"
