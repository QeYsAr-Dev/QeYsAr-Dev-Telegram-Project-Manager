from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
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
            "limits": {
                "templates": 5, "drafts": 10, "media_per_message": 5,
                "buttons_per_message": 5, "channels": 3,
            },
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
            "limits": {
                "templates": 25, "drafts": 50, "media_per_message": 20,
                "buttons_per_message": 10, "channels": 10,
            },
        },
        "diamond_3": {
            "enabled": True,
            "duration_days": 30,
            "price": None,
            "features": ["*"],
            "limits": {
                "templates": None,
                "drafts": None,
                "media_per_message": 50,
                "buttons_per_message": 50,
                "channels": None,
            },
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

            # Backfill new channel/button entitlements on existing installations
            # without overwriting owner-customized prices, features, or limits.
            changed = False
            for tier, default_plan in DEFAULT_PLANS["plans"].items():
                plan = plans.get(tier)
                if not isinstance(plan, dict):
                    plan = json.loads(json.dumps(default_plan))
                    plans[tier] = plan
                    changed = True
                limits = plan.get("limits")
                if not isinstance(limits, dict):
                    limits = {}
                    plan["limits"] = limits
                    changed = True
                for limit_name in ("channels", "buttons_per_message"):
                    if limit_name not in limits:
                        limits[limit_name] = default_plan["limits"][limit_name]
                        changed = True

            if changed:
                self._write(self.plans_path, data)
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


    def update_plan(
        self,
        tier: str,
        *,
        price: int | None,
        enabled: bool,
        duration_days: int | None = None,
    ) -> dict[str, Any]:
        """Safely update Stars price, sale availability and duration."""
        if tier not in ("diamond_1", "diamond_2", "diamond_3"):
            raise ValueError("Invalid Q Diamond tier.")

        if price is not None and (
            isinstance(price, bool)
            or not isinstance(price, int)
            or not 1 <= price <= 2_000_000_000
        ):
            raise ValueError("Stars price must be a positive integer.")

        if not isinstance(enabled, bool):
            raise ValueError("Enabled must be boolean.")

        if duration_days is not None and (
            isinstance(duration_days, bool)
            or not isinstance(duration_days, int)
            or not 1 <= duration_days <= 3650
        ):
            raise ValueError("Duration must be between 1 and 3650 days.")

        plans = self.get_plans()["plans"]
        item = plans.get(tier)

        if not isinstance(item, dict):
            raise TierStorageError("Plan configuration is missing.")

        item["price"] = price
        item["enabled"] = enabled

        if duration_days is not None:
            item["duration_days"] = duration_days

        self.save_plans(plans)
        return dict(item)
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

    def activate_paid_subscription(
        self,
        user_id: int,
        tier: str,
        *,
        payment_reference: str,
        order_id: str,
        stars_amount: int,
        duration_days: int,
        now: datetime | None = None,
    ) -> datetime:
        """Atomically grant a paid tier and record its idempotent receipt."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid user ID.")

        if tier not in ("diamond_1", "diamond_2", "diamond_3"):
            raise ValueError("Invalid Q Diamond tier.")

        if (
            not isinstance(payment_reference, str)
            or not payment_reference.strip()
            or len(payment_reference.strip()) > 200
        ):
            raise ValueError("Invalid payment reference.")

        if (
            not isinstance(order_id, str)
            or not order_id.strip()
            or len(order_id) > 128
        ):
            raise ValueError("Invalid order ID.")

        if (
            isinstance(stars_amount, bool)
            or not isinstance(stars_amount, int)
            or stars_amount <= 0
        ):
            raise ValueError("Invalid Stars amount.")

        if (
            isinstance(duration_days, bool)
            or not isinstance(duration_days, int)
            or not 1 <= duration_days <= 3650
        ):
            raise ValueError("Invalid subscription duration.")

        current = now or datetime.now(UTC)

        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware current time required.")

        current = current.astimezone(UTC)
        reference = payment_reference.strip()
        reference_hash = hashlib.sha256(reference.encode("utf-8")).hexdigest()

        with self._locked():
            payload = self._read(
                self.subscriptions_path,
                {"version": 1, "users": {}},
            )

            users = payload.setdefault("users", {})
            processed = payload.setdefault("processed_payments", {})
            transactions = payload.setdefault("transactions", [])

            if not isinstance(users, dict):
                raise TierStorageError("Invalid users store.")

            if not isinstance(processed, dict):
                raise TierStorageError("Invalid processed payments.")

            if not isinstance(transactions, list):
                raise TierStorageError("Invalid transaction ledger.")

            previous = processed.get(reference_hash)

            if previous is not None:
                if not isinstance(previous, dict):
                    raise TierStorageError("Invalid processed payment record.")

                if previous.get("redacted"):
                    raise ValueError("Payment reference has already been processed.")

                if (
                    previous.get("user_id") != user_id
                    or previous.get("order_id") != order_id
                    or previous.get("tier") != tier
                    or previous.get("stars_amount") != stars_amount
                ):
                    raise ValueError("Payment reference is linked to another transaction.")

                expiry = datetime.fromisoformat(previous["expires_at"])

                if expiry.tzinfo is None or expiry.utcoffset() is None:
                    raise TierStorageError("Invalid processed payment expiry.")

                return expiry.astimezone(UTC)

            previous_user = users.get(str(user_id))

            if previous_user is not None and not isinstance(previous_user, dict):
                raise TierStorageError("Invalid previous user subscription.")

            old_tier = "free"
            old_expiry = None

            if isinstance(previous_user, dict):
                old_tier = str(previous_user.get("tier", "free"))
                raw_expiry = previous_user.get("expires_at")

                if raw_expiry:
                    try:
                        old_expiry = datetime.fromisoformat(raw_expiry)
                    except (TypeError, ValueError) as exc:
                        raise TierStorageError("Invalid previous subscription expiry.") from exc

                    if old_expiry.tzinfo is None or old_expiry.utcoffset() is None:
                        raise TierStorageError("Previous expiry must include timezone.")

                    old_expiry = old_expiry.astimezone(UTC)

            active_old = old_expiry is not None and old_expiry > current
            old_rank = TIER_ORDER.get(old_tier, 0)
            new_rank = TIER_ORDER[tier]

            effective_tier = (
                old_tier
                if active_old and old_rank > new_rank
                else tier
            )

            base = old_expiry if active_old and old_expiry is not None else current
            new_expiry = base + timedelta(days=duration_days)

            previous_tier = old_tier if active_old else "free"
            previous_expiry = old_expiry.isoformat() if active_old else None

            users[str(user_id)] = {
                "tier": effective_tier,
                "expires_at": new_expiry.isoformat(),
                "payment_reference": reference,
                "updated_at": current.isoformat(),
            }

            transactions.append(
                {
                    "user_id": user_id,
                    "order_id": order_id,
                    "tier": tier,
                    "effective_tier": effective_tier,
                    "duration_days": duration_days,
                    "stars_amount": stars_amount,
                    "currency": "XTR",
                    "payment_reference": reference,
                    "previous_tier": previous_tier,
                    "previous_expires_at": previous_expiry,
                    "created_at": current.isoformat(),
                    "expires_at": new_expiry.isoformat(),
                    "status": "fulfilled",
                }
            )

            if len(transactions) > 10000:
                del transactions[:-10000]

            processed[reference_hash] = {
                "user_id": user_id,
                "order_id": order_id,
                "tier": tier,
                "stars_amount": stars_amount,
                "expires_at": new_expiry.isoformat(),
            }

            self._write(self.subscriptions_path, payload)
            return new_expiry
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

    def update_plan_limit(
        self,
        tier: str,
        limit_name: str,
        limit: int | None,
    ) -> dict[str, Any]:
        """Update a supported per-tier quota without changing other plan settings.

        ``None`` means unlimited and zero disables new usage. Existing drafts,
        attachments and channel registrations are never deleted when a limit drops.
        """
        maxima = {
            "channels": 1000,
            "buttons_per_message": 50,
            "media_per_message": 50,
        }
        if tier not in ("diamond_1", "diamond_2", "diamond_3"):
            raise ValueError("Invalid Q Diamond tier.")
        if limit_name not in maxima:
            raise ValueError("Unsupported Q Diamond limit.")
        if limit is not None and (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 0 <= limit <= maxima[limit_name]
        ):
            raise ValueError(
                f"{limit_name} must be between 0 and {maxima[limit_name]}, or None."
            )
        plans = self.get_plans()["plans"]
        plan = plans.get(tier)
        if not isinstance(plan, dict):
            raise TierStorageError("Plan configuration is missing.")
        limits = plan.setdefault("limits", {})
        if not isinstance(limits, dict):
            raise TierStorageError("Invalid plan limits configuration.")
        limits[limit_name] = limit
        self.save_plans(plans)
        return dict(plan)

    def update_channel_limit(self, tier: str, limit: int | None) -> dict[str, Any]:
        """Backward-compatible channel-limit updater."""
        return self.update_plan_limit(tier, "channels", limit)

    def get_limit(
        self, user_id: int, limit_name: str, *, now: datetime | None = None
    ) -> int | None:
        """Return exact channel/media/button quotas and inherited catalog quotas."""
        if is_owner(user_id):
            return None
        tier = self.get_tier(user_id, now=now)
        if tier == "free":
            return 1 if limit_name == "channels" else 0
        plans = self.get_plans()["plans"]
        if limit_name in {"channels", "buttons_per_message", "media_per_message"}:
            limits = plans.get(tier, {}).get("limits", {})
            if not isinstance(limits, dict) or limit_name not in limits:
                return 0
            value = limits[limit_name]
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise TierStorageError(f"Invalid limit: {limit_name}")
            return value
        limits: list[int | None] = []
        for name, rank in TIER_ORDER.items():
            if rank and rank <= TIER_ORDER[tier]:
                value = plans.get(name, {}).get("limits", {}).get(limit_name)
                if value is not None:
                    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                        raise TierStorageError(f"Invalid limit: {limit_name}")
                    limits.append(value)
                elif limit_name in plans.get(name, {}).get("limits", {}):
                    return None
        return max(limits) if limits else 0

    def get_transactions(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return the newest paid Q Diamond transactions."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Transaction limit must be between 1 and 100.")

        with self._locked():
            payload = self._read(
                self.subscriptions_path,
                {"version": 1, "users": {}},
            )

            transactions = payload.get("transactions", [])

            if not isinstance(transactions, list):
                raise TierStorageError("Invalid Q Diamond transaction ledger.")

            return [
                dict(item)
                for item in reversed(transactions[-limit:])
                if isinstance(item, dict)
            ]

    def list_active_subscriptions(
        self,
        *,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Return active subscription records for owner reports."""
        current = now or datetime.now(UTC)

        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware current time required.")

        current = current.astimezone(UTC)

        with self._locked():
            payload = self._read(
                self.subscriptions_path,
                {"version": 1, "users": {}},
            )

            users = payload.get("users", {})

            if not isinstance(users, dict):
                raise TierStorageError("Invalid subscriptions store.")

            active = []

            for raw_user_id, record in users.items():
                if not isinstance(record, dict):
                    continue

                try:
                    user_id = int(raw_user_id)
                    expiry = datetime.fromisoformat(record["expires_at"])
                except (TypeError, ValueError, KeyError):
                    continue

                if expiry.tzinfo is None or expiry.utcoffset() is None:
                    continue

                if expiry.astimezone(UTC) > current:
                    active.append({"user_id": user_id, **record})

            return sorted(active, key=lambda item: item["expires_at"])

    def redact_user_transactions(self, user_id: int) -> bool:
        """Anonymize transaction identities while preserving replay protection."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid user ID.")

        with self._locked():
            payload = self._read(
                self.subscriptions_path,
                {"version": 1, "users": {}},
            )

            processed = payload.setdefault("processed_payments", {})
            transactions = payload.setdefault("transactions", [])

            if not isinstance(processed, dict) or not isinstance(transactions, list):
                raise TierStorageError("Invalid payment ledger.")

            changed = False

            for reference_hash, record in list(processed.items()):
                if isinstance(record, dict) and record.get("user_id") == user_id:
                    processed[reference_hash] = {"redacted": True}
                    changed = True

            for record in transactions:
                if isinstance(record, dict) and record.get("user_id") == user_id:
                    record["user_id"] = None
                    record["order_id"] = None
                    record["payment_reference"] = None
                    record["redacted"] = True
                    changed = True

            if changed:
                self._write(self.subscriptions_path, payload)

            return changed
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
