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
