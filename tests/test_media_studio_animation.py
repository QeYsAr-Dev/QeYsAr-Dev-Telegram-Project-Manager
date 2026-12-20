from __future__ import annotations

from types import SimpleNamespace


def test_media_studio_extracts_telegram_animation():
    from bot.features.media_studio import _extract

    animation = SimpleNamespace(file_id="gif-file-id", file_unique_id="gif-unique-id")
    message = SimpleNamespace(animation=animation, photo=None, video=None, document=None)

    assert _extract(message) == ("animation", "gif-file-id", "gif-unique-id")


def test_media_studio_accepts_animation_in_default_settings(monkeypatch):
    from bot.features import media_studio

    monkeypatch.setattr(media_studio, "read_json", lambda _path, default: default)

    assert "animation" in media_studio._settings()["enabled_types"]


def test_media_studio_upgrades_legacy_default_settings_to_include_animation(monkeypatch):
    from bot.features import media_studio

    legacy = {
        "enabled": True,
        "enabled_types": ["photo", "video", "document"],
        "max_assets_per_user": 100,
        "max_media_per_message": 5,
    }
    monkeypatch.setattr(media_studio, "read_json", lambda _path, _default: legacy)

    assert media_studio._settings()["enabled_types"] == [
        "photo", "video", "animation", "audio", "voice", "document"
    ]


def test_media_studio_preserves_custom_type_restrictions(monkeypatch):
    from bot.features import media_studio

    custom = {
        "enabled": True,
        "enabled_types": ["photo", "video"],
        "max_assets_per_user": 100,
        "max_media_per_message": 5,
    }
    monkeypatch.setattr(media_studio, "read_json", lambda _path, _default: custom)

    assert media_studio._settings()["enabled_types"] == ["photo", "video"]


def test_media_studio_extracts_audio_and_voice_messages():
    from bot.features.media_studio import _extract

    audio = SimpleNamespace(file_id="audio-file-id", file_unique_id="audio-unique-id")
    voice = SimpleNamespace(file_id="voice-file-id", file_unique_id="voice-unique-id")
    base = {"animation": None, "photo": None, "video": None, "document": None}
    assert _extract(SimpleNamespace(**{**base, "audio": audio, "voice": None})) == (
        "audio", "audio-file-id", "audio-unique-id"
    )
    assert _extract(SimpleNamespace(**{**base, "audio": None, "voice": voice})) == (
        "voice", "voice-file-id", "voice-unique-id"
    )


def test_media_studio_default_settings_include_audio_and_voice(monkeypatch):
    from bot.features import media_studio

    monkeypatch.setattr(media_studio, "read_json", lambda _path, default: default)
    assert {"audio", "voice"}.issubset(set(media_studio._settings()["enabled_types"]))


def test_media_studio_upgrades_previous_feature20_defaults(monkeypatch):
    from bot.features import media_studio

    legacy = {
        "enabled": True,
        "enabled_types": ["photo", "video", "animation", "document"],
        "max_assets_per_user": 100,
        "max_media_per_message": 5,
    }
    monkeypatch.setattr(media_studio, "read_json", lambda _path, _default: legacy)
    assert media_studio._settings()["enabled_types"] == [
        "photo", "video", "animation", "audio", "voice", "document"
    ]
