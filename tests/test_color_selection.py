from bot.handlers.button_builder import style_keyboard
from bot.handlers.project_management import _style_keyboard
from bot.services.language_service import get_text


def test_color_selection_labels_include_consistent_color_symbols():
    keyboard = style_keyboard("fa")
    buttons = [button for row in keyboard.inline_keyboard for button in row]

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 2]
    assert [button.text for button in buttons] == ["⚪️ شفاف", "🔵 آبی", "🟢 سبز", "🔴 قرمز"]
    assert [button.style for button in buttons] == [None, "primary", "success", "danger"]
    assert all(
        button.text.startswith(symbol)
        for button, symbol in zip(buttons, ["⚪️", "🔵", "🟢", "🔴"], strict=False)
    )


def test_color_selection_has_english_labels():
    keyboard = style_keyboard("en-US")
    buttons = [button for row in keyboard.inline_keyboard for button in row]

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 2]
    assert [button.text for button in buttons] == [
        "⚪️ Transparent",
        "🔵 Blue",
        "🟢 Green",
        "🔴 Red",
    ]
    assert [button.style for button in buttons] == [None, "primary", "success", "danger"]


def test_persian_language_text_is_not_mojibake():
    text = get_text("fa", "button_title")

    assert isinstance(text, str)
    assert "عنوان" in text
    assert "دکمه" in text
    assert "مخاطب" in text
    assert "\\ufffd" not in text

    mojibake_markers = ("ط§", "ظ…", "Ø", "Ù", "Ã", "Â", "â€", "ï»")
    assert not any(marker in text for marker in mojibake_markers)


def test_management_color_selector_uses_same_labels_and_styles():
    keyboard = _style_keyboard("project-id", 0, "fa")
    buttons = [button for row in keyboard.inline_keyboard[:2] for button in row]

    assert [button.text for button in buttons] == ["⚪️ شفاف", "🔵 آبی", "🟢 سبز", "🔴 قرمز"]
    assert [button.style for button in buttons] == [None, "primary", "success", "danger"]


def test_free_count_selector_offers_five_choices():
    from bot.handlers.button_builder import count_keyboard

    keyboard = count_keyboard(5)
    assert [button.text for row in keyboard.inline_keyboard for button in row] == [
        "1",
        "2",
        "3",
        "4",
        "5",
    ]


def test_premium_count_selector_offers_ten_choices():
    from bot.handlers.button_builder import count_keyboard

    keyboard = count_keyboard(10)
    assert [button.text for row in keyboard.inline_keyboard for button in row] == [
        str(number) for number in range(1, 11)
    ]
