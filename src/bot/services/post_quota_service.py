from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from bot.services.qdiamond_tiers import is_owner

FREE_DAILY_POST_LIMIT = 3
VIP_DURATION_DAYS = 30
RESERVATION_TTL = timedelta(minutes=30)
DEFAULT_POST_QUOTA_FILE = Path("data/post_quota.json")

_THREAD_LOCKS: dict[str, RLock] = {}
_THREAD_LOCKS_GUARD = RLock()


class PostQuotaError(RuntimeError):
    pass


class PostQuotaStorageError(PostQuotaError):
    pass


class DailyPostLimitReached(PostQuotaError):
    pass


class PostReservationInProgress(PostQuotaError):
    pass


class QuotaReservationNotFound(PostQuotaError):
    pass


class DuplicatePaymentReference(PostQuotaError):
    pass


@dataclass(frozen=True, slots=True)
class PostQuotaReservation:
    user_id: int
    date_key: str
    post_key: str
    token: str | None
    bypassed: bool = False
    already_counted: bool = False


def _thread_lock(path: Path) -> RLock:
    key = str(path.resolve())

    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, RLock())


class PostQuotaService:
    """
    Persistent UTC daily quota and 30-day VIP entitlement.

    activate_vip must only be called by trusted integration code
    after Q MEMBER has independently verified a payment.
    """

    def __init__(
        self,
        path: str | Path = DEFAULT_POST_QUOTA_FILE,
    ) -> None:
        self.path = Path(path)
        self._lock = _thread_lock(self.path)

    @staticmethod
    def _now(value: datetime | None = None) -> datetime:
        result = value or datetime.now(UTC)

        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("Timezone-aware datetime required.")

        return result.astimezone(UTC)

    @staticmethod
    def _validate_user(user_id: int) -> None:
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            raise ValueError("Invalid Telegram user ID.")

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {
            "version": 1,
            "users": {},
            "processed_payments": {},
            "processed_qdiamond_payments": {},
        }

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_name(self.path.name + ".lock")

        with self._lock, lock_path.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()

                handle.seek(0)
                msvcrt.locking(
                    handle.fileno(),
                    msvcrt.LK_LOCK,
                    1,
                )

                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(
                        handle.fileno(),
                        msvcrt.LK_UNLCK,
                        1,
                    )
            else:
                fcntl_api: Any = __import__("fcntl")
                fcntl_api.flock(handle.fileno(), fcntl_api.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl_api.flock(handle.fileno(), fcntl_api.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._empty()

        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PostQuotaStorageError("Unable to read quota storage.") from exc

        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("users"), dict)
            or not isinstance(
                payload.get("processed_payments"),
                dict,
            )
        ):
            raise PostQuotaStorageError("Invalid quota storage format.")

        # Backward-compatible schema extension; existing quota/VIP records remain intact.
        payload.setdefault("processed_qdiamond_payments", {})
        if not isinstance(payload["processed_qdiamond_payments"], dict):
            raise PostQuotaStorageError("Invalid Q Diamond payment records.")
        for record in payload["users"].values():
            if isinstance(record, dict):
                record.setdefault("qdiamond_expires_at", None)
        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        temporary = self.path.with_name(self.path.name + ".tmp")

        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(
                    payload,
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temporary, self.path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise PostQuotaStorageError("Unable to write quota storage.") from exc

    @staticmethod
    def _expiry(value: Any) -> datetime | None:
        if value is None:
            return None

        if not isinstance(value, str):
            raise PostQuotaStorageError("Invalid expiry value.")

        try:
            result = datetime.fromisoformat(value)
        except ValueError as exc:
            raise PostQuotaStorageError("Invalid expiry timestamp.") from exc

        if result.tzinfo is None or result.utcoffset() is None:
            raise PostQuotaStorageError("Expiry timestamp must include timezone.")

        return result.astimezone(UTC)

    @staticmethod
    def _user(payload: dict[str, Any], user_id: int) -> dict[str, Any]:
        user = payload["users"].setdefault(
            str(user_id),
            {
                "vip_expires_at": None,
                "qdiamond_expires_at": None,
                "daily": {},
            },
        )

        if not isinstance(user, dict):
            raise PostQuotaStorageError("Invalid user record.")

        user.setdefault("vip_expires_at", None)
        user.setdefault("qdiamond_expires_at", None)
        user.setdefault("daily", {})

        if not isinstance(user["daily"], dict):
            raise PostQuotaStorageError("Invalid user daily records.")

        return user

    @staticmethod
    def _record(user: dict[str, Any], date_key: str) -> dict[str, Any]:
        record = user["daily"].setdefault(
            date_key,
            {
                "committed_posts": [],
                "reservations": {},
            },
        )

        if (
            not isinstance(record, dict)
            or not isinstance(record.get("committed_posts"), list)
            or not isinstance(record.get("reservations"), dict)
        ):
            raise PostQuotaStorageError("Invalid daily quota record.")

        if not all(isinstance(item, str) for item in record["committed_posts"]):
            raise PostQuotaStorageError("Invalid committed post reference.")

        return record

    @staticmethod
    def _cleanup(record: dict[str, Any], now: datetime) -> bool:
        reservations = record["reservations"]
        removed = False

        for post_key, item in list(reservations.items()):
            if not isinstance(item, dict) or not isinstance(item.get("token"), str):
                raise PostQuotaStorageError("Invalid reservation.")

            expiry = PostQuotaService._expiry(item.get("expires_at"))

            if expiry is None:
                raise PostQuotaStorageError("Reservation expiration missing.")

            if expiry <= now:
                del reservations[post_key]
                removed = True

        return removed

    def get_vip_expiry(
        self,
        user_id: int,
    ) -> datetime | None:
        self._validate_user(user_id)

        if not self.path.exists():
            return None

        with self._locked():
            payload = self._read()
            user = payload["users"].get(str(user_id))

            if user is None:
                return None

            if not isinstance(user, dict):
                raise PostQuotaStorageError("Invalid user record.")

            return self._expiry(user.get("vip_expires_at"))

    def is_vip_active(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> bool:
        self._validate_user(user_id)
        current = self._now(now)
        if is_owner(user_id):
            return True
        expiry = self.get_vip_expiry(user_id)
        return expiry is not None and expiry > current

    def activate_vip(
        self,
        user_id: int,
        payment_reference: str,
        *,
        now: datetime | None = None,
    ) -> datetime:
        """
        Grant 30 days after trusted payment verification.

        A repeated payment reference is idempotent.
        Renewals extend from the current expiry if it is still active.
        """
        self._validate_user(user_id)
        current = self._now(now)

        if (
            not isinstance(payment_reference, str)
            or not payment_reference.strip()
            or len(payment_reference.strip()) > 200
        ):
            raise ValueError("Invalid payment reference.")

        reference_hash = hashlib.sha256(payment_reference.strip().encode("utf-8")).hexdigest()

        with self._locked():
            payload = self._read()
            payments = payload["processed_payments"]
            previous = payments.get(reference_hash)

            if previous is not None:
                if not isinstance(previous, dict):
                    raise PostQuotaStorageError("Invalid processed payment record.")

                if previous.get("user_id") != user_id:
                    raise DuplicatePaymentReference("Payment reference belongs to another user.")

                expiry = self._expiry(previous.get("expires_at"))

                if expiry is None:
                    raise PostQuotaStorageError("Processed payment has no expiry.")

                return expiry

            user = self._user(payload, user_id)
            old_expiry = self._expiry(user.get("vip_expires_at"))

            base = old_expiry if old_expiry is not None and old_expiry > current else current

            new_expiry = base + timedelta(days=VIP_DURATION_DAYS)
            user["vip_expires_at"] = new_expiry.isoformat()

            payments[reference_hash] = {
                "user_id": user_id,
                "expires_at": new_expiry.isoformat(),
            }

            self._write(payload)
            return new_expiry

    def get_qdiamond_expiry(self, user_id: int) -> datetime | None:
        self._validate_user(user_id)
        if not self.path.exists():
            return None
        with self._locked():
            payload = self._read()
            user = payload["users"].get(str(user_id))
            if user is None:
                return None
            if not isinstance(user, dict):
                raise PostQuotaStorageError("Invalid user record.")
            return self._expiry(user.get("qdiamond_expires_at"))

    def is_qdiamond_active(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> bool:
        self._validate_user(user_id)
        current = self._now(now)
        if is_owner(user_id):
            return True
        expiry = self.get_qdiamond_expiry(user_id)
        return expiry is not None and expiry > current

    def activate_qdiamond(
        self,
        user_id: int,
        payment_reference: str,
        *,
        now: datetime | None = None,
    ) -> datetime:
        """Grant a separate 30-day Q Diamond entitlement after trusted verification."""
        self._validate_user(user_id)
        current = self._now(now)
        if (
            not isinstance(payment_reference, str)
            or not payment_reference.strip()
            or len(payment_reference.strip()) > 200
        ):
            raise ValueError("Invalid payment reference.")
        reference_hash = hashlib.sha256(payment_reference.strip().encode("utf-8")).hexdigest()
        with self._locked():
            payload = self._read()
            payments = payload["processed_qdiamond_payments"]
            previous = payments.get(reference_hash)
            if previous is not None:
                if not isinstance(previous, dict):
                    raise PostQuotaStorageError("Invalid processed Q Diamond payment record.")
                if previous.get("user_id") != user_id:
                    raise DuplicatePaymentReference("Payment reference belongs to another user.")
                expiry = self._expiry(previous.get("expires_at"))
                if expiry is None:
                    raise PostQuotaStorageError("Processed Q Diamond payment has no expiry.")
                return expiry
            user = self._user(payload, user_id)
            old_expiry = self._expiry(user.get("qdiamond_expires_at"))
            base = old_expiry if old_expiry is not None and old_expiry > current else current
            new_expiry = base + timedelta(days=VIP_DURATION_DAYS)
            user["qdiamond_expires_at"] = new_expiry.isoformat()
            payments[reference_hash] = {
                "user_id": user_id,
                "expires_at": new_expiry.isoformat(),
            }
            self._write(payload)
            return new_expiry

    def delete_user_data(self, user_id: int) -> bool:
        """Delete personal entitlements and redact user IDs from payment tombstones."""
        self._validate_user(user_id)
        with self._locked():
            payload = self._read()
            changed = payload["users"].pop(str(user_id), None) is not None
            for collection_name in ("processed_payments", "processed_qdiamond_payments"):
                records = payload.get(collection_name, {})
                if not isinstance(records, dict):
                    raise PostQuotaStorageError("Invalid processed payment records.")
                for reference_hash, record in list(records.items()):
                    if isinstance(record, dict) and record.get("user_id") == user_id:
                        # Keep only the opaque hash to reject a replay; erase personal metadata.
                        records[reference_hash] = {"redacted": True}
                        changed = True
            if changed:
                self._write(payload)
            return changed

    def get_daily_status(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        self._validate_user(user_id)
        current = self._now(now)
        date_key = current.date().isoformat()

        if is_owner(user_id):
            return {
                "date": date_key,
                "is_vip": True,
                "used": 0,
                "reserved": 0,
                "limit": None,
                "remaining": None,
                "vip_expires_at": None,
            }

        with self._locked():
            payload = self._read()
            user = payload["users"].get(str(user_id))

            if user is None:
                user = {
                    "vip_expires_at": None,
                    "qdiamond_expires_at": None,
                    "daily": {},
                }

            if not isinstance(user, dict):
                raise PostQuotaStorageError("Invalid user record.")

            expiry = self._expiry(user.get("vip_expires_at"))
            qdiamond_expiry = self._expiry(user.get("qdiamond_expires_at"))
            active_vip = (expiry is not None and expiry > current) or (
                qdiamond_expiry is not None and qdiamond_expiry > current
            )

            if not isinstance(user.get("daily", {}), dict):
                raise PostQuotaStorageError("Invalid daily records.")

            record = self._record(user, date_key)
            changed = self._cleanup(record, current)

            if changed:
                payload["users"][str(user_id)] = user
                self._write(payload)

            used = len(set(record["committed_posts"]))
            reserved = len(record["reservations"])

            return {
                "date": date_key,
                "is_vip": active_vip,
                "used": used,
                "reserved": reserved,
                "limit": None if active_vip else FREE_DAILY_POST_LIMIT,
                "remaining": (
                    None
                    if active_vip
                    else max(
                        0,
                        FREE_DAILY_POST_LIMIT - used - reserved,
                    )
                ),
                "vip_expires_at": (expiry.isoformat() if expiry is not None else None),
            }

    def reserve_post(
        self,
        *,
        user_id: int,
        post_key: str,
        now: datetime | None = None,
    ) -> PostQuotaReservation:
        self._validate_user(user_id)
        current = self._now(now)

        if not isinstance(post_key, str) or not post_key.strip() or len(post_key.strip()) > 256:
            raise ValueError("Invalid post reference.")

        key = post_key.strip()
        date_key = current.date().isoformat()

        if is_owner(user_id):
            return PostQuotaReservation(
                user_id,
                date_key,
                key,
                None,
                bypassed=True,
            )

        with self._locked():
            payload = self._read()
            user = self._user(payload, user_id)

            vip_expiry = self._expiry(user.get("vip_expires_at"))
            qdiamond_expiry = self._expiry(user.get("qdiamond_expires_at"))
            if (vip_expiry is not None and vip_expiry > current) or (
                qdiamond_expiry is not None and qdiamond_expiry > current
            ):
                return PostQuotaReservation(
                    user_id,
                    date_key,
                    key,
                    None,
                    bypassed=True,
                )

            record = self._record(user, date_key)
            changed = self._cleanup(record, current)

            committed = set(record["committed_posts"])
            if key in committed:
                if changed:
                    self._write(payload)

                return PostQuotaReservation(
                    user_id,
                    date_key,
                    key,
                    None,
                    already_counted=True,
                )

            reservations = record["reservations"]

            if key in reservations:
                if changed:
                    self._write(payload)

                raise PostReservationInProgress("This post is already being processed.")

            if len(committed) + len(reservations) >= FREE_DAILY_POST_LIMIT:
                if changed:
                    self._write(payload)

                raise DailyPostLimitReached("Daily free-post limit reached.")

            token = uuid4().hex
            reservations[key] = {
                "token": token,
                "expires_at": (current + RESERVATION_TTL).isoformat(),
            }

            payload["users"][str(user_id)] = user
            self._write(payload)

            return PostQuotaReservation(user_id, date_key, key, token)

    def commit_reservation(
        self,
        reservation: PostQuotaReservation | None,
    ) -> None:
        if reservation is None or reservation.token is None:
            return

        with self._locked():
            payload = self._read()
            user = payload["users"].get(str(reservation.user_id))

            if not isinstance(user, dict):
                raise QuotaReservationNotFound("User record missing.")

            record = user.get("daily", {}).get(reservation.date_key)

            if not isinstance(record, dict):
                raise QuotaReservationNotFound("Quota day missing.")

            committed = record.get("committed_posts")
            reservations = record.get("reservations")

            if not isinstance(committed, list) or not isinstance(reservations, dict):
                raise PostQuotaStorageError("Invalid quota day.")

            current = reservations.get(reservation.post_key)

            if reservation.post_key in committed:
                if isinstance(current, dict) and current.get("token") == reservation.token:
                    del reservations[reservation.post_key]
                    self._write(payload)
                return

            if not isinstance(current, dict) or current.get("token") != reservation.token:
                raise QuotaReservationNotFound("Reservation expired or was replaced.")

            del reservations[reservation.post_key]
            committed.append(reservation.post_key)
            self._write(payload)

    def release_reservation(
        self,
        reservation: PostQuotaReservation | None,
    ) -> None:
        if reservation is None or reservation.token is None:
            return

        with self._locked():
            payload = self._read()
            user = payload["users"].get(str(reservation.user_id))

            if not isinstance(user, dict):
                return

            record = user.get("daily", {}).get(reservation.date_key)

            if not isinstance(record, dict):
                return

            reservations = record.get("reservations")

            if not isinstance(reservations, dict):
                return

            current = reservations.get(reservation.post_key)

            if isinstance(current, dict) and current.get("token") == reservation.token:
                del reservations[reservation.post_key]
                self._write(payload)


def daily_limit_message(language: str) -> str:
    if language == "fa":
        return (
            "محدودیت ثبت پست روزانه شما تکمیل شده است.\n\n"
            "در طرح رایگان می‌توانید روزانه ۳ پست جدید ثبت کنید.\n\n"
            "برای ثبت پست‌های نامحدود، اشتراک VIP را فعال کنید."
        )

    return (
        "You have reached your daily post limit.\n\n"
        "The free plan allows 3 new posts per day.\n\n"
        "Activate VIP to register unlimited posts."
    )


def post_in_progress_message(language: str) -> str:
    if language == "fa":
        return "یک عملیات ثبت پست برای شما در حال انجام است.\nلطفاً تا پایان عملیات کمی صبر کنید."

    return "A post registration operation is already in progress.\nPlease wait until it finishes."
