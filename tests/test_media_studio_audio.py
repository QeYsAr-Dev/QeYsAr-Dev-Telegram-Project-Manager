from __future__ import annotations

import pytest

from bot.features.rich_media_service import RichMediaAttachmentStore


def test_audio_title_and_performer_limits_are_enforced(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "media.json")
    with pytest.raises(ValueError, match="64 characters"):
        store.attach(7, "draft", {
            "id": "audio", "kind": "audio", "file_id": "audio-id",
            "title": "x" * 65,
        }, limit=5)


def test_audio_performer_limit_is_enforced(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "media.json")
    with pytest.raises(ValueError, match="64 characters"):
        store.attach(7, "draft", {
            "id": "audio", "kind": "audio", "file_id": "audio-id",
            "performer": "x" * 65,
        }, limit=5)


def test_voice_cannot_use_visual_spoiler_flag(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "media.json")
    with pytest.raises(ValueError, match="Spoiler settings"):
        store.attach(7, "draft", {
            "id": "voice", "kind": "voice", "file_id": "voice-id",
            "has_spoiler": True,
        }, limit=5)


def test_media_studio_saves_original_audio_title_and_performer(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import media_studio

    audio = SimpleNamespace(
        file_id="audio-id",
        file_unique_id="audio-unique",
        title="Original title",
        performer="Original artist",
    )
    async def message_answer(*_args, **_kwargs):
        return None

    message = SimpleNamespace(
        from_user=SimpleNamespace(id=77),
        animation=None,
        photo=None,
        video=None,
        audio=audio,
        voice=None,
        document=None,
        caption=None,
        answer=message_answer,
    )

    class State:
        async def clear(self):
            return None

    captured = {}
    monkeypatch.setattr(media_studio, "_allowed", lambda _user_id: True)
    monkeypatch.setattr(
        media_studio,
        "_settings",
        lambda: {
            "enabled_types": ["audio"],
            "max_assets_per_user": 100,
        },
    )

    def fake_update_json(_path, _default, updater):
        captured["assets"] = updater([])
        return captured["assets"]

    monkeypatch.setattr(media_studio, "update_json", fake_update_json)
    asyncio.run(media_studio.media_add_receive(message, State()))
    record = captured["assets"][0]
    assert record["title"] == "Original title"
    assert record["performer"] == "Original artist"
