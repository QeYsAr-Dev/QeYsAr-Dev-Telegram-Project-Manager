from bot.handlers.project_management import (
    _delete_confirmation_keyboard,
    _edit_field_keyboard,
    _style_keyboard,
)
from bot.services.button_project_service import ButtonProjectStore
from bot.services.language_service import get_text


def save_test_project(store):
    return store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/100",
        chat_id=-1001234567890,
        message_id=100,
        buttons=[
            {"title": "My Portfolio", "url": "https://example.com/portfolio", "style": None},
            {"title": "My Custom Link", "url": "https://example.com/custom", "style": "primary"},
            {"title": "Contact Me", "url": "https://example.com/contact", "style": "success"},
        ],
        layout="vertical",
        max_buttons=5,
    )


def test_custom_title_and_url_are_independently_editable(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_test_project(store)
    original = saved["buttons"]

    updated_title = store.update_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
        changes={"title": "QeYsAr Personal Website"},
    )

    assert updated_title["buttons"][1]["title"] == "QeYsAr Personal Website"
    assert updated_title["buttons"][0] == original[0]
    assert updated_title["buttons"][2] == original[2]

    updated_url = store.update_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
        changes={"url": "https://example.org/new-destination"},
    )

    assert updated_url["buttons"][1] == {
        "title": "QeYsAr Personal Website",
        "url": "https://example.org/new-destination",
        "style": "primary",
    }

    assert updated_url["buttons"][0] == original[0]
    assert updated_url["buttons"][2] == original[2]
    assert store.get_for_user(saved["id"], 1001) == updated_url


def test_management_back_buttons_are_localized():
    project_id = "test-project"
    index = 1

    for language in ("fa", "en-US"):
        cases = [
            (
                _edit_field_keyboard(project_id, index, language),
                f"projects:open:{project_id}",
            ),
            (
                _style_keyboard(project_id, index, language),
                f"projects:edit:{project_id}:{index}",
            ),
            (
                _delete_confirmation_keyboard(language, project_id),
                f"projects:open:{project_id}",
            ),
        ]

        for keyboard, expected_callback in cases:
            buttons = [
                button
                for row in keyboard.inline_keyboard
                for button in row
                if button.callback_data == expected_callback
            ]

            assert len(buttons) == 1
            assert buttons[0].text == get_text(language, "back")
            assert "??" not in buttons[0].text


def test_deleting_one_custom_button_preserves_other_buttons(tmp_path):
    store = ButtonProjectStore(tmp_path / "button_projects.json")
    saved = save_test_project(store)

    updated = store.delete_button(
        project_id=saved["id"],
        owner_id=1001,
        button_index=1,
    )

    assert updated["buttons"] == [
        saved["buttons"][0],
        saved["buttons"][2],
    ]

    assert store.get_for_user(saved["id"], 1001)["buttons"] == updated["buttons"]
