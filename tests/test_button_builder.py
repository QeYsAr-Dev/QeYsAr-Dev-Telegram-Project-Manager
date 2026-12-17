import pytest

from bot.services.button_builder_service import (
    build_button_keyboard,
    is_valid_button_url,
    normalize_button_url,
)


def sample_buttons():
    return [
        {"title": "𝐐 𝐌ember", "url": "https://example.com", "style": "primary"},
        {"title": "Ελληνικά", "url": "https://example.org", "style": "success"},
        {"title": "ورود", "url": "https://example.net", "style": "danger"},
    ]


def test_horizontal_layout_places_all_buttons_in_one_row():
    keyboard = build_button_keyboard(sample_buttons(), "horizontal")
    assert len(keyboard.inline_keyboard) == 1
    assert len(keyboard.inline_keyboard[0]) == 3


def test_vertical_layout_places_each_button_in_own_row():
    keyboard = build_button_keyboard(sample_buttons(), "vertical")
    assert len(keyboard.inline_keyboard) == 3
    assert all(len(row) == 1 for row in keyboard.inline_keyboard)


def test_mixed_layout_places_two_buttons_per_row():
    keyboard = build_button_keyboard(sample_buttons(), "mixed")
    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1]


def test_custom_titles_and_independent_styles_are_preserved():
    keyboard = build_button_keyboard(sample_buttons(), "vertical")
    buttons = [row[0] for row in keyboard.inline_keyboard]

    assert [button.text for button in buttons] == [
        "𝐐 𝐌ember",
        "Ελληνικά",
        "ورود",
    ]
    assert [button.style for button in buttons] == [
        "primary",
        "success",
        "danger",
    ]


def test_default_style_is_none():
    buttons = [{"title": "Default", "url": "https://example.com", "style": None}]
    keyboard = build_button_keyboard(buttons, "vertical")
    assert keyboard.inline_keyboard[0][0].style is None


def test_empty_keyboard_is_rejected():
    with pytest.raises(ValueError):
        build_button_keyboard([], "vertical")


def test_more_than_five_buttons_is_rejected():
    buttons = [
        {"title": f"Button {i}", "url": "https://example.com", "style": None} for i in range(6)
    ]
    with pytest.raises(ValueError):
        build_button_keyboard(buttons, "vertical")


def test_invalid_layout_is_rejected():
    with pytest.raises(ValueError):
        build_button_keyboard(sample_buttons(), "diagonal")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://example.com/path",
        "tg://resolve?domain=telegram",
    ],
)
def test_supported_urls(url):
    assert is_valid_button_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "example.com",
        "javascript:alert(1)",
        "ftp://example.com",
    ],
)
def test_unsupported_urls(url):
    assert not is_valid_button_url(url)


def test_premium_keyboard_accepts_ten_buttons():
    buttons = [
        {"title": f"Button {i}", "url": f"https://example.com/{i}", "style": None}
        for i in range(1, 11)
    ]
    keyboard = build_button_keyboard(buttons, "vertical", max_buttons=10)

    assert len(keyboard.inline_keyboard) == 10


def test_premium_keyboard_rejects_more_than_ten_buttons():
    buttons = [
        {"title": f"Button {i}", "url": f"https://example.com/{i}", "style": None}
        for i in range(1, 12)
    ]
    with pytest.raises(ValueError):
        build_button_keyboard(buttons, "vertical", max_buttons=10)


@pytest.mark.parametrize(
    ("entered", "expected"),
    [
        ("@QeYsAr_Dev", "https://t.me/QeYsAr_Dev"),
        ("t.me/QeYsAr_Dev", "https://t.me/QeYsAr_Dev"),
        ("https://t.me/QeYsAr_Dev", "https://t.me/QeYsAr_Dev"),
        ("https://example.com/path?x=1", "https://example.com/path?x=1"),
    ],
)
def test_button_urls_are_normalized(entered, expected):
    assert normalize_button_url(entered) == expected


@pytest.mark.parametrize(
    "entered",
    ["@bad", "@bad username", "javascript:alert(1)", "https://", "https://example.com:bad"],
)
def test_unsafe_or_malformed_button_urls_are_rejected(entered):
    assert normalize_button_url(entered) is None


def test_builder_converts_telegram_username_to_clickable_link():
    keyboard = build_button_keyboard(
        [{"title": "Channel", "url": "@QeYsAr_Dev", "style": None}],
        "vertical",
    )
    assert keyboard.inline_keyboard[0][0].url == "https://t.me/QeYsAr_Dev"
