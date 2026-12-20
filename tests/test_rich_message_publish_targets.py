from __future__ import annotations

from bot.handlers import rich_message_studio as handler


def _channel(index: int) -> dict:
    return {
        "chat_id": -1001234500000 - index,
        "title": f"Project channel {index}",
        "username": f"project_channel_{index}",
    }


def _buttons(keyboard):
    return [button for row in keyboard.inline_keyboard for button in row]


def test_publish_channel_picker_paginates_registered_channels_in_order():
    draft_id = "a" * 32
    channels = [_channel(index) for index in range(19)]

    first_page = handler._publish_channel_keyboard(draft_id, channels, "en-US")
    first_buttons = _buttons(first_page)
    first_targets = [
        button.callback_data
        for button in first_buttons
        if button.callback_data.startswith("studio:pub:")
    ]

    assert len(first_targets) == handler.PUBLISH_CHANNEL_PAGE_SIZE
    assert first_targets[0] == f"studio:pub:{draft_id}:{channels[0]['chat_id']}"
    assert first_targets[-1] == f"studio:pub:{draft_id}:{channels[7]['chat_id']}"
    assert f"studio:pubpage:{draft_id}:1" in {
        button.callback_data for button in first_buttons
    }

    middle_page = handler._publish_channel_keyboard(
        draft_id, channels, "en-US", page=1
    )
    middle_targets = [
        button.callback_data
        for button in _buttons(middle_page)
        if button.callback_data.startswith("studio:pub:")
    ]
    assert len(middle_targets) == handler.PUBLISH_CHANNEL_PAGE_SIZE
    assert middle_targets[0] == f"studio:pub:{draft_id}:{channels[8]['chat_id']}"
    assert f"studio:pubpage:{draft_id}:0" in {
        button.callback_data for button in _buttons(middle_page)
    }
    assert f"studio:pubpage:{draft_id}:2" in {
        button.callback_data for button in _buttons(middle_page)
    }

    last_page = handler._publish_channel_keyboard(
        draft_id, channels, "en-US", page=99
    )
    last_targets = [
        button.callback_data
        for button in _buttons(last_page)
        if button.callback_data.startswith("studio:pub:")
    ]
    assert len(last_targets) == 3
    assert last_targets[0] == f"studio:pub:{draft_id}:{channels[16]['chat_id']}"
    assert last_targets[-1] == f"studio:pub:{draft_id}:{channels[18]['chat_id']}"


def test_publish_channel_picker_rejects_invalid_ids_and_deduplicates():
    channels = [
        _channel(1),
        _channel(1),
        {"chat_id": True, "title": "Boolean ID"},
        {"chat_id": "-100123456789", "title": "String ID"},
        {"chat_id": 123456789, "title": "Positive ID"},
        {"chat_id": None, "title": "Missing ID"},
    ]

    valid = handler._valid_publish_channels(channels)

    assert len(valid) == 1
    assert valid[0]["chat_id"] == channels[0]["chat_id"]
    assert valid[0]["title"] == channels[0]["title"]


def test_publish_channel_picker_keeps_callback_data_within_telegram_limit():
    draft_id = "f" * 32
    channels = [_channel(123456)]

    keyboard = handler._publish_channel_keyboard(draft_id, channels, "fa")

    assert all(
        len(button.callback_data) <= 64
        for button in _buttons(keyboard)
        if button.callback_data is not None
    )


def test_publish_channel_picker_links_to_qdiamond_management_and_draft():
    draft_id = "b" * 32
    keyboard = handler._publish_channel_keyboard(
        draft_id, [_channel(1)], "fa"
    )
    callbacks = {button.callback_data for button in _buttons(keyboard)}

    assert "channels:list" in callbacks
    assert f"studio:open:{draft_id}" in callbacks


def test_publish_channel_picker_contains_no_free_text_destination_action():
    draft_id = "c" * 32
    keyboard = handler._publish_channel_keyboard(
        draft_id, [_channel(1), _channel(2)], "en-US"
    )
    callbacks = {button.callback_data for button in _buttons(keyboard)}

    assert callbacks <= {
        f"studio:pub:{draft_id}:{_channel(1)['chat_id']}",
        f"studio:pub:{draft_id}:{_channel(2)['chat_id']}",
        "channels:list",
        f"studio:open:{draft_id}",
    }


def test_channel_selection_requires_an_explicit_publish_confirmation():
    draft_id = "d" * 32
    chat_id = -1001234567890

    keyboard = handler._publish_confirmation_keyboard(draft_id, chat_id, "en-US")
    callbacks = {button.callback_data for button in _buttons(keyboard)}

    assert f"studio:pc:{draft_id}:{chat_id}" in callbacks
    assert f"studio:pb:{draft_id}" in callbacks
    assert f"studio:open:{draft_id}" in callbacks
    assert all(len(value) <= 64 for value in callbacks)
