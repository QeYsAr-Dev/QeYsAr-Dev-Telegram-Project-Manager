from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

DEFAULT_PLANS_FILE = Path("data/qdiamond_plans.json")
DEFAULT_SUBSCRIPTIONS_FILE = Path("data/qdiamond_subscriptions.json")
TIER_ORDER = {"free": 0, "diamond_1": 1, "diamond_2": 2, "diamond_3": 3}
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()

DEFAULT_PLANS: dict[str, Any] = {
    "version": 1,
    "plans": {
        "diamond_1": {
            "enabled": True,
            "duration_days": 30,
            "price": None,
            "features": [
                "q_reactions",
                "rich_message_basic",
                "rich_message_text",
                "rich_message_buttons",
                "rich_message_preview",
            ],
            "limits": {"templates": 5, "drafts": 10, "media_per_message": 5},
        },
        "diamond_2": {
            "enabled": True,
            "duration_days": 30,
            "price": None,
            "features": [
                "rich_message_basic",
                "rich_message_text",
                "rich_message_buttons",
                "rich_message_preview",
                "rich_message_advanced_blocks",
                "rich_message_media",
                "rich_message_templates",
                "rich_message_forms",
            ],
            "limits": {"templates": 25, "drafts": 50, "media_per_message": 20},
        },
        "diamond_3": {
            "enabled": True,
            "duration_days": 30,
            "price": None,
            "features": ["*"],
            "limits": {"templates": None, "drafts": None, "media_per_message": 50},
        },
    },
}


class TierStorageError(RuntimeError):
    pass


def get_owner_id() -> int | None:
    raw = os.getenv("QBUTTON_OWNER_ID", "").strip()
    if not raw:
        return None
    if not raw.isascii() or not raw.isdigit() or int(raw) <= 0:
        raise ValueError("QBUTTON_OWNER_ID must be a positive Telegram user ID.")
    return int(raw)


def is_owner(user_id: int) -> bool:
    owner_id = get_owner_id()
    return owner_id is not None and user_id == owner_id


def _lock_for(path: Path) -> RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, RLock())


class QDiamondTierService:
    """Three-tier entitlement store. Expiry disables access but never deletes user data."""

    def __init__(
        self,
        plans_path: str | Path = DEFAULT_PLANS_FILE,
        subscriptions_path: str | Path = DEFAULT_SUBSCRIPTIONS_FILE,
    ) -> None:
        self.plans_path = Path(plans_path)
        self.subscriptions_path = Path(subscriptions_path)
        self._lock = _lock_for(self.subscriptions_path)

    @contextmanager
    def _locked(self):
        self.subscriptions_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            yield

    @staticmethod
    def _read(path: Path, default: dict[str, Any]) -> dict[str, Any]:
        if not path.exists():
            return json.loads(json.dumps(default))
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TierStorageError(f"Unable to read {path.name}.") from exc
        if not isinstance(value, dict) or value.get("version") != 1:
            raise TierStorageError(f"Invalid {path.name} format.")
        return value

    @staticmethod
    def _write(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        try:
            temp.write_text(
                json.dumps(value, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temp, path)
        except OSError as exc:
            temp.unlink(missing_ok=True)
            raise TierStorageError(f"Unable to write {path.name}.") from exc

    def get_plans(self) -> dict[str, Any]:
        with self._locked():
            if not self.plans_path.exists():
                self._write(self.plans_path, DEFAULT_PLANS)
            data = self._read(self.plans_path, DEFAULT_PLANS)
            plans = data.get("plans")
            if not isinstance(plans, dict):
                raise TierStorageError("Invalid plans configuration.")
            return data

    def save_plans(self, plans: dict[str, Any]) -> None:
        if not isinstance(plans, dict):
            raise ValueError("Plans must be an object.")
        for tier in ("diamond_1", "diamond_2", "diamond_3"):
            item = plans.get(tier)
            if not isinstance(item, dict):
                raise ValueError(f"Missing plan: {tier}")
            if not isinstance(item.get("features"), list) or not isinstance(
                item.get("limits"), dict
            ):
                raise ValueError(f"Invalid plan definition: {tier}")
            if not isinstance(item.get("duration_days"), int) or item["duration_days"] < 1:
                raise ValueError(f"Invalid duration for {tier}")
        with self._locked():
            self._write(self.plans_path, {"version": 1, "plans": plans})

    def set_subscription(
        self,
        user_id: int,
        tier: str,
        expires_at: datetime,
        *,
        payment_reference: str | None = None,
    ) -> None:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid user ID.")
        if tier not in ("diamond_1", "diamond_2", "diamond_3"):
            raise ValueError("Invalid Q Diamond tier.")
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("Timezone-aware expiry required.")
        with self._locked():
            payload = self._read(self.subscriptions_path, {"version": 1, "users": {}})
            users = payload.setdefault("users", {})
            if not isinstance(users, dict):
                raise TierStorageError("Invalid subscriptions store.")
            users[str(user_id)] = {
                "tier": tier,
                "expires_at": expires_at.astimezone(UTC).isoformat(),
                "payment_reference": payment_reference,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            self._write(self.subscriptions_path, payload)

    def get_subscription(
        self, user_id: int, *, now: datetime | None = None
    ) -> dict[str, Any] | None:
        if is_owner(user_id):
            return {"tier": "diamond_3", "expires_at": None, "owner": True}
        current = now or datetime.now(UTC)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware current time required.")
        with self._locked():
            payload = self._read(self.subscriptions_path, {"version": 1, "users": {}})
            users = payload.get("users", {})
            record = users.get(str(user_id)) if isinstance(users, dict) else None
            if not isinstance(record, dict):
                return None
            try:
                expiry = datetime.fromisoformat(record["expires_at"])
            except (KeyError, TypeError, ValueError) as exc:
                raise TierStorageError("Invalid subscription expiry.") from exc
            if expiry.tzinfo is None or expiry.utcoffset() is None:
                raise TierStorageError("Subscription expiry must include timezone.")
            if expiry <= current:
                return None
            return dict(record)

    def get_tier(self, user_id: int, *, now: datetime | None = None) -> str:
        record = self.get_subscription(user_id, now=now)
        return str(record["tier"]) if record else "free"

    def has_feature(self, user_id: int, feature: str, *, now: datetime | None = None) -> bool:
        if is_owner(user_id):
            return True
        tier = self.get_tier(user_id, now=now)
        if tier == "free":
            return False
        plans = self.get_plans()["plans"]
        allowed: set[str] = set()
        for name, rank in TIER_ORDER.items():
            if rank and rank <= TIER_ORDER[tier]:
                item = plans.get(name, {})
                features = item.get("features", []) if isinstance(item, dict) else []
                if isinstance(features, list):
                    allowed.update(str(value) for value in features)
        return "*" in allowed or feature in allowed

    def get_limit(
        self, user_id: int, limit_name: str, *, now: datetime | None = None
    ) -> int | None:
        if is_owner(user_id):
            return None
        tier = self.get_tier(user_id, now=now)
        if tier == "free":
            return 0
        plans = self.get_plans()["plans"]
        limits: list[int | None] = []
        for name, rank in TIER_ORDER.items():
            if rank and rank <= TIER_ORDER[tier]:
                value = plans.get(name, {}).get("limits", {}).get(limit_name)
                if value is not None:
                    if not isinstance(value, int) or value < 0:
                        raise TierStorageError(f"Invalid limit: {limit_name}")
                    limits.append(value)
                elif limit_name in plans.get(name, {}).get("limits", {}):
                    return None
        return max(limits) if limits else 0

    def delete_subscription(self, user_id: int) -> bool:
        """Remove one user's tier record during the backed-up inactivity cleanup."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid user ID.")
        with self._locked():
            payload = self._read(self.subscriptions_path, {"version": 1, "users": {}})
            users = payload.get("users", {})
            if not isinstance(users, dict):
                raise TierStorageError("Invalid subscriptions store.")
            changed = users.pop(str(user_id), None) is not None
            if changed:
                self._write(self.subscriptions_path, payload)
            return changed
