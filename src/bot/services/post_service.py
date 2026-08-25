from __future__ import annotations

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
)
from aiogram.types import InlineKeyboardMarkup, Message

from bot.services.telegram_service import (
    TelegramAccessError,
    TelegramPostReference,
    TelegramPostUpdateError,
    TelegramServiceError,
    parse_telegram_post_url,
)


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
    "TelegramService",
    "TelegramServiceError",
    "TelegramPostUpdateError",
]
