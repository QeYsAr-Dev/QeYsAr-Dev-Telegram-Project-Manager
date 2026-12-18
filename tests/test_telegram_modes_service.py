from __future__ import annotations

import pytest

from bot.features.feature_settings_store import READ_ONLY_DISABLED, FeatureSettingsStore
from bot.features.telegram_modes_service import (
    TelegramModesStorage,
    business_reply_allowed,
    filter_inline_projects,
)


def _project(project_id: str, post_url: str, title: str) -> dict:
    return {
        "id": project_id,
        "post_url": post_url,
        "buttons": [{"title": title, "url": "https://example.com", "style": "primary"}],
    }


def test_inline_results_are_filtered_to_matching_saved_project_fields():
    projects = [
        _project("project-1", "https://t.me/channel/1", "Website"),
        _project("project-2", "https://t.me/channel/2", "Documentation"),
    ]

    results = filter_inline_projects(projects, "documentation", limit=10)

    assert [item["id"] for item in results] == ["project-2"]


def test_inline_results_limit_is_enforced():
    projects = [
        _project(f"project-{index}", f"https://t.me/channel/{index}", "Button")
        for index in range(5)
    ]
    assert len(filter_inline_projects(projects, "", limit=3)) == 3


def test_inline_results_skip_malformed_or_non_http_project_links():
    projects = [
        {"id": "bad", "post_url": "javascript:alert(1)", "buttons": []},
        {"id": "good", "post_url": "https://t.me/channel/2", "buttons": []},
        {"post_url": "https://t.me/channel/3", "buttons": []},
    ]
    assert [item["id"] for item in filter_inline_projects(projects, "", limit=10)] == ["good"]


def test_business_connection_persists_rights_and_state(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    record = store.upsert_connection(
        "connection-1",
        1001,
        is_enabled=True,
        rights={"can_reply": True, "can_read_messages": False, "unsafe": "drop"},
        user_chat_id=1001,
    )

    assert record["owner_user_id"] == 1001
    assert record["rights"] == {"can_reply": True, "can_read_messages": False}
    assert store.get_connection("connection-1")["is_enabled"] is True


def test_business_inbox_stores_metadata_without_message_content(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    store.upsert_connection("connection-1", 1001, is_enabled=True, rights={"can_reply": True})

    assert store.record_business_message(
        "connection-1", 2001, 50, sender_id=3001, message_date=1_800_000_000
    )
    record = store.list_inbox("connection-1")[0]

    assert record["chat_id"] == 2001
    assert record["message_count"] == 1
    assert "text" not in record and "message_text" not in record


def test_business_message_deduplication_prevents_duplicate_counter_increment(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    store.upsert_connection("connection-1", 1001, is_enabled=True, rights={"can_reply": True})
    args = ("connection-1", 2001, 50)

    assert store.record_business_message(*args, sender_id=3001, message_date=1_800_000_000)
    assert not store.record_business_message(*args, sender_id=3001, message_date=1_800_000_000)
    assert store.list_inbox("connection-1")[0]["message_count"] == 1


def test_business_edits_and_deletions_only_update_metadata(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    store.upsert_connection("connection-1", 1001, is_enabled=True, rights={"can_reply": True})
    store.record_business_message(
        "connection-1",
        2001,
        50,
        sender_id=3001,
        message_date=1_800_000_000,
    )
    assert store.record_business_message(
        "connection-1", 2001, 50, sender_id=3001, message_date=1_800_000_000, edited=True
    )
    assert store.record_deleted_messages("connection-1", 2001, [50, 51]) == 2
    record = store.list_inbox("connection-1")[0]
    assert record["edit_count"] == 1
    assert record["deleted_message_count"] == 2


def test_business_reply_requires_active_connection_and_explicit_rights():
    connection = {
        "owner_user_id": 1001,
        "is_enabled": True,
        "rights": {"can_reply": True},
    }
    settings = {
        "business_mode_enabled": True,
        "secretary_mode_enabled": True,
        "secretary_auto_reply_text": "Thank you",
    }
    assert business_reply_allowed(connection, settings, chat_type="private", sender_id=3001)
    assert not business_reply_allowed(connection, settings, chat_type="group", sender_id=3001)
    assert not business_reply_allowed(connection, settings, chat_type="private", sender_id=1001)


def test_business_reply_is_denied_without_can_reply_or_secretary_setting():
    connection = {
        "owner_user_id": 1001,
        "is_enabled": True,
        "rights": {"can_reply": False},
    }
    settings = {
        "business_mode_enabled": True,
        "secretary_mode_enabled": True,
        "secretary_auto_reply_text": "Thank you",
    }
    assert not business_reply_allowed(connection, settings, chat_type="private", sender_id=3001)
    connection["rights"]["can_reply"] = True
    settings["secretary_mode_enabled"] = False
    assert not business_reply_allowed(connection, settings, chat_type="private", sender_id=3001)


def test_disabled_business_connections_do_not_accept_new_inbox_events(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    store.upsert_connection("connection-1", 1001, is_enabled=False, rights={"can_reply": True})
    assert not store.record_business_message(
        "connection-1", 2001, 50, sender_id=3001, message_date=1_800_000_000
    )
    assert store.list_inbox("connection-1") == []


def test_advanced_modes_settings_are_editable_and_default_to_safe_off_state(tmp_path):
    settings = FeatureSettingsStore(tmp_path)
    values = settings.get("advanced_modes")

    assert values["inline_mode_enabled"] is False
    assert values["business_mode_enabled"] is False
    assert values["secretary_mode_enabled"] is False
    assert values["inline_results_limit"] == 10
    assert "advanced_modes" not in READ_ONLY_DISABLED

    updated = settings.toggle("advanced_modes", "inline_mode_enabled")
    assert updated["inline_mode_enabled"] is True
    updated = settings.set(
        "advanced_modes",
        "secretary_auto_reply_text",
        "Thanks for contacting us.",
    )
    assert updated["secretary_auto_reply_text"] == "Thanks for contacting us."


def test_advanced_modes_settings_enforce_inline_and_inbox_limits(tmp_path):
    from bot.features.feature_settings_store import FeatureSettingsError

    settings = FeatureSettingsStore(tmp_path)
    with pytest.raises(FeatureSettingsError):
        settings.set("advanced_modes", "inline_results_limit", 0)
    with pytest.raises(FeatureSettingsError):
        settings.set("advanced_modes", "inbox_page_size", 100)


def test_deleted_business_events_are_idempotent(tmp_path):
    store = TelegramModesStorage(tmp_path / "business.json")
    store.upsert_connection("connection-1", 1001, is_enabled=True, rights={"can_reply": True})

    assert store.record_deleted_messages("connection-1", 2001, [51, 52]) == 2
    assert store.record_deleted_messages("connection-1", 2001, [52, 51]) == 0
    assert store.list_inbox("connection-1")[0]["deleted_message_count"] == 2
