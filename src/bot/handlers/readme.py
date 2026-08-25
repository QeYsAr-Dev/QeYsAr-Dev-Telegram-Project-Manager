from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.services.github_service import GitHubService, GitHubServiceError
from bot.services.registry_service import ProjectRegistry
from bot.states import ProjectFlowStates
from bot.validators.readme_validator import is_valid_readme_url

router = Router()


@router.message(ProjectFlowStates.waiting_for_readme)
async def readme_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not is_valid_readme_url(value):
        await message.answer(
            "لینک README معتبر نیست.\n"
            "لطفاً لینک مستقیم فایل README.md را دوباره ارسال کنید."
        )
        return

    data = await state.get_data()

    github_owner = data["github_owner"]
    github_repository = data["github_repository"]
    current_post_url = data["post_url"]

    registry = ProjectRegistry()
    existing = registry.get_by_readme(value)

    if existing and existing.post_url != current_post_url:
        await message.answer(
            "این لینک README قبلاً برای پروژه دیگری ثبت شده است.\n"
            "لطفاً README صحیح همین پروژه را ارسال کنید."
        )
        return

    service = GitHubService()

    try:
        await service.verify_readme(
            readme_url=value,
            expected_owner=github_owner,
            expected_repository=github_repository,
        )
    except GitHubServiceError as exc:
        await message.answer(
            f"بررسی README انجام نشد.\n"
            f"{exc}"
        )
        return

    project_name = github_repository

    await state.update_data(
        readme_url=value,
        project_name=project_name,
    )

    await message.answer(
        "README با موفقیت تأیید شد.\n\n"
        f"Project: {project_name}\n"
        f"GitHub: {data['github_url']}\n"
        f"README: {value}\n\n"
        "آیا اطلاعات تأیید است؟\n"
        "برای ادامه «تأیید» یا برای لغو «لغو» را ارسال کنید."
    )

    await state.set_state(ProjectFlowStates.waiting_for_confirmation)
