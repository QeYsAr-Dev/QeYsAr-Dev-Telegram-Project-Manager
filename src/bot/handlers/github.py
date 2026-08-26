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
from bot.validators.github_validator import (
    is_valid_github_url,
)

router = Router()


@router.message(
    ProjectFlowStates.waiting_for_github
)
async def github_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not is_valid_github_url(value):
        await message.answer(
            "❌ <b>لینک GitHub معتبر نیست.</b>\n\n"
            "📦 لطفاً لینک مستقیم <b>Repository</b> "
            "را دوباره ارسال کن.",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    current_post_url = data.get("post_url")

    registry = ProjectRegistry()
    existing = registry.get_by_github(value)

    if (
        existing
        and existing.post_url != current_post_url
    ):
        await message.answer(
            "♻️ <b>این Repository قبلاً ثبت شده است.</b>\n\n"
            "لطفاً Repository صحیح همین پروژه را ارسال کن.",
            parse_mode="HTML",
        )
        return

    service = GitHubService()

    try:
        repository = await service.verify_repository(
            value
        )
    except GitHubRepositoryNotFoundError:
        await message.answer(
            "🔎 <b>Repository پیدا نشد.</b>\n\n"
            "لطفاً لینک Repository صحیح را ارسال کن.",
            parse_mode="HTML",
        )
        return
    except GitHubServiceError:
        await message.answer(
            "⚠️ <b>بررسی GitHub انجام نشد.</b>\n\n"
            "لطفاً دوباره تلاش کن.",
            parse_mode="HTML",
        )
        return

    await state.update_data(
        github_url=value,
        github_owner=repository.owner,
        github_repository=repository.name,
    )

    await message.answer(
        "✅ <b>GitHub Repository تأیید شد!</b>\n\n"
        f"📦 <b>Repository:</b> "
        f"<code>{repository.name}</code>\n"
        f"👤 <b>Owner:</b> "
        f"<code>{repository.owner}</code>\n\n"
        "📖 حالا <b>لینک README</b> همین Repository "
        "را ارسال کن.",
        parse_mode="HTML",
    )

    await state.set_state(
        ProjectFlowStates.waiting_for_readme
    )
