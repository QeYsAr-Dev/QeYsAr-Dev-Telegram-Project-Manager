from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.services.github_service import (
    GitHubService,
    GitHubServiceError,
)
from bot.services.registry_service import ProjectRegistry
from bot.states import ProjectFlowStates
from bot.validators.readme_validator import (
    is_valid_readme_url,
)

router = Router()


@router.message(
    ProjectFlowStates.waiting_for_readme
)
async def readme_handler(
    message: Message,
    state: FSMContext,
) -> None:
    value = (message.text or "").strip()

    if not is_valid_readme_url(value):
        await message.answer(
            "❌ <b>لینک README معتبر نیست.</b>\n\n"
            "📖 لطفاً لینک مستقیم فایل "
            "<code>README.md</code> را ارسال کن.",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()

    github_owner = data["github_owner"]
    github_repository = data["github_repository"]
    current_post_url = data["post_url"]

    registry = ProjectRegistry()
    existing = registry.get_by_readme(value)

    if (
        existing
        and existing.post_url != current_post_url
    ):
        await message.answer(
            "♻️ <b>این README قبلاً ثبت شده است.</b>\n\n"
            "لطفاً README صحیح همین پروژه را ارسال کن.",
            parse_mode="HTML",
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
            "⚠️ <b>بررسی README انجام نشد.</b>\n\n"
            f"{exc}",
            parse_mode="HTML",
        )
        return

    project_name = github_repository

    await state.update_data(
        readme_url=value,
        project_name=project_name,
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ تأیید",
                    callback_data="project_confirm",
                ),
                InlineKeyboardButton(
                    text="❌ لغو",
                    callback_data="project_cancel",
                ),
            ]
        ]
    )

    await message.answer(
        "📋 <b>اطلاعات پروژه</b>\n\n"
        f"🗂 <b>Project:</b> "
        f"<code>{project_name}</code>\n\n"
        f"📱 <b>Telegram Post:</b>\n"
        f"{data['post_url']}\n\n"
        f"💻 <b>GitHub:</b>\n"
        f"{data['github_url']}\n\n"
        f"📖 <b>README:</b>\n"
        f"{value}\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "✨ <b>اطلاعات بالا مورد تأیید است؟</b>\n"
        "برای ادامه یکی از گزینه‌های زیر را انتخاب کن:",
        reply_markup=keyboard,
        parse_mode="HTML",
    )

    await state.set_state(
        ProjectFlowStates.waiting_for_confirmation
    )
