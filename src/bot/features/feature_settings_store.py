from __future__ import annotations

import contextlib
import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from threading import RLock
from typing import Any

DEFAULT_SETTINGS_ROOT = Path("data/settings")

FEATURES: dict[str, dict[str, Any]] = {
    "language": {
        "label": "زبان و بومی‌سازی",
        "description": "زبان پیش‌فرض و زبان‌های قابل انتخاب رابط کاربری.",
        "defaults": {
            "default_language": "fa",
            "allow_english": True,
            "preserve_user_choice": True,
        },
        "choices": {"default_language": ("fa", "en-US")},
    },
    "force_join": {
        "label": "عضویت اجباری",
        "description": "کنترل کانال عضویت و زمان بررسی مجدد.",
        "defaults": {
            "enabled": True,
            "channel": "@QeYsAr_Dev",
            "check_callbacks": True,
        },
    },
    "project_registration": {
        "label": "ثبت پروژه و لینک پست",
        "description": "اعتبارسنجی پست، جلوگیری از ثبت تکراری و تأیید نهایی.",
        "defaults": {
            "require_confirmation": True,
            "block_duplicate_posts": True,
            "max_url_length": 2048,
        },
        "ranges": {"max_url_length": (128, 4096)},
    },
    "github_readme": {
        "label": "GitHub و README",
        "description": "اعتبارسنجی مخزن، README و زمان انتظار درخواست‌ها.",
        "defaults": {
            "verify_repository": True,
            "verify_readme": True,
            "allow_private_repositories": False,
            "timeout_seconds": 12,
        },
        "ranges": {"timeout_seconds": (3, 60)},
    },
    "button_builder": {
        "label": "Button Builder",
        "description": "سهمیه روزانه و سقف دکمه‌ها و طول عنوان.",
        "defaults": {
            "free_posts_per_day": 3,
            "free_max_buttons": 5,
            "vip_max_buttons": 10,
            "max_title_chars": 64,
        },
        "ranges": {
            "free_posts_per_day": (0, 100),
            "free_max_buttons": (1, 100),
            "vip_max_buttons": (1, 100),
            "max_title_chars": (1, 64),
        },
    },
    "button_layout": {
        "label": "چیدمان دکمه‌ها",
        "description": "فعال بودن چیدمان افقی، عمودی و ترکیبی.",
        "defaults": {
            "allow_horizontal": True,
            "allow_vertical": True,
            "allow_mixed": True,
            "default_layout": "horizontal",
        },
        "choices": {"default_layout": ("horizontal", "vertical", "mixed")},
    },
    "project_management": {
        "label": "مدیریت پروژه‌ها",
        "description": "ویرایش و حذف مستقل پروژه‌ها و اندازه صفحه‌بندی.",
        "defaults": {"allow_edit": True, "allow_delete": True, "page_size": 10},
        "ranges": {"page_size": (5, 25)},
    },
    "channel_access": {
        "label": "کانال و سطح دسترسی",
        "description": "مالکیت Creator و اعتبارسنجی دسترسی مدیران.",
        "defaults": {
            "require_creator_registration": True,
            "recheck_admin_rights": True,
            "allow_approved_managers": True,
            "discussion_comments_enabled": True,
            "auto_attach_comments_button": True,
        },
    },
    "q_reactions": {
        "label": "Q Reactions",
        "description": "فعال بودن واکنش‌ها و محدودیت هر پست.",
        "defaults": {
            "enabled": True,
            "max_reactions_per_post": 73,
            "allow_custom_emoji": True,
        },
        "ranges": {"max_reactions_per_post": (1, 73)},
    },
    "rich_message": {
        "label": "Rich Message Studio",
        "description": "سقف بلوک‌ها و متن و استفاده از قالب‌ها.",
        "defaults": {
            "enabled": True,
            "max_blocks": 30,
            "max_text_chars": 32768,
            "templates_enabled": True,
        },
        "ranges": {"max_blocks": (1, 40), "max_text_chars": (1024, 32768)},
    },
    "media_studio": {
        "label": "Media Studio",
        "description": "انواع رسانه، ظرفیت کتابخانه و تعداد رسانه هر پیام.",
        "defaults": {
            "enabled": True,
            "enabled_types": ["photo", "video", "document"],
            "max_assets_per_user": 100,
            "max_media_per_message": 5,
        },
        "ranges": {
            "max_assets_per_user": (1, 5000),
            "max_media_per_message": (1, 50),
        },
        "list_fields": {"enabled_types": ("photo", "video", "document")},
    },
    "form_builder": {
        "label": "Form Builder",
        "description": "تعداد فیلدها، گزینه‌های سؤال انتخابی و پاسخ تکراری.",
        "defaults": {
            "enabled": True,
            "one_response_per_user": True,
            "max_fields": 12,
            "max_choice_options": 10,
        },
        "ranges": {"max_fields": (1, 50), "max_choice_options": (2, 20)},
    },
    "qdiamond": {
        "label": "Q Diamond",
        "description": "فعال بودن اشتراک و مدت پیش‌فرض پلن‌ها.",
        "defaults": {
            "enabled": True,
            "default_duration_days": 30,
            "allow_tier_1": True,
            "allow_tier_2": True,
            "allow_tier_3": True,
        },
        "ranges": {"default_duration_days": (1, 3650)},
    },
    "qcoin": {
        "label": "Q Coin",
        "description": (
            "کیف پول اعتباری داخلی با دفترکل تغییرناپذیر؛ پرداخت خارجی در این مرحله فعال نیست."
        ),
        "defaults": {
            "enabled": False,
            "unit_name": "Q Coin",
            "minimum_transfer": 1,
            "daily_transfer_limit": 0,
            "transfer_enabled": False,
            "max_balance": 1000000000,
            "history_page_size": 10,
            "button_pack_10_enabled": False,
            "button_pack_10_price": 0,
            "button_pack_10_duration_days": 30,
        },
        "ranges": {
            "minimum_transfer": (1, 1000000),
            "daily_transfer_limit": (0, 100000000),
            "max_balance": (1, 9000000000000000),
            "history_page_size": (5, 20),
            "button_pack_10_price": (0, 1000000000),
            "button_pack_10_duration_days": (1, 3650),
        },
    },
    "advanced_modes": {
        "label": "حالت‌های پیشرفته تلگرام",
        "description": "جست‌وجوی Inline و دستیار Telegram Business / Secretary با مجوزهای محدود.",
        "defaults": {
            "inline_mode_enabled": False,
            "inline_results_limit": 10,
            "business_mode_enabled": False,
            "secretary_mode_enabled": False,
            "secretary_auto_reply_text": "سلام، پیام شما دریافت شد. در اولین فرصت پاسخ می‌دهیم.",
            "inbox_page_size": 20,
        },
        "ranges": {
            "inline_results_limit": (1, 50),
            "inbox_page_size": (5, 50),
        },
    },
}

READ_ONLY_DISABLED: dict[str, frozenset[str]] = {
}

_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class FeatureSettingsError(RuntimeError):
    """Raised when feature settings are invalid or cannot be persisted."""


def _lock_for(path: Path) -> RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, RLock())


def _clone(value: Any) -> Any:
    return deepcopy(value)


class FeatureSettingsStore:
    """Validated per-feature JSON settings with atomic writes and no silent data reset."""

    def __init__(self, root: str | Path = DEFAULT_SETTINGS_ROOT) -> None:
        self.root = Path(root)

    def feature_ids(self) -> tuple[str, ...]:
        return tuple(FEATURES)

    def path_for(self, feature: str) -> Path:
        if feature not in FEATURES:
            raise KeyError(f"Unknown feature: {feature}")
        return self.root / f"{feature}.json"

    @staticmethod
    def _validate(feature: str, values: dict[str, Any]) -> None:
        spec = FEATURES[feature]
        for key, default in spec["defaults"].items():
            value = values.get(key, default)
            if isinstance(default, bool):
                valid = type(value) is bool
            elif isinstance(default, int):
                valid = type(value) is int
            elif isinstance(default, str):
                valid = isinstance(value, str) and bool(value.strip())
            elif isinstance(default, list):
                choices = set(spec.get("list_fields", {}).get(key, ()))
                valid = (
                    isinstance(value, list)
                    and all(isinstance(item, str) and item in choices for item in value)
                    and len(value) == len(set(value))
                )
            else:
                valid = type(value) is type(default)
            if not valid:
                raise FeatureSettingsError(f"Invalid value for {feature}.{key}")
            if key in READ_ONLY_DISABLED.get(feature, frozenset()) and value is not False:
                raise FeatureSettingsError(
                    f"{feature}.{key} is locked until its runtime module is implemented"
                )

            choices = spec.get("choices", {}).get(key)
            if choices and not isinstance(value, list) and value not in choices:
                raise FeatureSettingsError(f"Unsupported value for {feature}.{key}")

            bounds = spec.get("ranges", {}).get(key)
            if bounds and not bounds[0] <= value <= bounds[1]:
                raise FeatureSettingsError(
                    f"{feature}.{key} must be between {bounds[0]} and {bounds[1]}"
                )

    def get(self, feature: str) -> dict[str, Any]:
        path = self.path_for(feature)
        with _lock_for(path):
            if not path.exists():
                return _clone(FEATURES[feature]["defaults"])
            try:
                stored = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                raise FeatureSettingsError(
                    f"Could not read {path.name}; the original file was not changed."
                ) from exc
            if not isinstance(stored, dict):
                raise FeatureSettingsError(
                    f"Invalid object in {path.name}; the original file was not changed."
                )
            merged = {**_clone(FEATURES[feature]["defaults"]), **stored}
            self._validate(feature, merged)
            return merged

    def _write(self, feature: str, values: dict[str, Any]) -> None:
        self._validate(feature, values)
        path = self.path_for(feature)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(values, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.unlink(temp_name)
            raise FeatureSettingsError(f"Could not write {path.name}.") from exc

    def set(self, feature: str, key: str, value: Any) -> dict[str, Any]:
        path = self.path_for(feature)
        if key not in FEATURES[feature]["defaults"]:
            raise KeyError(f"Unknown setting: {feature}.{key}")
        with _lock_for(path):
            current = self.get(feature)
            candidate = {**current, key: value}
            self._validate(feature, candidate)
            self._write(feature, candidate)
            return candidate

    def toggle(self, feature: str, key: str) -> dict[str, Any]:
        path = self.path_for(feature)
        with _lock_for(path):
            current = self.get(feature)
            value = current.get(key)
            if type(value) is not bool:
                raise FeatureSettingsError(f"{feature}.{key} is not a boolean setting")
            return self.set(feature, key, not value)

    def adjust(self, feature: str, key: str, delta: int) -> dict[str, Any]:
        if type(delta) is not int or delta == 0:
            raise ValueError("Adjustment must be a non-zero integer")
        path = self.path_for(feature)
        with _lock_for(path):
            current = self.get(feature)
            value = current.get(key)
            if type(value) is not int:
                raise FeatureSettingsError(f"{feature}.{key} is not an integer setting")
            bounds = FEATURES[feature].get("ranges", {}).get(key)
            if not bounds:
                raise FeatureSettingsError(f"{feature}.{key} cannot be adjusted")
            updated = min(bounds[1], max(bounds[0], value + delta))
            return self.set(feature, key, updated)

    def reset(self, feature: str) -> dict[str, Any]:
        defaults = _clone(FEATURES[feature]["defaults"])
        path = self.path_for(feature)
        with _lock_for(path):
            self._write(feature, defaults)
        return defaults

    def ensure_all(self) -> None:
        for feature in FEATURES:
            path = self.path_for(feature)
            with _lock_for(path):
                values = self.get(feature)
                if path.exists():
                    stored = json.loads(path.read_text(encoding="utf-8-sig"))
                    required = set(FEATURES[feature]["defaults"])
                    if isinstance(stored, dict) and required.issubset(stored):
                        continue
                self._write(feature, values)

# Q_REACTIONS_DEFAULT_CAPACITY_STAGE06

# DISCUSSION_SETTINGS_STAGE07

# TELEGRAM_MODES_SETTINGS_STAGE08

# QCOIN_WALLET_STAGE09

# QCOIN_BUTTON_PACK_SETTINGS_STAGE10
