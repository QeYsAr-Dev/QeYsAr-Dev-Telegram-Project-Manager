from bot.handlers.q_reactions import _settings_keyboard
from bot.services.q_reactions_service import (
    REACTION_OPTIONS,
    TELEGRAM_STANDARD_REACTIONS,
    QReactionStorage,
    build_project_keyboard,
)


def test_reaction_catalog_contains_all_telegram_standard_emojis():
    assert len(TELEGRAM_STANDARD_REACTIONS) == 73
    assert len(REACTION_OPTIONS) == 73
    assert len(set(REACTION_OPTIONS.values())) == 73
    assert list(REACTION_OPTIONS)[:4] == ["heart", "like", "dislike", "fire"]


def test_reaction_picker_is_a_five_column_paginated_grid():
    project_id = "a" * 32

    first_page = _settings_keyboard(project_id, {"choices": {}}, page=0)
    first_grid = [
        row for row in first_page.inline_keyboard
        if row and row[0].callback_data.startswith("qrx:toggle:")
    ]
    first_buttons = [button for row in first_grid for button in row]

    assert len(first_buttons) == 20
    assert all(len(row) <= 5 for row in first_grid)
    assert all(len(button.callback_data.encode("utf-8")) <= 64 for button in first_buttons)

    last_page = _settings_keyboard(project_id, {"choices": {}}, page=3)
    last_grid = [
        row for row in last_page.inline_keyboard
        if row and row[0].callback_data.startswith("qrx:toggle:")
    ]
    assert sum(len(row) for row in last_grid) == 13


def test_post_keyboard_renders_all_enabled_reactions_in_compact_rows(tmp_path):
    storage = QReactionStorage(tmp_path / "reactions.json")
    project_id = "project-all-reactions"
    chat_id = -100123456789
    message_id = 77

    for reaction_key in REACTION_OPTIONS:
        storage.set_enabled(
            project_id,
            chat_id,
            message_id,
            reaction_key,
            True,
        )

    keyboard = build_project_keyboard(
        {
            "id": project_id,
            "chat_id": chat_id,
            "message_id": message_id,
            "buttons": [],
            "layout": "vertical",
        },
        storage,
    )

    reaction_rows = keyboard.inline_keyboard
    reaction_buttons = [button for row in reaction_rows for button in row]

    assert len(reaction_buttons) == 73
    assert all(len(row) <= 5 for row in reaction_rows)
    assert all(len(button.callback_data.encode("utf-8")) <= 64 for button in reaction_buttons)