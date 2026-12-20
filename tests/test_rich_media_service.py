from __future__ import annotations

import json

import pytest

from bot.features.rich_media_service import (
    RichMediaAttachmentStore,
    RichMediaLimitError,
    build_media_caption,
    build_photo_caption,
    send_draft_media,
    validate_media_collection,
)


def _asset(asset_id: str = "asset-001", kind: str = "photo") -> dict[str, str]:
    return {
        "id": asset_id,
        "kind": kind,
        "file_id": f"telegram-file-{asset_id}",
        "file_unique_id": f"unique-{asset_id}",
    }


def test_attachments_are_isolated_by_owner_and_draft(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset(), limit=5)

    assert len(store.list_for_draft(11, "draft-a")) == 1
    assert store.list_for_draft(12, "draft-a") == []
    assert store.list_for_draft(11, "draft-b") == []


def test_duplicate_attachment_is_idempotent(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    first = store.attach(11, "draft-a", _asset(), limit=5)
    second = store.attach(11, "draft-a", _asset(), limit=5)

    assert first == second
    assert len(second) == 1


def test_attachment_limit_is_enforced_without_losing_existing_items(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset("one"), limit=1)

    with pytest.raises(RichMediaLimitError):
        store.attach(11, "draft-a", _asset("two"), limit=1)

    assert [item["asset_id"] for item in store.list_for_draft(11, "draft-a")] == ["one"]


def test_telegram_album_hard_limit_is_enforced(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    for index in range(10):
        store.attach(11, "draft-a", _asset(f"asset-{index}"), limit=10)

    with pytest.raises(RichMediaLimitError):
        store.attach(11, "draft-a", _asset("asset-10"), limit=11)


def test_remove_and_delete_draft_are_owner_scoped(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset("one"), limit=5)
    store.attach(11, "draft-a", _asset("two", "video"), limit=5)

    remaining = store.remove(11, "draft-a", 0)
    assert [item["asset_id"] for item in remaining] == ["two"]
    assert store.delete_draft(11, "draft-a") is True
    assert store.delete_draft(11, "draft-a") is False
    assert store.list_for_draft(11, "draft-a") == []


def test_invalid_attachment_data_is_rejected(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")

    with pytest.raises(ValueError):
        store.attach(11, "draft-a", {"id": "bad", "kind": "archive", "file_id": "x"}, limit=5)

    with pytest.raises(ValueError):
        store.list_for_draft(0, "draft-a")


def test_caption_escapes_user_content_and_supports_rich_blocks():
    draft = {
        "title": "Hello <world>",
        "blocks": [
            {"type": "paragraph", "text": "A & B"},
            {"type": "heading", "text": "Details"},
            {"type": "quote", "text": "Quoted <text>"},
            {"type": "code", "text": "print('ok')"},
            {"type": "link", "text": "Open", "url": "https://example.com"},
            {"type": "divider"},
        ],
    }

    caption = build_media_caption(draft)

    assert "Hello &lt;world&gt;" in caption
    assert "A &amp; B" in caption
    assert "<b>Details</b>" in caption
    assert "<blockquote>Quoted &lt;text&gt;</blockquote>" in caption
    assert '<a href="https://example.com">Open</a>' in caption


def test_caption_limit_is_checked():
    with pytest.raises(RichMediaLimitError):
        build_media_caption(
            {"title": "Title", "blocks": [{"type": "paragraph", "text": "x" * 1100}]}
        )


def test_media_collection_rejects_mixed_documents_and_photo_video_is_valid():
    validate_media_collection([_asset("photo", "photo"), _asset("video", "video")])

    with pytest.raises(RichMediaLimitError):
        validate_media_collection([_asset("photo", "photo"), _asset("doc", "document")])

    with pytest.raises(RichMediaLimitError):
        validate_media_collection([_asset(str(index)) for index in range(11)])


def test_document_attachment_ignores_legacy_upload_caption(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    attached = store.attach(
        11,
        "draft-a",
        {
            **_asset("document-1", "document"),
            "caption": "Legacy document caption",
        },
        limit=5,
    )
    assert attached[0]["kind"] == "document"
    assert "caption" not in attached[0]


def test_attachment_storage_uses_versioned_json(tmp_path):
    path = tmp_path / "attachments.json"
    store = RichMediaAttachmentStore(path)
    store.attach(11, "draft-a", _asset(), limit=5)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert "11:draft-a" in payload["drafts"]



def test_photo_attachment_preserves_caption_credit_and_spoiler(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    attached = store.attach(
        11,
        "draft-a",
        {
            **_asset(),
            "caption": "  Sunset <view>  ",
            "credit": "  Photo team  ",
            "has_spoiler": True,
        },
        limit=5,
    )
    assert attached[0]["caption"] == "Sunset <view>"
    assert attached[0]["credit"] == "Photo team"
    assert attached[0]["has_spoiler"] is True


def test_photo_metadata_can_be_updated_and_cleared_without_changing_asset_identity(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset(), limit=5)
    updated = store.update_photo_metadata(
        11,
        "draft-a",
        0,
        caption="A view",
        credit="Studio",
        has_spoiler=True,
    )
    assert updated[0]["asset_id"] == "asset-001"
    assert updated[0]["caption"] == "A view"
    assert updated[0]["credit"] == "Studio"
    assert updated[0]["has_spoiler"] is True

    cleared = store.update_photo_metadata(
        11,
        "draft-a",
        0,
        caption="",
        credit="",
        has_spoiler=False,
    )
    assert cleared[0] == {
        "asset_id": "asset-001",
        "kind": "photo",
        "file_id": "telegram-file-asset-001",
        "file_unique_id": "unique-asset-001",
    }


def test_photo_metadata_rejects_non_photo_assets_and_invalid_lengths(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset(kind="video"), limit=5)
    with pytest.raises(ValueError, match="only be applied to photo attachments"):
        store.update_photo_metadata(11, "draft-a", 0, has_spoiler=True)
    with pytest.raises(ValueError, match="1024"):
        store.attach(11, "draft-a", {**_asset("photo-2"), "caption": "x" * 1025}, limit=5)


def test_photo_caption_escapes_caption_and_credit_and_checks_total_limit():
    rendered = build_photo_caption(
        "<b>Draft</b>",
        {"caption": "Sun <set>", "credit": "A & B"},
        include_draft_caption=True,
    )
    assert "<b>Draft</b>" in rendered
    assert "Sun &lt;set&gt;" in rendered
    assert "<i>— A &amp; B</i>" in rendered
    with pytest.raises(RichMediaLimitError):
        build_photo_caption("x" * 1000, {"caption": "y" * 30}, include_draft_caption=True)


def test_send_single_photo_applies_caption_credit_and_spoiler(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {**_asset(), "caption": "Photo caption", "credit": "Photo source", "has_spoiler": True},
        limit=5,
    )
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_photo(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=7)

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
        )
    )
    assert result.message_id == 7
    assert "Photo caption" in captured["caption"]
    assert "Photo source" in captured["caption"]
    assert captured["has_spoiler"] is True


def test_photo_album_uses_individual_captions_and_spoiler_flags(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {**_asset("one"), "caption": "First photo", "credit": "Source one", "has_spoiler": True},
        limit=5,
    )
    store.attach(
        11,
        "draft-a",
        {**_asset("two"), "caption": "Second photo", "credit": "Source two"},
        limit=5,
    )
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_media_group(self, **kwargs):
            captured.update(kwargs)
            return [SimpleNamespace(message_id=8), SimpleNamespace(message_id=9)]

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
        )
    )
    first, second = captured["media"]
    assert result.message_id == 8
    assert "Body" in first.caption
    assert "First photo" in first.caption and "Source one" in first.caption
    assert first.has_spoiler is True
    assert "Second photo" in second.caption and "Source two" in second.caption
    assert second.has_spoiler is False



def test_video_caption_metadata_is_preserved_for_new_attachments(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    attached = store.attach(
        11,
        "draft-a",
        {
            **_asset(kind="video"),
            "caption": "Existing video caption",
            "credit": "Video source",
            "has_spoiler": True,
        },
        limit=5,
    )
    assert attached[0]["kind"] == "video"
    assert attached[0]["caption"] == "Existing video caption"
    assert attached[0]["credit"] == "Video source"
    assert attached[0]["has_spoiler"] is True


def test_animation_attachment_preserves_caption_credit_and_spoiler(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    attached = store.attach(
        11,
        "draft-a",
        {
            **_asset(kind="animation"),
            "caption": "Animated caption",
            "credit": "GIF source",
            "has_spoiler": True,
        },
        limit=5,
    )
    assert attached[0]["kind"] == "animation"
    assert attached[0]["caption"] == "Animated caption"
    assert attached[0]["credit"] == "GIF source"
    assert attached[0]["has_spoiler"] is True


def test_media_metadata_updates_video_and_animation_and_preserves_identity(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset("video-1", "video"), limit=5)
    store.attach(11, "draft-a", _asset("gif-1", "animation"), limit=5)
    video, animation = store.update_media_metadata(
        11,
        "draft-a",
        0,
        caption="Video caption",
        credit="Video credit",
        has_spoiler=True,
    )
    assert video["asset_id"] == "video-1"
    assert video["caption"] == "Video caption"
    assert video["credit"] == "Video credit"
    assert video["has_spoiler"] is True
    updated = store.update_media_metadata(
        11, "draft-a", 1, caption="GIF caption", has_spoiler=True
    )
    assert updated[1]["asset_id"] == "gif-1"
    assert updated[1]["caption"] == "GIF caption"
    assert updated[1]["has_spoiler"] is True


def test_media_caption_escapes_video_and_animation_metadata():
    from bot.features.rich_media_service import build_media_item_caption

    video = build_media_item_caption(
        "<b>Draft</b>",
        {"caption": "Video <caption>", "credit": "A & B"},
        include_draft_caption=True,
    )
    animation = build_media_item_caption(
        "",
        {"caption": "GIF caption", "credit": "GIF source"},
        include_draft_caption=False,
    )
    assert "Video &lt;caption&gt;" in video
    assert "A &amp; B" in video
    assert "GIF caption" in animation
    assert "GIF source" in animation


def test_send_single_video_applies_caption_credit_and_spoiler(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {
            **_asset(kind="video"),
            "caption": "Video caption",
            "credit": "Video source",
            "has_spoiler": True,
        },
        limit=5,
    )
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_video(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=21)

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
        )
    )
    assert result.message_id == 21
    assert "Body" in captured["caption"]
    assert "Video caption" in captured["caption"]
    assert "Video source" in captured["caption"]
    assert captured["has_spoiler"] is True


def test_send_single_animation_uses_send_animation_and_metadata(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {
            **_asset(kind="animation"),
            "caption": "GIF caption",
            "credit": "GIF source",
            "has_spoiler": True,
        },
        limit=5,
    )
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_animation(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=22)

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
        )
    )
    assert result.message_id == 22
    assert captured["animation"] == "telegram-file-asset-001"
    assert "Body" in captured["caption"]
    assert "GIF caption" in captured["caption"]
    assert "GIF source" in captured["caption"]
    assert captured["has_spoiler"] is True


def test_video_album_keeps_individual_metadata_and_spoiler_flags(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {
            **_asset("video-one", "video"),
            "caption": "First clip",
            "credit": "Source one",
            "has_spoiler": True,
        },
        limit=5,
    )
    store.attach(
        11,
        "draft-a",
        {
            **_asset("video-two", "video"),
            "caption": "Second clip",
            "credit": "Source two",
        },
        limit=5,
    )
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_media_group(self, **kwargs):
            captured.update(kwargs)
            return [SimpleNamespace(message_id=41), SimpleNamespace(message_id=42)]

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
        )
    )
    first, second = captured["media"]
    assert result.message_id == 41
    assert "First clip" in first.caption and "Source one" in first.caption
    assert first.has_spoiler is True
    assert "Second clip" in second.caption and "Source two" in second.caption
    assert second.has_spoiler is False


def test_animation_with_other_media_is_sent_sequentially_in_order(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset("photo-1", "photo"), limit=5)
    store.attach(11, "draft-a", _asset("gif-1", "animation"), limit=5)
    store.attach(11, "draft-a", _asset("video-1", "video"), limit=5)
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    calls = []
    reply_markup = object()

    class Bot:
        async def send_photo(self, **kwargs):
            calls.append(("photo", kwargs))
            return SimpleNamespace(message_id=31)

        async def send_animation(self, **kwargs):
            calls.append(("animation", kwargs))
            return SimpleNamespace(message_id=32)

        async def send_video(self, **kwargs):
            calls.append(("video", kwargs))
            return SimpleNamespace(message_id=33)

    result = asyncio.run(
        send_draft_media(
            Bot(),
            -1001,
            11,
            {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
            reply_markup=reply_markup,
        )
    )
    assert result.message_id == 31
    assert [kind for kind, _kwargs in calls] == ["photo", "animation", "video"]
    assert calls[0][1]["reply_markup"] is reply_markup
    assert all("reply_markup" not in kwargs for _kind, kwargs in calls[1:])


def test_effective_media_limit_uses_plan_global_setting_and_telegram_cap(monkeypatch):
    from bot.features import media_studio
    from bot.features.rich_media_service import effective_media_limit
    from bot.services import plan_service

    monkeypatch.setattr(media_studio, "_allowed", lambda _user_id: True)
    monkeypatch.setattr(
        media_studio,
        "_settings",
        lambda: {"max_media_per_message": 8},
    )
    monkeypatch.setattr(plan_service, "get_feature_limit", lambda _user_id, _name: 5)
    assert effective_media_limit(1001) == 5

    monkeypatch.setattr(plan_service, "get_feature_limit", lambda _user_id, _name: 20)
    assert effective_media_limit(1001) == 8

    monkeypatch.setattr(
        media_studio,
        "_settings",
        lambda: {"max_media_per_message": 50},
    )
    assert effective_media_limit(1001) == 10


def test_effective_media_limit_rejects_zero_plan_quota(monkeypatch):
    from bot.features import media_studio
    from bot.features.rich_media_service import RichMediaLimitError, effective_media_limit
    from bot.services import plan_service

    monkeypatch.setattr(media_studio, "_allowed", lambda _user_id: True)
    monkeypatch.setattr(
        media_studio,
        "_settings",
        lambda: {"max_media_per_message": 8},
    )
    monkeypatch.setattr(plan_service, "get_feature_limit", lambda _user_id, _name: 0)

    with pytest.raises(RichMediaLimitError):
        effective_media_limit(1001)


def test_audio_voice_and_document_metadata_are_normalized_and_updated(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(
        11,
        "draft-a",
        {
            "id": "audio-asset", "kind": "audio", "file_id": "audio-file-id",
            "caption": "Track notes", "credit": "Label", "title": "Track",
            "performer": "Artist",
        },
        limit=5,
    )
    store.attach(
        11, "draft-a", {
            "id": "voice-asset", "kind": "voice", "file_id": "voice-file-id",
            "caption": "Voice note", "credit": "Speaker",
        }, limit=5,
    )
    store.attach(
        11, "draft-a", {
            "id": "doc-asset", "kind": "document", "file_id": "doc-file-id",
            "caption": "Legacy document caption", "credit": "Legacy source",
        }, limit=5,
    )
    audio = store.list_for_draft(11, "draft-a")[0]
    assert audio["title"] == "Track"
    assert audio["performer"] == "Artist"
    store.update_media_metadata(11, "draft-a", 0, title="", performer="Composer")
    updated = store.list_for_draft(11, "draft-a")[0]
    assert "title" not in updated
    assert updated["performer"] == "Composer"
    assert store.list_for_draft(11, "draft-a")[1]["caption"] == "Voice note"
    document = store.list_for_draft(11, "draft-a")[2]
    assert "caption" not in document and "credit" not in document


def test_audio_title_and_performer_are_rejected_for_non_audio(tmp_path):
    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", _asset("photo-1", "photo"), limit=5)
    with pytest.raises(ValueError, match="require an audio attachment"):
        store.update_media_metadata(11, "draft-a", 0, title="Not audio")


def test_media_collection_rejects_mixed_audio_or_document_albums():
    from bot.features.rich_media_service import validate_media_collection

    with pytest.raises(RichMediaLimitError, match="cannot be mixed"):
        validate_media_collection([_asset("audio-1", "audio"), _asset("photo-1", "photo")])
    with pytest.raises(RichMediaLimitError, match="cannot be mixed"):
        validate_media_collection([_asset("doc-1", "document"), _asset("video-1", "video")])


def test_send_single_audio_applies_caption_credit_title_and_performer(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", {
        "id": "audio-1", "kind": "audio", "file_id": "audio-file-id",
        "caption": "Track caption", "credit": "Track source",
        "title": "Track title", "performer": "Performer",
    }, limit=5)
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_audio(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=51)

    result = asyncio.run(send_draft_media(
        Bot(), -1001, 11,
        {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
    ))
    assert result.message_id == 51
    assert captured["audio"] == "audio-file-id"
    assert captured["title"] == "Track title"
    assert captured["performer"] == "Performer"
    assert "Body" in captured["caption"]
    assert "Track caption" in captured["caption"]
    assert "Track source" in captured["caption"]


def test_send_single_voice_applies_caption_and_credit(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", {
        "id": "voice-1", "kind": "voice", "file_id": "voice-file-id",
        "caption": "Voice caption", "credit": "Speaker",
    }, limit=5)
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_voice(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=52)

    result = asyncio.run(send_draft_media(
        Bot(), -1001, 11,
        {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
    ))
    assert result.message_id == 52
    assert captured["voice"] == "voice-file-id"
    assert "Voice caption" in captured["caption"]
    assert "Speaker" in captured["caption"]


def test_send_document_preserves_legacy_caption_compatibility(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", {
        "id": "doc-1", "kind": "document", "file_id": "doc-file-id",
        "caption": "Legacy document caption", "credit": "Legacy source",
    }, limit=5)
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_document(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(message_id=53)

    result = asyncio.run(send_draft_media(
        Bot(), -1001, 11,
        {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
    ))
    assert result.message_id == 53
    assert captured["document"] == "doc-file-id"
    assert "Body" in captured["caption"]
    assert "Legacy document caption" not in captured["caption"]
    assert "Legacy source" not in captured["caption"]


def test_audio_album_uses_input_media_audio_with_metadata(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from bot.features import rich_media_service as service

    store = RichMediaAttachmentStore(tmp_path / "attachments.json")
    store.attach(11, "draft-a", {
        "id": "audio-1", "kind": "audio", "file_id": "audio-1",
        "title": "First", "performer": "Artist A",
    }, limit=5)
    store.attach(11, "draft-a", {
        "id": "audio-2", "kind": "audio", "file_id": "audio-2",
        "title": "Second", "performer": "Artist B",
    }, limit=5)
    monkeypatch.setattr(service, "RichMediaAttachmentStore", lambda: store)
    monkeypatch.setattr(service, "effective_media_limit", lambda _owner: 5)
    captured = {}

    class Bot:
        async def send_media_group(self, **kwargs):
            captured.update(kwargs)
            return [SimpleNamespace(message_id=61), SimpleNamespace(message_id=62)]

        async def edit_message_reply_markup(self, **_kwargs):
            return None

    result = asyncio.run(send_draft_media(
        Bot(), -1001, 11,
        {"id": "draft-a", "title": "Draft", "blocks": [{"type": "paragraph", "text": "Body"}]},
    ))
    assert result.message_id == 61
    first, second = captured["media"]
    assert first.title == "First" and first.performer == "Artist A"
    assert second.title == "Second" and second.performer == "Artist B"
