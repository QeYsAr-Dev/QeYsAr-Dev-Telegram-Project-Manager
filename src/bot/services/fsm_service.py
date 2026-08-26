from __future__ import annotations

from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.states import BotState


async def save_current_state(
    state: FSMContext,
    business_state: BotState,
) -> None:
    await state.update_data(
        business_state=business_state.value,
    )


async def save_post_data(
    state: FSMContext,
    *,
    post_url: str,
    chat_id: int | str,
    message_id: int,
) -> None:
    await state.update_data(
        post_url=post_url,
        chat_id=chat_id,
        message_id=message_id,
        business_state=BotState.POST_CONFIRMED.value,
    )


async def save_github_data(
    state: FSMContext,
    *,
    github_url: str,
    github_owner: str,
    github_repository: str,
) -> None:
    await state.update_data(
        github_url=github_url,
        github_owner=github_owner,
        github_repository=github_repository,
        business_state=BotState.GITHUB_CONFIRMED.value,
    )


async def save_readme_data(
    state: FSMContext,
    *,
    readme_url: str,
    project_name: str,
) -> None:
    await state.update_data(
        readme_url=readme_url,
        project_name=project_name,
        business_state=BotState.README_CONFIRMED.value,
    )


async def clear_persistent_state(
    state: FSMContext,
) -> None:
    await state.clear()
