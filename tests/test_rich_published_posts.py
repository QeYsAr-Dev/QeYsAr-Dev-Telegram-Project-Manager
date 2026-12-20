from __future__ import annotations

from bot.services.rich_published_posts import RichPublishedPostStore


def test_published_post_store_saves_and_lists_by_authorized_channel(tmp_path) -> None:
    store = RichPublishedPostStore(tmp_path / "posts.json")
    saved = store.save(
        chat_id=-100123,
        message_id=10,
        author_user_id=101,
        html_content="<p>First</p>",
        message_ids=[10, 11],
        attachments=[{"kind": "photo", "file_id": "file-1"}],
        channel_title="Test channel",
        channel_username="test",
    )

    assert saved["message_ids"] == [10, 11]
    assert store.get(-100123, 10)["html_content"] == "<p>First</p>"
    assert len(store.list_for_channels({-100123})) == 1
    assert store.list_for_channels({-100456}) == []


def test_published_post_store_updates_primary_message_and_removes_one_post(tmp_path) -> None:
    store = RichPublishedPostStore(tmp_path / "posts.json")
    store.save(
        chat_id=-100123,
        message_id=10,
        author_user_id=101,
        html_content="<p>First</p>",
    )

    updated = store.update_message_ids(-100123, 10, message_ids=[20, 21])
    assert updated["message_id"] == 20
    assert store.get(-100123, 10) is None
    assert store.get(-100123, 20)["message_ids"] == [20, 21]

    removed = store.remove(-100123, 20)
    assert removed is not None
    assert store.get(-100123, 20) is None


def test_published_post_store_rejects_invalid_identifiers(tmp_path) -> None:
    store = RichPublishedPostStore(tmp_path / "posts.json")
    try:
        store.save(
            chat_id=-100123,
            message_id=0,
            author_user_id=101,
            html_content="<p>Invalid</p>",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid message ID was accepted")



def test_published_post_store_replaces_post_atomically(tmp_path) -> None:
    store = RichPublishedPostStore(tmp_path / "posts.json")
    store.save(
        chat_id=-100123,
        message_id=10,
        author_user_id=101,
        html_content="<p>Old</p>",
        message_ids=[10, 11],
        attachments=[{"kind": "photo", "file_id": "old-file"}],
    )

    updated = store.replace(
        -100123,
        10,
        html_content="<p>New</p>",
        message_ids=[20, 21],
        attachments=[{"kind": "photo", "file_id": "new-file"}],
    )

    assert updated["message_id"] == 20
    assert updated["html_content"] == "<p>New</p>"
    assert updated["message_ids"] == [20, 21]
    assert store.get(-100123, 10) is None
    assert store.get(-100123, 20)["attachments"][0]["file_id"] == "new-file"
