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


__all__ = ["BotState", "ProjectFlowStates"]
