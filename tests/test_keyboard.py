from bot.models import Project
from bot.services.keyboard_service import build_project_keyboard


def create_project() -> Project:
    return Project(
        name="Professional-Summarizer",
        post_url="https://t.me/qeysar_dev/100",
        github_url="https://github.com/QeYsAr-Dev/Professional-Summarizer",
        readme_url="https://github.com/QeYsAr-Dev/Professional-Summarizer/blob/main/README.md",
    )


def test_keyboard_has_exactly_two_buttons() -> None:
    keyboard = build_project_keyboard(create_project())

    assert len(keyboard.inline_keyboard) == 2
    assert all(len(row) == 1 for row in keyboard.inline_keyboard)


def test_first_button_is_github_repository() -> None:
    project = create_project()
    keyboard = build_project_keyboard(project)

    button = keyboard.inline_keyboard[0][0]

    assert button.text == "GitHub Repository"
    assert button.url == project.github_url


def test_second_button_is_readme() -> None:
    project = create_project()
    keyboard = build_project_keyboard(project)

    button = keyboard.inline_keyboard[1][0]

    assert button.text == "README"
    assert button.url == project.readme_url


def test_buttons_have_no_callback_data() -> None:
    keyboard = build_project_keyboard(create_project())

    for row in keyboard.inline_keyboard:
        for button in row:
            assert button.callback_data is None


def test_buttons_have_no_emoji_or_extra_text() -> None:
    keyboard = build_project_keyboard(create_project())

    assert keyboard.inline_keyboard[0][0].text == "GitHub Repository"
    assert keyboard.inline_keyboard[1][0].text == "README"
