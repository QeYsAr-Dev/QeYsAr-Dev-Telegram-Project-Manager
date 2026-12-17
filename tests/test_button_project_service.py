from __future__ import annotations

import pytest

from bot.services.button_project_service import (
    ButtonProjectNotFoundError,
    ButtonProjectOwnershipError,
    ButtonProjectStore,
)


def sample_buttons():
    return [
        {"title": "First", "url": "https://example.com/1", "style": None},
        {"title": "Second", "url": "https://example.com/2", "style": "primary"},
        {"title": "Third", "url": "https://example.com/3", "style": "success"},
    ]


def save_sample(store: ButtonProjectStore, owner_id: int = 1001):
    return store.save_project(
        owner_id=owner_id,
        post_url="https://t.me/example_channel/100",
        chat_id=-1001234567890,
        message_id=100,
        buttons=sample_buttons(),
        layout="vertical",
        max_buttons=5,
    )


def test_store_starts_empty_and_creates_file(tmp_path):
    path = tmp_path / "data" / "button_projects.json"
    store = ButtonProjectStore(path)

    assert path.exists()
    assert store.list_for_user(1001) == []


def test_save_and_list_project_for_owner(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)

    projects = store.list_for_user(1001)
    assert len(projects) == 1
    assert projects[0]["id"] == saved["id"]
    assert projects[0]["owner_id"] == 1001
    assert projects[0]["buttons"] == sample_buttons()
    assert store.list_for_user(2002) == []


def test_user_cannot_open_another_users_project(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)

    with pytest.raises(ButtonProjectNotFoundError):
        store.get_for_user(saved["id"], 2002)


def test_post_cannot_be_claimed_by_another_user(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    save_sample(store, owner_id=1001)

    with pytest.raises(ButtonProjectOwnershipError):
        store.save_project(
            owner_id=2002,
            post_url="https://t.me/example_channel/100",
            chat_id=-1001234567890,
            message_id=100,
            buttons=sample_buttons(),
            layout="vertical",
            max_buttons=5,
        )


def test_update_changes_only_selected_button(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)
    before = sample_buttons()

    updated = store.update_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
        changes={"url": "https://new.example/second"},
    )

    assert updated["buttons"][0] == before[0]
    assert updated["buttons"][1] == {
        "title": "Second",
        "url": "https://new.example/second",
        "style": "primary",
    }
    assert updated["buttons"][2] == before[2]


def test_delete_removes_only_selected_button_and_preserves_order(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)

    updated = store.delete_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
    )

    assert updated["buttons"] == [sample_buttons()[0], sample_buttons()[2]]


def test_deleting_last_button_keeps_post_record_with_empty_keyboard(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/101",
        chat_id=-1001234567890,
        message_id=101,
        buttons=[sample_buttons()[0]],
        layout="vertical",
        max_buttons=5,
    )

    updated = store.delete_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=0,
    )

    assert updated["buttons"] == []
    assert store.get_for_user(saved["id"], 1001)["buttons"] == []


def test_invalid_update_does_not_change_storage(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)

    with pytest.raises(ValueError):
        store.update_button(
            project_id=saved["id"],
            owner_id=1001,
            button_index=1,
            changes={"url": "javascript:alert(1)"},
        )

    assert store.get_for_user(saved["id"], 1001)["buttons"] == sample_buttons()


def test_restore_snapshot_rolls_back_project(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_sample(store)
    updated = store.update_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=0,
        changes={"title": "Changed"},
    )

    store.restore_snapshot(
        project_id=saved["id"],
        owner_id=1001,
        snapshot=saved,
    )

    assert store.get_for_user(updated["id"], 1001)["buttons"] == sample_buttons()


def test_store_accepts_ten_buttons_for_premium_plan(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    buttons = [
        {"title": f"Button {index}", "url": f"https://example.com/{index}", "style": None}
        for index in range(1, 11)
    ]

    saved = store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/102",
        chat_id=-1001234567890,
        message_id=102,
        buttons=buttons,
        layout="mixed",
        max_buttons=10,
    )

    assert len(saved["buttons"]) == 10


def test_store_rejects_six_buttons_when_free_limit_is_five(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    buttons = [
        {"title": f"Button {index}", "url": f"https://example.com/{index}", "style": None}
        for index in range(1, 7)
    ]

    with pytest.raises(ValueError):
        store.save_project(
            owner_id=1001,
            post_url="https://t.me/example_channel/103",
            chat_id=-1001234567890,
            message_id=103,
            buttons=buttons,
            layout="mixed",
            max_buttons=5,
        )
