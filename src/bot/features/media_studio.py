from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.features.storage import FeatureStorageError, read_json, update_json
from bot.services.plan_service import get_feature_limit, has_feature

router = Router(name="media_studio")
logger = logging.getLogger(__name__)
DATA_FILE = Path("data/media_assets.json")
SETTINGS_FILE = Path("data/settings/media_studio.json")
DEFAULT_SETTINGS = {
    "enabled": True,
    "enabled_types": ["photo", "video", "animation", "audio", "voice", "document"],
    "max_assets_per_user": 100,
    "max_media_per_message": 5,
}
PAGE_SIZE = 20


class MediaStates(StatesGroup):
    waiting_for_asset = State()


def _assets() -> list[dict[str, Any]]:
    value = read_json(DATA_FILE, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise FeatureStorageError(
            "Media library data is invalid; existing data was not changed."
        )
    return value


def _settings() -> dict[str, Any]:
    value = read_json(SETTINGS_FILE, DEFAULT_SETTINGS)
    if not isinstance(value, dict):
        raise FeatureStorageError("Media Studio settings must be a JSON object.")
    settings = {**DEFAULT_SETTINGS, **value}
    # Upgrade only known historical defaults; explicit custom restrictions stay intact.
    historical_defaults = (
        ["photo", "video", "document"],
        ["photo", "video", "animation", "document"],
    )
    if settings["enabled_types"] in historical_defaults:
        settings["enabled_types"] = [
            "photo", "video", "animation", "audio", "voice", "document"
        ]
    valid_types = {"photo", "video", "animation", "audio", "voice", "document"}
    if (
        not isinstance(settings["enabled"], bool)
        or not isinstance(settings["enabled_types"], list)
        or any(kind not in valid_types for kind in settings["enabled_types"])
        or type(settings["max_assets_per_user"]) is not int
        or not 1 <= settings["max_assets_per_user"] <= 5000
        or type(settings["max_media_per_message"]) is not int
        or not 1 <= settings["max_media_per_message"] <= 50
    ):
        raise FeatureStorageError("Media Studio settings contain invalid values.")
    return settings


def _allowed(user_id: int) -> bool:
    try:
        return bool(_settings()["enabled"]) and has_feature(user_id, "rich_message_media")
    except Exception:
        logger.exception("Media entitlement check failed for user %s", user_id)
        return False


def _extract(message: Message) -> tuple[str, str, str | None] | None:
    if message.animation:
        item = message.animation
        return "animation", item.file_id, item.file_unique_id
    if message.photo:
        item = message.photo[-1]
        return "photo", item.file_id, item.file_unique_id
    if message.video:
        return "video", message.video.file_id, message.video.file_unique_id
    if message.audio:
        return "audio", message.audio.file_id, message.audio.file_unique_id
    if message.voice:
        return "voice", message.voice.file_id, message.voice.file_unique_id
    if message.document:
        return "document", message.document.file_id, message.document.file_unique_id
    return None


def _library_keyboard(items: list[dict[str, Any]], user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"🗑 {item['kind']} · {str(item['id'])[:6]}",
                callback_data=f"media:del:{item['id']}",
                style="danger",
            )
        ]
        for item in items[-PAGE_SIZE:]
        if item.get("owner_id") == user_id
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="➕ افزودن رسانه",
                callback_data="media:add",
                style="success",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("media"))
async def media_home(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer(
            "کتابخانه رسانه در پلن فعلی شما فعال نیست."
        )
        return
    items = [item for item in _assets() if item.get("owner_id") == user_id]
    await message.answer(
        f"📚 کتابخانه رسانه شما: {len(items)} مورد",
        reply_markup=_library_keyboard(items, user_id),
    )


@router.message(Command("media_add"))
async def media_add_start(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer("قابلیت Media Studio در پلن شما فعال نیست.")
        return
    await state.clear()
    await state.set_state(MediaStates.waiting_for_asset)
    await message.answer(
        "عکس، ویدئو، GIF، فایل صوتی، پیام صوتی یا سند ارسال کن "
        "تا Telegram file_id آن ذخیره شود."
    )


@router.message(MediaStates.waiting_for_asset)
async def media_add_receive(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await state.clear()
        await message.answer(
            "دسترسی Media Studio برای پلن فعلی فعال نیست."
        )
        return

    extracted = _extract(message)
    settings = _settings()
    if not extracted or extracted[0] not in settings["enabled_types"]:
        await message.answer(
            "نوع فایل پشتیبانی نمی‌شود. "
            "عکس، ویدئو، GIF، صوت، پیام صوتی یا سند مجاز را ارسال کن."
        )
        return

    kind, file_id, unique_id = extracted
    record = {
        "id": uuid.uuid4().hex[:12],
        "owner_id": user_id,
        "kind": kind,
        "file_id": file_id,
        "file_unique_id": unique_id,
        "caption": message.caption or "",
        "created_at": datetime.now(UTC).isoformat(),
    }
    if kind == "audio" and message.audio:
        if message.audio.title:
            record["title"] = message.audio.title
        if message.audio.performer:
            record["performer"] = message.audio.performer
    result: dict[str, Any] = {"status": "created", "record": record}

    def append_asset(current: Any) -> list[dict[str, Any]]:
        if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
            raise FeatureStorageError(
                "Media library data is invalid; existing data was not changed."
            )
        owned = [item for item in current if item.get("owner_id") == user_id]
        if unique_id and any(item.get("file_unique_id") == unique_id for item in owned):
            existing = next(item for item in owned if item.get("file_unique_id") == unique_id)
            result.update(status="duplicate", record=existing)
            return current
        if len(owned) >= settings["max_assets_per_user"]:
            result["status"] = "limit"
            return current
        return [*current, record]

    update_json(DATA_FILE, [], append_asset)
    await state.clear()
    if result["status"] == "duplicate":
        await message.answer(
            "این فایل قبلاً در کتابخانه ذخیره شده است. "
            f"شناسه: {result['record']['id']}"
        )
    elif result["status"] == "limit":
        await message.answer(
            "ظرفیت کتابخانه رسانه شما تکمیل شده است."
        )
    else:
        await message.answer(
            f"✅ رسانه ذخیره شد. شناسه: {record['id']}\n"
            "برای مدیریت: /media"
        )


@router.callback_query(F.data == "media:add")
async def media_add_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not _allowed(callback.from_user.id):
        await callback.answer("Media Studio در پلن شما فعال نیست.", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await state.clear()
    await state.set_state(MediaStates.waiting_for_asset)
    await callback.message.edit_text(
        "عکس، ویدئو، GIF، فایل صوتی، پیام صوتی یا سند "
        "برای افزودن به کتابخانه ارسال کن."
    )
    await callback.answer()


@router.callback_query(F.data.startswith("media:del:"))
async def media_delete_callback(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    if not _allowed(user_id):
        await callback.answer("Media Studio در پلن شما فعال نیست.", show_alert=True)
        return
    asset_id = (callback.data or "").split(":", 2)[-1]
    result = {"removed": False}

    def remove_asset(current: Any) -> list[dict[str, Any]]:
        if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
            raise FeatureStorageError(
                "Media library data is invalid; existing data was not changed."
            )
        updated = [
            item
            for item in current
            if not (item.get("id") == asset_id and item.get("owner_id") == user_id)
        ]
        result["removed"] = len(updated) != len(current)
        return updated

    updated = update_json(DATA_FILE, [], remove_asset)
    if not result["removed"]:
        await callback.answer(
            "رسانه پیدا نشد یا متعلق به شما نیست.", show_alert=True
        )
        return
    await callback.answer("رسانه حذف شد.")
    if callback.message:
        owned = [item for item in updated if item.get("owner_id") == user_id]
        await callback.message.edit_text(
            f"📚 کتابخانه رسانه شما: {len(owned)} مورد",
            reply_markup=_library_keyboard(owned, user_id),
        )


@router.message(Command("media_settings"))
async def media_settings(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer(
            "تنظیمات Media Studio برای پلن فعلی در دسترس نیست."
        )
        return
    settings = _settings()
    plan_limit = get_feature_limit(user_id, "media_per_message")
    await message.answer(
        "⚙️ تنظیمات Media Studio\n"
        f"انواع فعال: {', '.join(settings['enabled_types']) or 'هیچ‌کدام'}\n"
        f"ظرفیت کتابخانه: {settings['max_assets_per_user']} فایل\n"
        f"سقف تنظیم‌شده رسانه هر پیام: "
        f"{settings['max_media_per_message']}\n"
        f"محدودیت پلن: {'نامحدود' if plan_limit is None else plan_limit}\n"
        "ذخیره‌سازی با Telegram file_id انجام می‌شود؛ "
        "فایل‌ها بی‌دلیل دانلود نمی‌شوند."
    )
