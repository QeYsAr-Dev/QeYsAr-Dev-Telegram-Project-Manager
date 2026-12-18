from __future__ import annotations

import json

import pytest

from bot.features.rich_form_service import (
    RichFormAttachmentStore,
    RichFormError,
    form_start_url,
)


def test_form_attachment_store_attaches_replaces_and_detaches(tmp_path):
    store = RichFormAttachmentStore(tmp_path / "forms.json")

    assert store.get_form_id(123, "draft_01") is None
    assert store.attach(123, "draft_01", "0123456789") is None
    assert store.get_form_id(123, "draft_01") == "0123456789"
    assert store.attach(123, "draft_01", "abcdef1234") == "0123456789"
    assert store.get_form_id(123, "draft_01") == "abcdef1234"
    assert store.detach(123, "draft_01") == "abcdef1234"
    assert store.get_form_id(123, "draft_01") is None


def test_form_attachment_store_deletes_only_selected_draft(tmp_path):
    store = RichFormAttachmentStore(tmp_path / "forms.json")
    store.attach(123, "draft_a", "0123456789")
    store.attach(123, "draft_b", "abcdef1234")

    assert store.delete_draft(123, "draft_a") is True
    assert store.delete_draft(123, "draft_a") is False
    assert store.get_form_id(123, "draft_b") == "abcdef1234"


def test_form_attachment_storage_is_owner_scoped(tmp_path):
    store = RichFormAttachmentStore(tmp_path / "forms.json")
    store.attach(123, "draft_a", "0123456789")

    assert store.get_form_id(456, "draft_a") is None
    assert store.get_form_id(123, "draft_a") == "0123456789"


def test_form_attachment_store_rejects_invalid_identifiers(tmp_path):
    store = RichFormAttachmentStore(tmp_path / "forms.json")

    with pytest.raises(ValueError):
        store.attach(0, "draft_a", "0123456789")
    with pytest.raises(ValueError):
        store.attach(123, "draft_a", "not-a-form")
    with pytest.raises(ValueError):
        store.attach(123, "../bad", "0123456789")


def test_corrupt_form_attachment_storage_is_not_overwritten(tmp_path):
    path = tmp_path / "forms.json"
    path.write_text('{"version": 99}', encoding="utf-8")
    original = path.read_text(encoding="utf-8")
    store = RichFormAttachmentStore(path)

    with pytest.raises(RichFormError):
        store.attach(123, "draft_a", "0123456789")

    assert path.read_text(encoding="utf-8") == original


def test_form_start_url_uses_telegram_deep_link():
    assert form_start_url("@Example_Bot", "0123456789") == (
        "https://t.me/example_bot?start=form_0123456789"
    )


@pytest.mark.parametrize(
    ("username", "form_id"),
    [("bad username", "0123456789"), ("ValidBot", "invalid")],
)
def test_form_start_url_rejects_invalid_values(username, form_id):
    with pytest.raises(ValueError):
        form_start_url(username, form_id)


def test_attachment_file_has_versioned_owner_draft_keys(tmp_path):
    path = tmp_path / "forms.json"
    store = RichFormAttachmentStore(path)
    store.attach(123, "draft_a", "0123456789")

    value = json.loads(path.read_text(encoding="utf-8"))
    assert value == {"version": 1, "drafts": {"123:draft_a": "0123456789"}}
