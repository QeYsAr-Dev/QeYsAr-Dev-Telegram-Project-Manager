from enum import StrEnum

from aiogram.fsm.state import State, StatesGroup


class BotState(StrEnum):
    WAITING_FOR_POST = "WAITING_FOR_POST"
    POST_CONFIRMED = "POST_CONFIRMED"
    WAITING_FOR_GITHUB = "WAITING_FOR_GITHUB"
    GITHUB_CONFIRMED = "GITHUB_CONFIRMED"
    WAITING_FOR_README = "WAITING_FOR_README"
    README_CONFIRMED = "README_CONFIRMED"
    UPDATING_POST = "UPDATING_POST"
    COMPLETED = "COMPLETED"


class ProjectFlowStates(StatesGroup):
    waiting_for_post = State()
    waiting_for_github = State()
    waiting_for_readme = State()
    waiting_for_confirmation = State()


class ButtonBuilderStates(StatesGroup):
    choosing_button_style = State()
    choosing_count = State()
    choosing_layout = State()
    waiting_for_button_title = State()
    waiting_for_button_url = State()
    waiting_for_confirmation = State()
    waiting_for_post = State()


class ButtonManagementStates(StatesGroup):
    choosing_add_style = State()
    waiting_for_add_title = State()
    waiting_for_add_url = State()
    waiting_for_delete_confirmation = State()
    waiting_for_edit_title = State()
    waiting_for_edit_url = State()


class ChannelManagementStates(StatesGroup):
    waiting_for_channel_reference = State()
    waiting_for_manager_id = State()


class RichChannelPostStates(StatesGroup):
    waiting_for_html = State()
    waiting_for_media = State()
    waiting_for_confirmation = State()


class RichPublishedPostStates(StatesGroup):
    waiting_for_replacement_html = State()


__all__ = [
    "BotState",
    "ProjectFlowStates",
    "ButtonBuilderStates",
    "ButtonManagementStates",
    "ChannelManagementStates",
    "RichChannelPostStates",
    "RichPublishedPostStates",
]
