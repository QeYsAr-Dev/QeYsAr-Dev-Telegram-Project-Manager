from __future__ import annotations

from bot.features.rich_media_handlers import _manager_keyboard


def test_photo_manager_exposes_caption_credit_and_spoiler_controls():
    keyboard = _manager_keyboard(
        "draft-123",
        [],
        [
            {
                "asset_id": "photo-123",
                "kind": "photo",
                "caption": "Caption",
                "credit": "Credit",
                "has_spoiler": True,
            }
        ],
        language="en",
        limit=5,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    labels = [button.text for button in buttons]
    callbacks = [button.callback_data for button in buttons if button.callback_data]
    assert "📝 Edit caption" in labels
    assert "🏷 Edit credit" in labels
    assert "🙈 Spoiler on" in labels
    assert "rmi:caption:draft-123:0" in callbacks
    assert "rmi:credit:draft-123:0" in callbacks
    assert "rmi:spoiler:draft-123:0" in callbacks


def test_non_visual_document_manager_preserves_legacy_no_metadata_controls():
    keyboard = _manager_keyboard(
        "draft-123",
        [],
        [{"asset_id": "document-123", "kind": "document"}],
        language="en",
        limit=5,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = [button.callback_data for button in buttons if button.callback_data]
    assert not any(value.startswith("rmi:caption:") for value in callbacks)
    assert not any(value.startswith("rmi:credit:") for value in callbacks)
    assert not any(value.startswith("rmi:spoiler:") for value in callbacks)


def test_video_and_animation_manager_expose_caption_credit_and_spoiler_controls():
    keyboard = _manager_keyboard(
        "draft-123",
        [],
        [
            {"asset_id": "video-123", "kind": "video"},
            {"asset_id": "animation-123", "kind": "animation"},
        ],
        language="en",
        limit=5,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = [button.callback_data for button in buttons if button.callback_data]
    assert callbacks.count("rmi:caption:draft-123:0") == 1
    assert callbacks.count("rmi:credit:draft-123:0") == 1
    assert callbacks.count("rmi:spoiler:draft-123:0") == 1
    assert callbacks.count("rmi:caption:draft-123:1") == 1
    assert callbacks.count("rmi:credit:draft-123:1") == 1
    assert callbacks.count("rmi:spoiler:draft-123:1") == 1


def test_audio_manager_exposes_caption_credit_title_and_performer_controls():
    keyboard = _manager_keyboard(
        "draft-audio",
        [],
        [{"asset_id": "audio-123", "kind": "audio"}],
        language="en",
        limit=5,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = [button.callback_data for button in buttons if button.callback_data]
    labels = [button.text for button in buttons]
    assert "📝 Edit caption" in labels
    assert "🏷 Edit credit" in labels
    assert "🎵 Edit title" in labels
    assert "🎤 Edit performer" in labels
    assert "rmi:title:draft-audio:0" in callbacks
    assert "rmi:performer:draft-audio:0" in callbacks
    assert not any(value.startswith("rmi:spoiler:") for value in callbacks)


def test_voice_manager_exposes_caption_and_credit_only():
    keyboard = _manager_keyboard(
        "draft-media", [], [{"asset_id": "voice-123", "kind": "voice"}],
        language="en", limit=5,
    )
    buttons = [button for row in keyboard.inline_keyboard for button in row]
    callbacks = [button.callback_data for button in buttons if button.callback_data]
    assert "rmi:caption:draft-media:0" in callbacks
    assert "rmi:credit:draft-media:0" in callbacks
    assert not any(value.startswith("rmi:spoiler:") for value in callbacks)
    assert not any(value.startswith("rmi:title:") for value in callbacks)
