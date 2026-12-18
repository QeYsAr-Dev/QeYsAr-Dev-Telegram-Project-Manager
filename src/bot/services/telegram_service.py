from __future__ import annotations

from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup, Message

from bot.validators.telegram_validator import TelegramPostReferenceError
from bot.validators.telegram_validator import parse_telegram_post_url as parse_validator_url


@dataclass(frozen=True, slots=True)
class TelegramPostReference:
    chat_id: int | str
    message_id: int
    username: str | None = None


def parse_telegram_post_url(value: str) -> TelegramPostReference:
    username, message_id = parse_validator_url(value)

    if username.isdigit():
        return TelegramPostReference(
            chat_id=int(f"-100{username}"),
            message_id=message_id,
        )

    return TelegramPostReference(
        chat_id=f"@{username}",
        message_id=message_id,
        username=username,
    )


class TelegramServiceError(RuntimeError):
    """Base exception for Telegram service errors."""


class TelegramAccessError(TelegramServiceError):
    """Raised when the bot cannot access the target Telegram chat."""


class TelegramPostUpdateError(TelegramServiceError):
    """Raised when a Telegram post cannot be updated."""


class TelegramService:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    @staticmethod
    def parse_post_url(url: str) -> TelegramPostReference:
        return parse_telegram_post_url(url)

    async def verify_chat_access(self, chat_id: int | str) -> bool:
        try:
            await self.bot.get_chat(chat_id=chat_id)
            return True
        except (TelegramForbiddenError, TelegramBadRequest) as exc:
            raise TelegramAccessError(
                "The bot cannot access the requested Telegram chat."
            ) from exc
        except TelegramAPIError as exc:
            raise TelegramAccessError(
                "Telegram API failed while checking chat access."
            ) from exc

    async def update_post_keyboard(
        self,
        post: TelegramPostReference,
        reply_markup: InlineKeyboardMarkup,
    ) -> Message | bool:
        try:
            return await self.bot.edit_message_reply_markup(
                chat_id=post.chat_id,
                message_id=post.message_id,
                reply_markup=reply_markup,
            )
        except TelegramForbiddenError as exc:
            raise TelegramAccessError(
                "The bot does not have permission to edit this Telegram post."
            ) from exc
        except TelegramBadRequest as exc:
            raise TelegramPostUpdateError(
                "Telegram rejected the post update."
            ) from exc
        except TelegramAPIError as exc:
            raise TelegramPostUpdateError(
                "Telegram API failed while updating the post."
            ) from exc


__all__ = [
    "TelegramAccessError",
    "TelegramPostReference",
    "TelegramPostReferenceError",
    "TelegramPostUpdateError",
    "TelegramService",
    "TelegramServiceError",
    "parse_telegram_post_url",
]
