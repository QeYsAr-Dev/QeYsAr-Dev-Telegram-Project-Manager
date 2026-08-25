from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.services.github_service import (
    GitHubRepositoryNotFoundError,
    GitHubService,
    GitHubServiceError,
)
from bot.services.registry_service import ProjectRegistry
from bot.states import ProjectFlowStates
from bot.validators.github_validator import is_valid_github_url

router = Router()


@router.message(ProjectFlowStates.waiting_for_github)
async def github_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not is_valid_github_url(value):
        await message.answer(
            "لینک GitHub معتبر نیست.\n"
            "لطفاً لینک Repository را دوباره ارسال کنید."
        )
        return

    data = await state.get_data()
    current_post_url = data.get("post_url")

    registry = ProjectRegistry()
    existing = registry.get_by_github(value)

    if existing and existing.post_url != current_post_url:
        await message.answer(
            "این لینک GitHub قبلاً برای پروژه دیگری ثبت شده است.\n"
            "لطفاً Repository صحیح همین پروژه را ارسال کنید."
        )
        return

    service = GitHubService()

    try:
        repository = await service.verify_repository(value)
    except GitHubRepositoryNotFoundError:
        await message.answer(
            "این Repository در GitHub پیدا نشد.\n"
            "لطفاً لینک Repository صحیح را ارسال کنید."
        )
        return
    except GitHubServiceError:
        await message.answer(
            "بررسی Repository در GitHub انجام نشد.\n"
            "لطفاً دوباره تلاش کنید."
        )
        return

    await state.update_data(
        github_url=value,
        github_owner=repository.owner,
        github_repository=repository.name,
    )

    await message.answer(
        "GitHub Repository با موفقیت تأیید شد.\n\n"
        "حالا لینک README همین Repository را ارسال کنید."
    )

    await state.set_state(ProjectFlowStates.waiting_for_readme)
