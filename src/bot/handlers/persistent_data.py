from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.services.fsm_service import (
    save_github_data,
    save_post_data,
    save_readme_data,
)

router = Router()


@router.message(F.text.startswith("https://t.me/"))
async def save_telegram_post(
    message: Message,
    state: FSMContext,
) -> None:
    url = (message.text or "").strip()

    if not url:
        return

    await save_post_data(
        state,
        post_url=url,
        chat_id=message.chat.id,
        message_id=message.message_id,
    )


@router.message(F.text.startswith("https://github.com/"))
async def save_github_repository(
    message: Message,
    state: FSMContext,
) -> None:
    url = (message.text or "").strip()

    if not url:
        return

    parts = [
        part
        for part in url.rstrip("/").split("/")
        if part
    ]

    if len(parts) < 5:
        return

    await save_github_data(
        state,
        github_url=url,
        github_owner=parts[3],
        github_repository=parts[4],
    )


@router.message(F.text.contains("README"))
async def save_readme(
    message: Message,
    state: FSMContext,
) -> None:
    url = (message.text or "").strip()

    if not url.startswith("http"):
        return

    await save_readme_data(
        state,
        readme_url=url,
        project_name="pending-project",
    )
