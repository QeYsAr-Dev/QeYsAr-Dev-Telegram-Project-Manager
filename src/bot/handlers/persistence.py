from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.states import BotState, ProjectFlowStates

router = Router()


async def persist_state(
    message: Message,
    state: FSMContext,
    bot_state: BotState,
) -> None:
    data = await state.get_data()

    data["business_state"] = bot_state.value

    await state.update_data(
        business_state=bot_state.value,
    )

    await state.set_state(
        ProjectFlowStates.waiting_for_post
        if bot_state == BotState.WAITING_FOR_POST
        else ProjectFlowStates.waiting_for_github
        if bot_state == BotState.WAITING_FOR_GITHUB
        else ProjectFlowStates.waiting_for_readme
        if bot_state == BotState.WAITING_FOR_README
        else ProjectFlowStates.waiting_for_confirmation
    )


@router.message(ProjectFlowStates.waiting_for_post)
async def persist_post_state(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not value:
        return

    await state.update_data(
        post_url=value,
        business_state=BotState.POST_CONFIRMED.value,
    )


@router.message(ProjectFlowStates.waiting_for_github)
async def persist_github_state(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not value:
        return

    await state.update_data(
        github_url=value,
        business_state=BotState.GITHUB_CONFIRMED.value,
    )


@router.message(ProjectFlowStates.waiting_for_readme)
async def persist_readme_state(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not value:
        return

    await state.update_data(
        readme_url=value,
        business_state=BotState.README_CONFIRMED.value,
    )
