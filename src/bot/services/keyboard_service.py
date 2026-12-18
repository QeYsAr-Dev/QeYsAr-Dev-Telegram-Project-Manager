from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.models import Project


def build_project_keyboard(project: Project) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="GitHub Repository",
                    url=project.github_url,
                )
            ],
            [
                InlineKeyboardButton(
                    text="README",
                    url=project.readme_url,
                )
            ],
        ]
    )


def build_language_keyboard() -> InlineKeyboardMarkup:
    """Build the initial language-selection keyboard."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🇺🇸 English (United States)",
                    callback_data="language:en-US",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❤️🤍💚 فارسی",
                    callback_data="language:fa",
                    style="primary",
                )
            ],
        ]
    )