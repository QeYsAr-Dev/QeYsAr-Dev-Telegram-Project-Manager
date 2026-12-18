from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from bot.services.qdiamond_tiers import TIER_ORDER, QDiamondTierService, is_owner

DEFAULT_ORDERS_FILE = Path("data/qdiamond_orders.json")
ORDER_LIFETIME = timedelta(minutes=30)

_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class QDiamondOrderError(RuntimeError):
    pass


def _lock_for(path: Path) -> RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, RLock())


class QDiamondPurchaseOrderStore:
    """Persistent Telegram Stars orders with replay and amount protection."""

    def __init__(
        self,
        path: str | Path = DEFAULT_ORDERS_FILE,
        tiers: QDiamondTierService | None = None,
    ) -> None:
        self.path = Path(path)
        self.tiers = tiers or QDiamondTierService()
        self._lock = _lock_for(self.path)

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            yield

    @staticmethod
    def _now(value: datetime | None = None) -> datetime:
        current = value or datetime.now(UTC)

        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware datetime required.")

        return current.astimezone(UTC)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "orders": {}, "charges": {}}

        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise QDiamondOrderError("Unable to read Q Diamond orders.") from exc

        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("orders"), dict)
            or not isinstance(payload.get("charges"), dict)
        ):
            raise QDiamondOrderError("Invalid Q Diamond order storage.")

        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")

        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temporary, self.path)

        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise QDiamondOrderError("Unable to save Q Diamond orders.") from exc

    def create_order(
        self,
        user_id: int,
        tier: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid Telegram user ID.")

        if is_owner(user_id):
            raise QDiamondOrderError("The configured owner already has permanent access.")

        if tier not in ("diamond_1", "diamond_2", "diamond_3"):
            raise ValueError("Invalid Q Diamond tier.")

        current = self._now(now)
        plans = self.tiers.get_plans()["plans"]
        plan = plans.get(tier)

        if not isinstance(plan, dict) or plan.get("enabled") is not True:
            raise QDiamondOrderError("This Q Diamond plan is not available.")

        price = plan.get("price")
        duration = plan.get("duration_days")

        if isinstance(price, bool) or not isinstance(price, int) or price <= 0:
            raise QDiamondOrderError("This plan has no configured Stars price.")

        if (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or not 1 <= duration <= 3650
        ):
            raise QDiamondOrderError("This plan has an invalid duration.")

        active = self.tiers.get_subscription(user_id, now=current)

        if active is not None:
            active_tier = str(active.get("tier", "free"))

            if TIER_ORDER.get(tier, 0) < TIER_ORDER.get(active_tier, 0):
                raise QDiamondOrderError(
                    "A lower tier cannot be purchased while a higher tier is active."
                )

        order_id = uuid4().hex

        record = {
            "order_id": order_id,
            "user_id": user_id,
            "tier": tier,
            "stars_amount": price,
            "duration_days": duration,
            "currency": "XTR",
            "status": "pending",
            "created_at": current.isoformat(),
            "expires_at": (current + ORDER_LIFETIME).isoformat(),
        }

        with self._locked():
            payload = self._read()
            payload["orders"][order_id] = record
            self._write(payload)

        return dict(record)

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        if not isinstance(order_id, str) or not order_id:
            return None

        with self._locked():
            payload = self._read()
            record = payload["orders"].get(order_id)
            return dict(record) if isinstance(record, dict) else None

    def validate_pre_checkout(
        self,
        order_id: str,
        user_id: int,
        total_amount: int,
        currency: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        current = self._now(now)
        order = self.get_order(order_id)

        if not order or order.get("status") != "pending":
            return False

        if order.get("user_id") != user_id:
            return False

        if currency != "XTR" or order.get("currency") != "XTR":
            return False

        if order.get("stars_amount") != total_amount:
            return False

        try:
            expiry = datetime.fromisoformat(order["expires_at"])
        except (KeyError, TypeError, ValueError):
            return False

        if expiry.tzinfo is None or expiry.utcoffset() is None or expiry <= current:
            return False

        plan = self.tiers.get_plans()["plans"].get(str(order.get("tier")))
        return isinstance(plan, dict) and plan.get("enabled") is True

    def mark_paid(
        self,
        order_id: str,
        user_id: int,
        total_amount: int,
        payment_reference: str,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = self._now(now)

        if (
            not isinstance(payment_reference, str)
            or not payment_reference.strip()
            or len(payment_reference.strip()) > 200
        ):
            raise ValueError("Invalid Telegram payment reference.")

        reference = payment_reference.strip()
        reference_hash = hashlib.sha256(reference.encode("utf-8")).hexdigest()

        with self._locked():
            payload = self._read()
            order = payload["orders"].get(order_id)

            if not isinstance(order, dict):
                raise QDiamondOrderError("Q Diamond order not found.")

            if order.get("user_id") != user_id:
                raise QDiamondOrderError("Order owner mismatch.")

            if order.get("stars_amount") != total_amount:
                raise QDiamondOrderError("Payment amount does not match the order.")

            if order.get("status") in ("paid", "fulfilled"):
                if order.get("telegram_payment_charge_id") == reference:
                    return dict(order)

                raise QDiamondOrderError("Order has already been paid.")

            if order.get("status") != "pending":
                raise QDiamondOrderError("Order is not payable.")

            previous_order = payload["charges"].get(reference_hash)

            if previous_order is not None and previous_order != order_id:
                raise QDiamondOrderError("Telegram payment reference was already used.")

            order["status"] = "paid"
            order["telegram_payment_charge_id"] = reference
            order["paid_at"] = current.isoformat()

            payload["charges"][reference_hash] = order_id
            self._write(payload)

            return dict(order)

    def mark_fulfilled(self, order_id: str) -> dict[str, Any]:
        with self._locked():
            payload = self._read()
            order = payload["orders"].get(order_id)

            if not isinstance(order, dict):
                raise QDiamondOrderError("Q Diamond order not found.")

            if order.get("status") == "fulfilled":
                return dict(order)

            if order.get("status") != "paid":
                raise QDiamondOrderError("Only paid orders can be fulfilled.")

            order["status"] = "fulfilled"
            order["fulfilled_at"] = datetime.now(UTC).isoformat()

            self._write(payload)
            return dict(order)

    def list_orders(self, limit: int = 20) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Order limit must be between 1 and 100.")

        with self._locked():
            payload = self._read()
            records = [
                dict(item)
                for item in payload["orders"].values()
                if isinstance(item, dict)
            ]

        records.sort(
            key=lambda item: str(item.get("created_at", "")),
            reverse=True,
        )
        return records[:limit]

    def delete_user_data(self, user_id: int) -> bool:
        """Delete pending orders and anonymize completed order records."""
        if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Invalid Telegram user ID.")

        with self._locked():
            payload = self._read()
            changed = False

            for order_id, record in list(payload["orders"].items()):
                if not isinstance(record, dict) or record.get("user_id") != user_id:
                    continue

                if record.get("status") == "pending":
                    del payload["orders"][order_id]
                else:
                    record["user_id"] = None
                    record["telegram_payment_charge_id"] = None
                    record["redacted"] = True

                changed = True

            if changed:
                self._write(payload)

            return changed