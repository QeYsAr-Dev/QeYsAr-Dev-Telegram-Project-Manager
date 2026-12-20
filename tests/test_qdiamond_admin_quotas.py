from bot.handlers.qdiamond_store import _admin_keyboard
from bot.services.qdiamond_tiers import DEFAULT_PLANS


def test_qdiamond_admin_keyboard_exposes_button_and_media_quota_controls():
    keyboard = _admin_keyboard(DEFAULT_PLANS["plans"])
    callbacks = {
        button.callback_data
        for row in keyboard.inline_keyboard
        for button in row
    }

    for tier in ("diamond_1", "diamond_2", "diamond_3"):
        assert f"qdm:buttons:{tier}" in callbacks
        assert f"qdm:media:{tier}" in callbacks
