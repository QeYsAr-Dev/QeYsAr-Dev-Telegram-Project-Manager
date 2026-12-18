from __future__ import annotations

import json

import pytest

from bot.features.rich_media_service import (
    RichMediaAttachmentStore,
    RichMediaLimitError,
    build_media_caption,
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
        store.attach(11, "draft-a", {"id": "bad", "kind": "audio", "file_id": "x"}, limit=5)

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


def test_attachment_storage_uses_versioned_json(tmp_path):
    path = tmp_path / "attachments.json"
    store = RichMediaAttachmentStore(path)
    store.attach(11, "draft-a", _asset(), limit=5)

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert "11:draft-a" in payload["drafts"]
