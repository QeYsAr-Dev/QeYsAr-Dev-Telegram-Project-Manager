from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    Message,
)

from bot.services.language_service import LanguageService
from bot.services.rich_html_catalog import (
    HTML_TEMPLATES,
    build_capabilities_html,
    build_template_html,
    build_template_index_html,
)

router = Router()


def _language(user_id: int) -> str:
    return LanguageService().get_language(user_id) or "fa"


def _home_keyboard(language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📚 مشاهده قالب‌ها" if fa else "📚 Browse templates",
                    callback_data="htmlcap:templates",
                    style="primary",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✍️ شروع ساخت پست" if fa else "✍️ Start composing",
                    callback_data="htmlcap:publish",
                    style="success",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗂 مدیریت پست‌های منتشرشده" if fa else "🗂 Manage published posts",
                    callback_data="richposts:list",
                )
            ],
        ]
    )


def _template_keyboard(language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    rows: list[list[InlineKeyboardButton]] = []
    current: list[InlineKeyboardButton] = []
    for slug, item in HTML_TEMPLATES.items():
        label = item["name_fa" if fa else "name_en"]
        current.append(
            InlineKeyboardButton(
                text=label[:48],
                callback_data=f"htmlcap:template:{slug}",
                style="primary",
            )
        )
        if len(current) == 2:
            rows.append(current)
            current = []
    if current:
        rows.append(current)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 راهنمای امکانات" if fa else "🔙 Capabilities guide",
                callback_data="htmlcap:help",
                style="primary",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ ساخت پست" if fa else "✍️ Compose post",
                callback_data="htmlcap:publish",
                style="success",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _template_actions_keyboard(language: str) -> InlineKeyboardMarkup:
    fa = language == "fa"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📚 همه قالب‌ها" if fa else "📚 All templates",
                    callback_data="htmlcap:templates",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="✍️ انتشار" if fa else "✍️ Publish",
                    callback_data="htmlcap:publish",
                    style="success",
                ),
            ]
        ]
    )


@router.message(Command("htmlhelp"))
async def html_help_command(message: Message) -> None:
    if message.from_user is None:
        return
    language = _language(message.from_user.id)
    await message.answer_rich(
        rich_message=InputRichMessage(
            html=build_capabilities_html(language),
            is_rtl=(language == "fa"),
        ),
        reply_markup=_home_keyboard(language),
    )


@router.message(Command("htmltemplates"))
async def html_templates_command(message: Message) -> None:
    if message.from_user is None:
        return
    language = _language(message.from_user.id)
    await message.answer_rich(
        rich_message=InputRichMessage(
            html=build_template_index_html(language),
            is_rtl=(language == "fa"),
        ),
        reply_markup=_template_keyboard(language),
    )


@router.callback_query(F.data == "htmlcap:help")
async def html_help_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    await callback.message.edit_text(
        rich_message=InputRichMessage(
            html=build_capabilities_html(language),
            is_rtl=(language == "fa"),
        ),
        reply_markup=_home_keyboard(language),
    )


@router.callback_query(F.data == "htmlcap:templates")
async def html_templates_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    language = _language(callback.from_user.id)
    await callback.message.edit_text(
        rich_message=InputRichMessage(
            html=build_template_index_html(language),
            is_rtl=(language == "fa"),
        ),
        reply_markup=_template_keyboard(language),
    )


@router.callback_query(F.data.startswith("htmlcap:template:"))
async def html_template_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    slug = (callback.data or "").rsplit(":", 1)[-1]
    language = _language(callback.from_user.id)
    try:
        html_content = build_template_html(slug, language)
    except KeyError:
        await callback.message.answer(
            "این قالب پیدا نشد." if language == "fa" else "Template not found."
        )
        return
    await callback.message.edit_text(
        rich_message=InputRichMessage(html=html_content, is_rtl=(language == "fa")),
        reply_markup=_template_actions_keyboard(language),
    )


@router.callback_query(F.data == "htmlcap:publish")
async def html_publish_callback(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await callback.answer()
    if not isinstance(callback.message, Message):
        return
    from bot.handlers.rich_channel_post import _begin_picker

    user_id = callback.from_user.id
    await _begin_picker(
        callback.message,
        state,
        user_id,
        _language(user_id),
        edit=True,
    )


__all__ = ["router"]
