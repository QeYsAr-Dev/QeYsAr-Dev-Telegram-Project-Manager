from unittest.mock import AsyncMock

import pytest
from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from bot.services.post_service import (
    TelegramAccessError,
    TelegramService,
)
from bot.services.telegram_service import (
    TelegramPostReference,
    TelegramPostReferenceError,
    parse_telegram_post_url,
)


def test_parse_public_telegram_post_url() -> None:
    result = parse_telegram_post_url("https://t.me/qeysar_dev/123")

    assert result == TelegramPostReference(
        chat_id="@qeysar_dev",
        message_id=123,
        username="qeysar_dev",
    )


def test_parse_private_telegram_post_url() -> None:
    result = parse_telegram_post_url("https://t.me/c/1234567890/321")

    assert result.chat_id == -1001234567890
    assert result.message_id == 321
    assert result.username is None


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not-a-url",
        "https://google.com/qeysar_dev/123",
        "https://t.me/qeysar_dev",
        "https://t.me/qeysar_dev/not-a-number",
        "https://t.me/c/1234567890",
        "https://t.me/c/test/321",
        "https://t.me/+abcdef/123",
    ],
)
def test_invalid_telegram_post_reference(url: str) -> None:
    with pytest.raises(TelegramPostReferenceError):
        parse_telegram_post_url(url)


@pytest.mark.asyncio
async def test_update_post_keyboard() -> None:
    bot = AsyncMock(spec=Bot)
    bot.edit_message_reply_markup = AsyncMock(return_value=True)

    service = TelegramService(bot)

    post = TelegramPostReference(
        chat_id="@qeysar_dev",
        message_id=123,
        username="qeysar_dev",
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])

    result = await service.update_post_keyboard(post, keyboard)

    assert result is True

    bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id="@qeysar_dev",
        message_id=123,
        reply_markup=keyboard,
    )


@pytest.mark.asyncio
async def test_verify_chat_access_success() -> None:
    bot = AsyncMock(spec=Bot)
    bot.get_chat = AsyncMock(return_value=object())

    service = TelegramService(bot)

    assert await service.verify_chat_access("@qeysar_dev") is True

    bot.get_chat.assert_awaited_once_with(chat_id="@qeysar_dev")


@pytest.mark.asyncio
async def test_verify_chat_access_failure() -> None:
    bot = AsyncMock(spec=Bot)
    bot.get_chat = AsyncMock(side_effect=TelegramAccessError("access denied"))

    service = TelegramService(bot)

    with pytest.raises(TelegramAccessError):
        await service.verify_chat_access("@qeysar_dev")
