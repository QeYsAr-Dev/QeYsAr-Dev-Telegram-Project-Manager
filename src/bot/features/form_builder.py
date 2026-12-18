from __future__ import annotations

import html
import logging
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.features.form_response_service import (
    build_form_responses_csv,
    paginate_responses,
)
from bot.features.storage import FeatureStorageError, read_json, update_json
from bot.services.plan_service import has_feature

router = Router(name="form_builder")
logger = logging.getLogger(__name__)
FORMS_FILE = Path("data/forms.json")
RESPONSES_FILE = Path("data/form_responses.json")
SETTINGS_FILE = Path("data/settings/form_builder.json")
DEFAULT_SETTINGS = {
    "enabled": True,
    "one_response_per_user": True,
    "max_fields": 12,
    "max_choice_options": 10,
    "response_page_size": 5,
    "csv_export_enabled": True,
}
MAX_QUESTION_LENGTH = 300
MAX_TEXT_ANSWER_LENGTH = 4000


class FormStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_answer = State()


def _read(path: Path) -> list[dict[str, Any]]:
    value = read_json(path, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise FeatureStorageError(
            f"Invalid list data in {path.name}; existing data was not changed."
        )
    return value


def _settings() -> dict[str, Any]:
    value = read_json(SETTINGS_FILE, DEFAULT_SETTINGS)
    if not isinstance(value, dict):
        raise FeatureStorageError("Form Builder settings must be a JSON object.")
    settings = {**DEFAULT_SETTINGS, **value}
    if (
        type(settings["enabled"]) is not bool
        or type(settings["one_response_per_user"]) is not bool
        or type(settings["max_fields"]) is not int
        or not 1 <= settings["max_fields"] <= 50
        or type(settings["max_choice_options"]) is not int
        or not 2 <= settings["max_choice_options"] <= 20
        or type(settings["response_page_size"]) is not int
        or not 1 <= settings["response_page_size"] <= 20
        or type(settings["csv_export_enabled"]) is not bool
    ):
        raise FeatureStorageError("Form Builder settings contain invalid values.")
    return settings


def _allowed(user_id: int) -> bool:
    try:
        return bool(_settings()["enabled"]) and has_feature(user_id, "rich_message_forms")
    except Exception:
        logger.exception("Form Builder entitlement check failed for user %s", user_id)
        return False


def _owned(form_id: str, user_id: int) -> dict[str, Any] | None:
    return next(
        (
            form
            for form in _read(FORMS_FILE)
            if form.get("id") == form_id and form.get("owner_id") == user_id
        ),
        None,
    )


def _responses() -> list[dict[str, Any]]:
    return _read(RESPONSES_FILE)


def _already_responded(form_id: str, user_id: int) -> bool:
    return any(
        item.get("form_id") == form_id and item.get("user_id") == user_id
        for item in _responses()
    )


def _save_form(form: dict[str, Any]) -> None:
    form_id = form.get("id")
    owner_id = form.get("owner_id")
    found = {"value": False}

    def replace_record(current: Any) -> list[dict[str, Any]]:
        if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
            raise FeatureStorageError("Form data is invalid; existing data was not changed.")
        updated: list[dict[str, Any]] = []
        for item in current:
            if item.get("id") == form_id and item.get("owner_id") == owner_id:
                updated.append(form)
                found["value"] = True
            else:
                updated.append(item)
        return updated

    update_json(FORMS_FILE, [], replace_record)
    if not found["value"]:
        raise FeatureStorageError("Form disappeared while it was being updated.")


def _list_keyboard(forms: list[dict[str, Any]]) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"📋 {str(form.get('title', 'Form'))[:40]}",
                callback_data=f"form:manage:{form['id']}",
                style="primary",
            )
        ]
        for form in forms[-20:]
    ]
    rows.append(
        [
            InlineKeyboardButton(
                text="➕ ساخت فرم",
                callback_data="form:new",
                style="success",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _manage_keyboard(form: dict[str, Any]) -> InlineKeyboardMarkup:
    form_id = str(form["id"])
    rows: list[list[InlineKeyboardButton]] = []
    if not form.get("active"):
        for field in form.get("fields", []):
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"🗑 حذف فیلد: {str(field.get('question', ''))[:28]}",
                        callback_data=f"form:field-delete:{form_id}:{field['id']}",
                        style="danger",
                    )
                ]
            )
        if form.get("fields"):
            rows.append(
                [
                    InlineKeyboardButton(
                        text="🚀 انتشار فرم",
                        callback_data=f"form:publish:{form_id}",
                        style="success",
                    )
                ]
            )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text="⏸ بستن فرم",
                    callback_data=f"form:close:{form_id}",
                    style="danger",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="📊 مشاهده پاسخ‌ها",
                callback_data=f"form:responses:{form_id}",
                style="primary",
            )
        ]
    )
    rows.append(
        [InlineKeyboardButton(text="⬅️ فرم‌های من", callback_data="form:list", style="primary")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _manage_text(form: dict[str, Any]) -> str:
    status = "منتشرشده" if form.get("active") else "پیش‌نویس"
    lines = [
        f"📋 {form.get('title', 'Form')}",
        f"وضعیت: {status}",
        f"تعداد فیلدها: {len(form.get('fields', []))}",
        f"شناسه: {form['id']}",
    ]
    for index, field in enumerate(form.get("fields", []), start=1):
        lines.append(f"{index}. [{field.get('type')}] {field.get('question')}")
        if field.get("type") == "choice":
            lines.append("   گزینه‌ها: " + "، ".join(field.get("options", [])))
    if not form.get("active"):
        lines.extend(
            [
                "",
                "افزودن فیلد با دستور:",
                f"/form_field {form['id']} text | متن سؤال",
                f"/form_field {form['id']} number | متن سؤال",
                f"/form_field {form['id']} choice | متن سؤال | گزینه۱, گزینه۲",
            ]
        )
    return "\n".join(lines)[:3900]


def _choice_keyboard(form_id: str, field: dict[str, Any]) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=str(option)[:60],
                callback_data=f"form:choice:{form_id}:{field['id']}:{index}",
                style="primary",
            )
        ]
        for index, option in enumerate(field.get("options", []))
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _ask_field(
    message: Message,
    form_id: str,
    field: dict[str, Any],
) -> None:
    prompt = str(field["question"])
    if field["type"] == "number":
        prompt += "\n(لطفاً فقط عدد وارد کن.)"
    markup = _choice_keyboard(form_id, field) if field["type"] == "choice" else None
    await message.answer(prompt, reply_markup=markup)


@router.message(Command("forms"))
async def forms_home(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer("Form Builder در پلن فعلی شما فعال نیست.")
        return
    forms = [form for form in _read(FORMS_FILE) if form.get("owner_id") == user_id]
    await message.answer(
        f"فرم‌های شما: {len(forms)}",
        reply_markup=_list_keyboard(forms),
    )


@router.callback_query(F.data == "form:new")
async def form_new_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not _allowed(callback.from_user.id):
        await callback.answer("این قابلیت در پلن شما فعال نیست.", show_alert=True)
        return
    await state.clear()
    await state.set_state(FormStates.waiting_for_title)
    if callback.message:
        await callback.message.edit_text("عنوان فرم جدید را ارسال کن.")
    await callback.answer()


@router.message(FormStates.waiting_for_title)
async def form_title_receive(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await state.clear()
        await message.answer("Form Builder در پلن فعلی شما فعال نیست.")
        return
    title = (message.text or "").strip()
    if not 1 <= len(title) <= 80:
        await message.answer("عنوان باید بین ۱ تا ۸۰ نویسه باشد.")
        return
    form = {
        "id": uuid.uuid4().hex[:10],
        "owner_id": user_id,
        "title": title,
        "fields": [],
        "active": False,
        "created_at": datetime.now(UTC).isoformat(),
    }

    def append_form(current: Any) -> list[dict[str, Any]]:
        if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
            raise FeatureStorageError("Form data is invalid; existing data was not changed.")
        return [*current, form]

    update_json(FORMS_FILE, [], append_form)
    await state.clear()
    await message.answer(
        f"فرم «{title}» ساخته شد. شناسه: {form['id']}\n"
        "برای افزودن فیلد، بخش مدیریت فرم را باز کن و از دستور /form_field استفاده کن.\n"
        f"/form_field {form['id']} text | متن سؤال"
    )


@router.message(Command("form_field"))
async def form_add_field(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer("Form Builder در پلن فعلی شما فعال نیست.")
        return

    parts = [(part or "").strip() for part in (command.args or "").split("|")]
    head = parts[0].split(maxsplit=1) if parts else []
    if len(head) != 2 or len(parts) < 2:
        await message.answer(
            "فرمت: /form_field FORM_ID text|number|choice | سؤال | گزینه۱, گزینه۲"
        )
        return

    form_id, kind = head[0], head[1].lower()
    question = parts[1]
    if kind not in {"text", "number", "choice"}:
        await message.answer("نوع فیلد باید text، number یا choice باشد.")
        return
    if not question or len(question) > MAX_QUESTION_LENGTH:
        await message.answer(f"متن سؤال باید بین ۱ تا {MAX_QUESTION_LENGTH} نویسه باشد.")
        return

    options = []
    if len(parts) > 2:
        options = list(
            dict.fromkeys(
                option.strip()
                for option in parts[2].split(",")
                if option.strip()
            )
        )
    if kind == "choice":
        max_options = _settings()["max_choice_options"]
        if not 2 <= len(options) <= max_options:
            await message.answer(f"برای سؤال انتخابی بین ۲ تا {max_options} گزینه وارد کن.")
            return
        if any(len(option) > 60 for option in options):
            await message.answer("هر گزینه حداکثر ۶۰ نویسه می‌تواند باشد.")
            return
    elif options:
        await message.answer("گزینه‌ها فقط برای فیلد choice استفاده می‌شوند.")
        return

    form = _owned(form_id, user_id)
    if not form:
        await message.answer("فرم پیدا نشد یا متعلق به شما نیست.")
        return
    if form.get("active"):
        await message.answer("فرم منتشرشده قابل تغییر نیست؛ ابتدا آن را ببند.")
        return
    if len(form.get("fields", [])) >= _settings()["max_fields"]:
        await message.answer("حداکثر تعداد فیلدهای فرم تکمیل شده است.")
        return

    form["fields"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "type": kind,
            "question": question,
            "options": options,
        }
    )
    _save_form(form)
    await message.answer(
        f"✅ فیلد اضافه شد. تعداد فیلدها: {len(form['fields'])}\n"
        f"برای مدیریت: /forms\nبرای انتشار: /form_publish {form_id}"
    )


@router.message(Command("form_field_delete"))
async def form_field_delete_command(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer("فرمت: /form_field_delete FORM_ID FIELD_ID")
        return
    form_id, field_id = parts
    form = _owned(form_id, user_id)
    if not form:
        await message.answer("فرم پیدا نشد یا متعلق به شما نیست.")
        return
    if form.get("active"):
        await message.answer("برای تغییر فیلدها ابتدا فرم را ببند.")
        return
    old_count = len(form.get("fields", []))
    form["fields"] = [field for field in form["fields"] if field.get("id") != field_id]
    if len(form["fields"]) == old_count:
        await message.answer("فیلد موردنظر پیدا نشد.")
        return
    _save_form(form)
    await message.answer("✅ فیلد حذف شد. برای مشاهده فرم: /forms")


async def _publish_form(message: Message, form_id: str, user_id: int) -> None:
    if not _allowed(user_id):
        await message.answer("Form Builder در پلن فعلی شما فعال نیست.")
        return
    form = _owned(form_id, user_id)
    if not form or not form.get("fields"):
        await message.answer("فرم معتبر با حداقل یک فیلد پیدا نشد.")
        return
    form["active"] = True
    form["published_at"] = datetime.now(UTC).isoformat()
    _save_form(form)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📝 تکمیل فرم",
                    callback_data=f"form:open:{form_id}",
                    style="success",
                )
            ]
        ]
    )
    await message.answer(
        f"📋 <b>{html.escape(str(form['title']))}</b>\nبرای ثبت پاسخ روی دکمه زیر بزنید.",
        reply_markup=keyboard,
        parse_mode="HTML",
    )


@router.message(Command("form_publish"))
async def form_publish_command(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    form_id = (command.args or "").strip()
    await _publish_form(message, form_id, user_id)


@router.message(Command("form_close"))
async def form_close_command(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    form_id = (command.args or "").strip()
    form = _owned(form_id, user_id)
    if not form:
        await message.answer("فرم پیدا نشد یا متعلق به شما نیست.")
        return
    form["active"] = False
    _save_form(form)
    await message.answer("فرم بسته شد. اکنون می‌توانی فیلدهای آن را ویرایش کنی.")


@router.callback_query(F.data == "form:list")
async def form_list_callback(callback: CallbackQuery) -> None:
    forms = [
        form
        for form in _read(FORMS_FILE)
        if form.get("owner_id") == callback.from_user.id
    ]
    if callback.message:
        await callback.message.edit_text(
            f"فرم‌های شما: {len(forms)}",
            reply_markup=_list_keyboard(forms),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("form:manage:"))
async def form_manage(callback: CallbackQuery) -> None:
    form_id = (callback.data or "").split(":", 2)[-1]
    form = _owned(form_id, callback.from_user.id)
    if not form:
        await callback.answer("فرم پیدا نشد یا متعلق به شما نیست.", show_alert=True)
        return
    if callback.message:
        await callback.message.edit_text(
            _manage_text(form),
            reply_markup=_manage_keyboard(form),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("form:publish:"))
async def form_publish_callback(callback: CallbackQuery) -> None:
    form_id = (callback.data or "").split(":", 2)[-1]
    if not _owned(form_id, callback.from_user.id):
        await callback.answer("فرم پیدا نشد یا متعلق به شما نیست.", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await _publish_form(callback.message, form_id, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("form:close:"))
async def form_close_callback(callback: CallbackQuery) -> None:
    form_id = (callback.data or "").split(":", 2)[-1]
    form = _owned(form_id, callback.from_user.id)
    if not form:
        await callback.answer("فرم پیدا نشد یا متعلق به شما نیست.", show_alert=True)
        return
    form["active"] = False
    _save_form(form)
    if callback.message:
        await callback.message.edit_text(
            _manage_text(form),
            reply_markup=_manage_keyboard(form),
        )
    await callback.answer("فرم بسته شد.")


@router.callback_query(F.data.startswith("form:field-delete:"))
async def form_field_delete_callback(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4:
        await callback.answer("درخواست نامعتبر است.", show_alert=True)
        return
    form_id, field_id = parts[2], parts[3]
    form = _owned(form_id, callback.from_user.id)
    if not form or form.get("active"):
        await callback.answer("فرم پیدا نشد یا ابتدا باید آن را ببندی.", show_alert=True)
        return
    old_count = len(form.get("fields", []))
    form["fields"] = [field for field in form["fields"] if field.get("id") != field_id]
    if len(form["fields"]) == old_count:
        await callback.answer("فیلد پیدا نشد.", show_alert=True)
        return
    _save_form(form)
    if callback.message:
        await callback.message.edit_text(
            _manage_text(form),
            reply_markup=_manage_keyboard(form),
        )
    await callback.answer("فیلد حذف شد.")


# RICH_FORM_STAGE04_INTEGRATION
async def start_form_from_deep_link(
    message: Message,
    state: FSMContext,
    form_id: str,
) -> None:
    """Start an attached form in the respondent's private bot conversation."""
    user_id = message.from_user.id if message.from_user else 0
    chat_type = getattr(getattr(message.chat, "type", None), "value", message.chat.type)
    if chat_type != "private":
        await message.answer("برای تکمیل فرم، لینک را در گفتگوی خصوصی ربات باز کن.")
        return
    if not isinstance(form_id, str) or not re.fullmatch(r"[0-9a-f]{10}", form_id):
        await message.answer("لینک فرم معتبر نیست.")
        return
    if not _settings()["enabled"]:
        await message.answer("Form Builder موقتاً غیرفعال است.")
        return
    form = next(
        (
            item
            for item in _read(FORMS_FILE)
            if item.get("id") == form_id and item.get("active")
            and isinstance(item.get("fields"), list) and item["fields"]
        ),
        None,
    )
    if form is None:
        await message.answer("این فرم دیگر در دسترس نیست.")
        return
    settings = _settings()
    if settings["one_response_per_user"] and _already_responded(form_id, user_id):
        await message.answer("پاسخ شما قبلاً ثبت شده است.")
        return
    await state.set_data(
        {
            "form_id": form_id,
            "field_index": 0,
            "answers": [],
            "form_fields": form["fields"],
        }
    )
    await state.set_state(FormStates.waiting_for_answer)
    await _ask_field(message, form_id, form["fields"][0])


@router.callback_query(F.data.startswith("form:open:"))
async def form_open(callback: CallbackQuery, state: FSMContext) -> None:
    form_id = (callback.data or "").split(":", 2)[-1]
    form = next(
        (item for item in _read(FORMS_FILE) if item.get("id") == form_id and item.get("active")),
        None,
    )
    if not form or not form.get("fields"):
        await callback.answer("فرم در دسترس نیست.", show_alert=True)
        return
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    chat_type = getattr(callback.message.chat.type, "value", callback.message.chat.type)
    if chat_type != "private":
        await callback.answer(
            "برای حفظ حریم خصوصی، فرم را در گفتگوی خصوصی ربات تکمیل کن.",
            show_alert=True,
        )
        return
    settings = _settings()
    if settings["one_response_per_user"] and _already_responded(form_id, callback.from_user.id):
        await callback.answer("پاسخ شما قبلاً ثبت شده است.", show_alert=True)
        return
    await state.set_data(
        {
            "form_id": form_id,
            "field_index": 0,
            "answers": [],
            "form_fields": form["fields"],
        }
    )
    await state.set_state(FormStates.waiting_for_answer)
    await _ask_field(callback.message, form_id, form["fields"][0])
    await callback.answer()


async def _record_answer(
    message: Message,
    state: FSMContext,
    answer_value: str,
    *,
    selected_form_id: str | None = None,
    selected_field_id: str | None = None,
) -> None:
    user_id = message.from_user.id if message.from_user else 0
    data = await state.get_data()
    form_id = data.get("form_id")
    fields = data.get("form_fields")
    index = data.get("field_index")
    if (
        not isinstance(form_id, str)
        or not isinstance(fields, list)
        or type(index) is not int
        or not 0 <= index < len(fields)
    ):
        await state.clear()
        await message.answer("فرم شما معتبر نیست؛ دوباره از لینک فرم شروع کن.")
        return
    if selected_form_id is not None and selected_form_id != form_id:
        await message.answer("این گزینه برای فرم فعال شما نیست.")
        return

    field = fields[index]
    if not isinstance(field, dict):
        await state.clear()
        await message.answer("ساختار سؤال فرم معتبر نیست.")
        return
    if selected_field_id is not None and selected_field_id != field.get("id"):
        await message.answer("این گزینه برای سؤال فعلی نیست.")
        return

    answer = answer_value.strip()
    if not answer or len(answer) > MAX_TEXT_ANSWER_LENGTH:
        await message.answer(f"پاسخ باید بین ۱ تا {MAX_TEXT_ANSWER_LENGTH} نویسه باشد.")
        return
    if field.get("type") == "number":
        try:
            number = Decimal(answer)
        except InvalidOperation:
            await message.answer("برای این سؤال باید عدد معتبر وارد کنی.")
            return
        if not number.is_finite():
            await message.answer("عدد واردشده معتبر نیست.")
            return
    elif field.get("type") == "choice" and answer not in field.get("options", []):
        await message.answer("یکی از گزینه‌های مجاز را انتخاب کن.")
        return
    elif field.get("type") != "text":
        await state.clear()
        await message.answer("نوع سؤال پشتیبانی نمی‌شود.")
        return

    answers = list(data.get("answers", []))
    answers.append(
        {
            "field_id": field["id"],
            "question": field["question"],
            "answer": answer,
        }
    )
    next_index = index + 1
    if next_index < len(fields):
        await state.update_data(answers=answers, field_index=next_index)
        await _ask_field(message, form_id, fields[next_index])
        return

    settings = _settings()
    response = {
        "id": uuid.uuid4().hex[:12],
        "form_id": form_id,
        "user_id": user_id,
        "submitted_at": datetime.now(UTC).isoformat(),
        "answers": answers,
    }
    result = {"saved": False, "duplicate": False}

    def append_response(current: Any) -> list[dict[str, Any]]:
        if not isinstance(current, list) or any(not isinstance(item, dict) for item in current):
            raise FeatureStorageError(
                "Form response data is invalid; existing data was not changed."
            )
        if settings["one_response_per_user"] and any(
            item.get("form_id") == form_id and item.get("user_id") == user_id
            for item in current
        ):
            result["duplicate"] = True
            return current
        result["saved"] = True
        return [*current, response]

    update_json(RESPONSES_FILE, [], append_response)
    await state.clear()
    if result["duplicate"]:
        await message.answer("پاسخ شما قبلاً ثبت شده است.")
    elif result["saved"]:
        await message.answer("✅ پاسخ‌های شما با موفقیت ثبت شد. ممنون!")


@router.callback_query(F.data.startswith("form:choice:"))
async def form_choice_receive(callback: CallbackQuery, state: FSMContext) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 5 or not parts[4].isdigit():
        await callback.answer("گزینه نامعتبر است.", show_alert=True)
        return
    form_id, field_id, option_index = parts[2], parts[3], int(parts[4])
    data = await state.get_data()
    fields = data.get("form_fields")
    index = data.get("field_index")
    if (
        not isinstance(fields, list)
        or type(index) is not int
        or not 0 <= index < len(fields)
        or not isinstance(fields[index], dict)
    ):
        await state.clear()
        await callback.answer("فرم فعال پیدا نشد.", show_alert=True)
        return
    field = fields[index]
    options = field.get("options")
    if (
        field.get("type") != "choice"
        or field.get("id") != field_id
        or not isinstance(options, list)
        or option_index >= len(options)
    ):
        await callback.answer("این گزینه برای سؤال فعلی معتبر نیست.", show_alert=True)
        return
    await callback.answer()
    await _record_answer(
        callback.message,
        state,
        str(options[option_index]),
        selected_form_id=form_id,
        selected_field_id=field_id,
    )


@router.message(FormStates.waiting_for_answer)
async def form_answer_receive(message: Message, state: FSMContext) -> None:
    await _record_answer(message, state, message.text or "")


# FORM_RESPONSE_DASHBOARD_STAGE05: paginated owner-only response review.
def _response_page_keyboard(
    form_id: str,
    page: int,
    page_count: int,
    *,
    export_enabled: bool,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    navigation: list[InlineKeyboardButton] = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ قبلی",
                callback_data=f"form:responses:{form_id}:{page - 1}",
                style="primary",
            )
        )
    navigation.append(
        InlineKeyboardButton(
            text=f"{page + 1}/{page_count}",
            callback_data="form:responses:refresh",
            style="primary",
        )
    )
    if page + 1 < page_count:
        navigation.append(
            InlineKeyboardButton(
                text="بعدی ➡️",
                callback_data=f"form:responses:{form_id}:{page + 1}",
                style="primary",
            )
        )
    rows.append(navigation)
    if export_enabled:
        rows.append(
            [
                InlineKeyboardButton(
                    text="📥 دریافت CSV",
                    callback_data=f"form:export:{form_id}",
                    style="success",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ بازگشت به فرم",
                callback_data=f"form:manage:{form_id}",
                style="primary",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _response_page_view(
    form: dict[str, Any],
    records: list[dict[str, Any]],
    page: int,
    page_size: int,
) -> tuple[str, int, int]:
    selected, normalized_page, page_count = paginate_responses(records, page, page_size)
    title = html.escape(str(form.get("title", "Form")))
    lines = [
        f"<b>پاسخ‌های فرم «{title}»</b>",
        f"تعداد کل: <b>{len(records)}</b> · صفحه {normalized_page + 1}/{page_count}",
    ]
    for index, record in enumerate(selected, start=normalized_page * page_size + 1):
        user_id = html.escape(str(record.get("user_id", "—")))
        submitted_at = html.escape(str(record.get("submitted_at", "—")))
        lines.append(f"\n<b>{index}. کاربر {user_id}</b> · {submitted_at}")
        answers = record.get("answers", [])
        if isinstance(answers, list):
            for answer in answers:
                if not isinstance(answer, dict):
                    continue
                question = html.escape(str(answer.get("question", "—"))[:160])
                value = html.escape(str(answer.get("answer", "—"))[:220])
                lines.append(f"• {question}: {value}")
    rendered = "\n".join(lines)
    if len(rendered) > 3800:
        rendered = rendered[:3750] + "\n… برای جزئیات کامل فایل CSV را دریافت کن."
    return rendered, normalized_page, page_count


@router.callback_query(F.data.startswith("form:responses:"))
async def form_responses_callback(callback: CallbackQuery) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) < 3 or parts[2] == "refresh":
        await callback.answer()
        return
    form_id = parts[2]
    try:
        page = int(parts[3]) if len(parts) > 3 else 0
    except ValueError:
        await callback.answer("صفحه نامعتبر است.", show_alert=True)
        return

    form = _owned(form_id, callback.from_user.id)
    if not form:
        await callback.answer("فرم پیدا نشد یا متعلق به شما نیست.", show_alert=True)
        return
    records = [item for item in _responses() if item.get("form_id") == form_id]
    settings = _settings()
    text, normalized_page, page_count = _response_page_view(
        form, records, page, settings["response_page_size"]
    )
    if callback.message:
        await callback.message.edit_text(
            text,
            reply_markup=_response_page_keyboard(
                form_id,
                normalized_page,
                page_count,
                export_enabled=settings["csv_export_enabled"] and bool(records),
            ),
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("form:export:"))
async def form_responses_export_callback(callback: CallbackQuery) -> None:
    form_id = (callback.data or "").split(":", 2)[-1]
    user_id = callback.from_user.id
    form = _owned(form_id, user_id)
    if not form:
        await callback.answer("فرم پیدا نشد یا متعلق به شما نیست.", show_alert=True)
        return
    settings = _settings()
    if not settings["csv_export_enabled"]:
        await callback.answer("خروجی CSV در تنظیمات غیرفعال است.", show_alert=True)
        return
    records = [item for item in _responses() if item.get("form_id") == form_id]
    if not records:
        await callback.answer("هنوز پاسخی برای خروجی وجود ندارد.", show_alert=True)
        return
    payload = build_form_responses_csv(records)
    document = BufferedInputFile(payload, filename=f"form_{form_id}_responses.csv")
    await callback.answer("فایل پاسخ‌ها آماده شد.")
    if callback.message:
        await callback.message.answer_document(
            document=document,
            caption=f"CSV · {html.escape(str(form.get('title', 'Form')))} · {len(records)} پاسخ",
            parse_mode="HTML",
        )


@router.message(Command("form_responses"))
async def form_responses_command(message: Message, command: CommandObject) -> None:
    user_id = message.from_user.id if message.from_user else 0
    form_id = (command.args or "").strip()
    form = _owned(form_id, user_id)
    if not form:
        await message.answer("فرم پیدا نشد یا متعلق به شما نیست.")
        return
    records = [item for item in _responses() if item.get("form_id") == form_id]
    settings = _settings()
    text, page, page_count = _response_page_view(
        form, records, 0, settings["response_page_size"]
    )
    await message.answer(
        text,
        reply_markup=_response_page_keyboard(
            form_id,
            page,
            page_count,
            export_enabled=settings["csv_export_enabled"] and bool(records),
        ),
        parse_mode="HTML",
    )


def _save_form_settings(changes: dict[str, Any]) -> dict[str, Any]:
    def update(current: Any) -> dict[str, Any]:
        if not isinstance(current, dict):
            raise FeatureStorageError("Form Builder settings must be a JSON object.")
        return {**DEFAULT_SETTINGS, **current, **changes}

    update_json(SETTINGS_FILE, DEFAULT_SETTINGS, update)
    return _settings()


def _form_settings_keyboard(settings: dict[str, Any]) -> InlineKeyboardMarkup:
    export_label = "روشن" if settings["csv_export_enabled"] else "خاموش"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"📥 خروجی CSV: {export_label}",
                    callback_data="form:settings:export",
                    style="success" if settings["csv_export_enabled"] else "danger",
                )
            ],
            [
                InlineKeyboardButton(
                    text="➖",
                    callback_data="form:settings:page:-1",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text=f"تعداد پاسخ در هر صفحه: {settings['response_page_size']}",
                    callback_data="form:settings:refresh",
                    style="primary",
                ),
                InlineKeyboardButton(
                    text="➕",
                    callback_data="form:settings:page:1",
                    style="primary",
                ),
            ],
        ]
    )


def _form_settings_text(settings: dict[str, Any]) -> str:
    return (
        "⚙️ <b>تنظیمات Form Builder</b>\n"
        f"فعال: {'بله' if settings['enabled'] else 'خیر'}\n"
        f"ثبت یک پاسخ برای هر کاربر: {'فعال' if settings['one_response_per_user'] else 'غیرفعال'}\n"
        f"حداکثر فیلد هر فرم: {settings['max_fields']}\n"
        f"حداکثر گزینه هر سؤال انتخابی: {settings['max_choice_options']}\n"
        f"خروجی CSV: {'فعال' if settings['csv_export_enabled'] else 'غیرفعال'}\n"
        f"پاسخ در هر صفحه: {settings['response_page_size']}"
    )


@router.callback_query(F.data.startswith("form:settings:"))
async def form_settings_callback(callback: CallbackQuery) -> None:
    user_id = callback.from_user.id
    if not _allowed(user_id):
        await callback.answer("تنظیمات Form Builder در پلن فعلی در دسترس نیست.", show_alert=True)
        return
    parts = (callback.data or "").split(":")
    settings = _settings()
    if len(parts) >= 3 and parts[2] == "export":
        settings = _save_form_settings(
            {"csv_export_enabled": not settings["csv_export_enabled"]}
        )
    elif len(parts) == 4 and parts[2] == "page":
        try:
            delta = int(parts[3])
        except ValueError:
            await callback.answer("مقدار نامعتبر است.", show_alert=True)
            return
        if delta not in {-1, 1}:
            await callback.answer("مقدار نامعتبر است.", show_alert=True)
            return
        next_size = max(1, min(20, settings["response_page_size"] + delta))
        settings = _save_form_settings({"response_page_size": next_size})
    if callback.message:
        await callback.message.edit_text(
            _form_settings_text(settings),
            reply_markup=_form_settings_keyboard(settings),
            parse_mode="HTML",
        )
    await callback.answer()


@router.message(Command("form_settings"))
async def form_settings(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _allowed(user_id):
        await message.answer("تنظیمات Form Builder در پلن فعلی در دسترس نیست.")
        return
    settings = _settings()
    await message.answer(
        _form_settings_text(settings),
        reply_markup=_form_settings_keyboard(settings),
        parse_mode="HTML",
    )
