from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.storage import FeatureStorageError, read_json, update_json

DEFAULT_QCOIN_WALLET_FILE = Path("data/qcoin_wallet.json")
MAX_HISTORY_PAGE_SIZE = 20


class QCoinError(RuntimeError):
    """Base error for Q Coin wallet operations."""


class QCoinDisabledError(QCoinError):
    """Q Coin is disabled by the owner."""


class QCoinInsufficientFunds(QCoinError):
    """The wallet does not contain enough Q Coin."""


class QCoinLimitError(QCoinError):
    """A configured Q Coin limit would be exceeded."""


class QCoinIdempotencyConflict(QCoinError):
    """An idempotency key was reused for a different financial operation."""


def _positive_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer.")
    return value


def _reason(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("Transaction reason must be text.")
    cleaned = value.strip()
    if not 2 <= len(cleaned) <= 160:
        raise ValueError("Transaction reason must contain 2–160 characters.")
    return cleaned


def _idempotency_key(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("Idempotency key must be text.")
    cleaned = value.strip()
    if not 8 <= len(cleaned) <= 200:
        raise ValueError("Idempotency key must contain 8–200 characters.")
    return cleaned


def _utc_now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("A timezone-aware datetime is required.")
    return current.astimezone(UTC)


def _default_payload() -> dict[str, Any]:
    return {"version": 1, "wallets": {}, "transactions": [], "processed": {}, "entitlements": {}}


class QCoinWalletService:
    """Internal Q Coin ledger with atomic writes and idempotent operations.

    This service does not collect money or claim to verify a payment. Credits are
    issued by the configured bot owner; payment-provider integration is separate.
    """

    def __init__(
        self,
        path: str | Path = DEFAULT_QCOIN_WALLET_FILE,
        *,
        settings_store: FeatureSettingsStore | None = None,
    ) -> None:
        self.path = Path(path)
        self.settings_store = settings_store or FeatureSettingsStore()

    def _settings(self) -> dict[str, Any]:
        try:
            values = self.settings_store.get("qcoin")
        except Exception as exc:
            raise QCoinError("Q Coin settings could not be read safely.") from exc
        if values.get("enabled") is not True:
            raise QCoinDisabledError("Q Coin is disabled in /feature_settings.")
        return values

    @staticmethod
    def _validate_payload(payload: Any) -> dict[str, Any]:
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("wallets"), dict)
            or not isinstance(payload.get("transactions"), list)
            or not isinstance(payload.get("processed"), dict)
        ):
            raise QCoinError("Q Coin wallet storage is invalid; existing data was not replaced.")
        for user_key, wallet in payload["wallets"].items():
            if (
                not isinstance(user_key, str)
                or not user_key.isascii()
                or not user_key.isdigit()
                or not isinstance(wallet, dict)
                or type(wallet.get("balance")) is not int
                or wallet["balance"] < 0
            ):
                raise QCoinError("Q Coin wallet record is invalid; existing data was not replaced.")
        if any(not isinstance(item, dict) for item in payload["transactions"]):
            raise QCoinError("Q Coin ledger is invalid; existing data was not replaced.")
        # Backward-compatible schema extension: old wallets gain an empty
        # entitlement map in memory and preserve all existing balances/ledger rows.
        entitlements = payload.setdefault("entitlements", {})
        if not isinstance(entitlements, dict):
            raise QCoinError("Q Coin entitlements are invalid; existing data was not replaced.")
        for user_key, entitlement in entitlements.items():
            if (
                not isinstance(user_key, str)
                or not user_key.isascii()
                or not user_key.isdigit()
                or not isinstance(entitlement, dict)
                or entitlement.get("product") != "button_pack_10"
                or not isinstance(entitlement.get("expires_at"), str)
            ):
                raise QCoinError(
                    "Q Coin entitlement record is invalid; existing data was not replaced."
                )
            try:
                expires = datetime.fromisoformat(entitlement["expires_at"])
            except ValueError as exc:
                raise QCoinError(
                    "Q Coin entitlement expiry is invalid; existing data was not replaced."
                ) from exc
            if expires.tzinfo is None or expires.utcoffset() is None:
                raise QCoinError("Q Coin entitlement expiry must include a timezone.")
        return payload

    def _read(self) -> dict[str, Any]:
        try:
            return self._validate_payload(read_json(self.path, _default_payload()))
        except FeatureStorageError as exc:
            raise QCoinError(
                "Could not read Q Coin wallet data; original data is preserved."
            ) from exc

    @staticmethod
    def _balance_in(payload: dict[str, Any], user_id: int) -> int:
        wallet = payload["wallets"].get(str(user_id), {})
        return int(wallet.get("balance", 0)) if isinstance(wallet, dict) else 0

    def balance(self, user_id: int) -> int:
        _positive_int(user_id, "Telegram user ID")
        return self._balance_in(self._read(), user_id)

    def history(self, user_id: int, *, limit: int | None = None) -> list[dict[str, Any]]:
        _positive_int(user_id, "Telegram user ID")
        try:
            settings = self.settings_store.get("qcoin")
        except Exception as exc:
            raise QCoinError("Q Coin settings could not be read safely.") from exc
        selected_limit = limit if limit is not None else int(settings.get("history_page_size", 10))
        if isinstance(selected_limit, bool) or not isinstance(selected_limit, int):
            raise ValueError("History limit must be an integer.")
        if not 1 <= selected_limit <= MAX_HISTORY_PAGE_SIZE:
            raise ValueError(f"History limit must be between 1 and {MAX_HISTORY_PAGE_SIZE}.")
        records = [
            json.loads(json.dumps(item, ensure_ascii=False))
            for item in self._read()["transactions"]
            if item.get("user_id") == user_id
        ]
        return list(reversed(records[-selected_limit:]))

    @staticmethod
    def _append_entry(
        payload: dict[str, Any],
        *,
        user_id: int,
        delta: int,
        kind: str,
        actor_id: int | None,
        reason: str,
        reference: str,
        now: datetime,
        counterparty_id: int | None = None,
    ) -> dict[str, Any]:
        previous = QCoinWalletService._balance_in(payload, user_id)
        updated = previous + delta
        if updated < 0:
            raise QCoinInsufficientFunds("Insufficient Q Coin balance.")
        payload["wallets"][str(user_id)] = {
            "balance": updated,
            "updated_at": now.isoformat(),
        }
        entry = {
            "id": uuid4().hex,
            "user_id": user_id,
            "type": kind,
            "amount": abs(delta),
            "delta": delta,
            "balance_after": updated,
            "actor_id": actor_id,
            "counterparty_id": counterparty_id,
            "reason": reason,
            "reference": reference,
            "created_at": now.isoformat(),
        }
        payload["transactions"].append(entry)
        return entry

    def _execute_idempotently(
        self,
        *,
        key: str,
        fingerprint: dict[str, Any],
        operation: Callable[[dict[str, Any]], Any],
    ) -> Any:
        result: dict[str, Any] = {}

        def apply(raw: Any) -> dict[str, Any]:
            payload = self._validate_payload(raw)
            processed = payload["processed"]
            previous = processed.get(key)
            if previous is not None:
                if not isinstance(previous, dict) or previous.get("fingerprint") != fingerprint:
                    raise QCoinIdempotencyConflict(
                        "Idempotency key was already used for a different operation."
                    )
                result["value"] = previous.get("result")
                return payload
            value = operation(payload)
            processed[key] = {
                "fingerprint": fingerprint,
                "result": value,
            }
            result["value"] = value
            return payload

        try:
            update_json(self.path, _default_payload(), apply)
        except FeatureStorageError as exc:
            raise QCoinError(
                "Could not safely update Q Coin data; existing data is preserved."
            ) from exc
        return json.loads(json.dumps(result.get("value"), ensure_ascii=False))

    def credit(
        self,
        user_id: int,
        amount: int,
        *,
        actor_id: int,
        reason: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        settings = self._settings()
        user = _positive_int(user_id, "Target user ID")
        actor = _positive_int(actor_id, "Owner ID")
        units = _positive_int(amount, "Q Coin amount")
        note = _reason(reason)
        key = _idempotency_key(idempotency_key)
        current = _utc_now(now)
        fingerprint = {
            "kind": "credit",
            "user_id": user,
            "amount": units,
            "actor_id": actor,
            "reason": note,
        }

        def operation(payload: dict[str, Any]) -> dict[str, Any]:
            if self._balance_in(payload, user) + units > int(settings["max_balance"]):
                raise QCoinLimitError(
                    "The target wallet would exceed the configured maximum balance."
                )
            return self._append_entry(
                payload, user_id=user, delta=units, kind="admin_credit", actor_id=actor,
                reason=note, reference=key, now=current,
            )

        return self._execute_idempotently(key=key, fingerprint=fingerprint, operation=operation)

    def debit(
        self,
        user_id: int,
        amount: int,
        *,
        actor_id: int,
        reason: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        self._settings()
        user = _positive_int(user_id, "Target user ID")
        actor = _positive_int(actor_id, "Owner ID")
        units = _positive_int(amount, "Q Coin amount")
        note = _reason(reason)
        key = _idempotency_key(idempotency_key)
        current = _utc_now(now)
        fingerprint = {
            "kind": "admin_debit",
            "user_id": user,
            "amount": units,
            "actor_id": actor,
            "reason": note,
        }

        def operation(payload: dict[str, Any]) -> dict[str, Any]:
            return self._append_entry(
                payload, user_id=user, delta=-units, kind="admin_debit", actor_id=actor,
                reason=note, reference=key, now=current,
            )

        return self._execute_idempotently(key=key, fingerprint=fingerprint, operation=operation)

    def spend(
        self,
        user_id: int,
        amount: int,
        *,
        reason: str,
        reference: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        self._settings()
        user = _positive_int(user_id, "Telegram user ID")
        units = _positive_int(amount, "Q Coin amount")
        note = _reason(reason)
        ref = _reason(reference)
        key = _idempotency_key(idempotency_key)
        current = _utc_now(now)
        fingerprint = {
            "kind": "spend",
            "user_id": user,
            "amount": units,
            "reason": note,
            "reference": ref,
        }

        def operation(payload: dict[str, Any]) -> dict[str, Any]:
            return self._append_entry(
                payload, user_id=user, delta=-units, kind="spend", actor_id=user,
                reason=note, reference=ref, now=current,
            )

        return self._execute_idempotently(key=key, fingerprint=fingerprint, operation=operation)

    def has_active_button_pack(
        self,
        user_id: int,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Return whether the user owns an unexpired 10-button Q Coin pack."""
        user = _positive_int(user_id, "Telegram user ID")
        current = _utc_now(now)
        record = self._read()["entitlements"].get(str(user))
        if not isinstance(record, dict):
            return False
        expiry = datetime.fromisoformat(record["expires_at"])
        return expiry.astimezone(UTC) > current

    def purchase_button_pack_10(
        self,
        user_id: int,
        *,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomically spend Q Coin and grant/extend a 10-button entitlement."""
        settings = self._settings()
        user = _positive_int(user_id, "Telegram user ID")
        if settings.get("button_pack_10_enabled") is not True:
            raise QCoinDisabledError("The 10-button Q Coin pack is not available.")
        price = _positive_int(settings.get("button_pack_10_price"), "10-button pack price")
        duration_days = _positive_int(
            settings.get("button_pack_10_duration_days"), "10-button pack duration"
        )
        if duration_days > 3650:
            raise QCoinLimitError("The 10-button pack duration exceeds the allowed limit.")
        key = _idempotency_key(idempotency_key)
        current = _utc_now(now)
        fingerprint = {
            "kind": "purchase_button_pack_10",
            "user_id": user,
            "price": price,
            "duration_days": duration_days,
        }

        def operation(payload: dict[str, Any]) -> dict[str, Any]:
            entitlements = payload["entitlements"]
            previous = entitlements.get(str(user))
            expiry_base = current
            if isinstance(previous, dict):
                previous_expiry = datetime.fromisoformat(previous["expires_at"])
                if previous_expiry.tzinfo is None or previous_expiry.utcoffset() is None:
                    raise QCoinError("Existing button pack expiry is invalid.")
                expiry_base = max(current, previous_expiry.astimezone(UTC))
            expires_at = expiry_base + timedelta(days=duration_days)
            entry = self._append_entry(
                payload,
                user_id=user,
                delta=-price,
                kind="purchase_button_pack_10",
                actor_id=user,
                reason=f"Q Coin 10-button pack ({duration_days} days)",
                reference=key,
                now=current,
            )
            purchase_id = str(entry["id"])
            entitlements[str(user)] = {
                "product": "button_pack_10",
                "expires_at": expires_at.isoformat(),
                "last_purchase_id": purchase_id,
                "updated_at": current.isoformat(),
            }
            return {
                "purchase_id": purchase_id,
                "price": price,
                "expires_at": expires_at.isoformat(),
                "balance_after": entry["balance_after"],
            }

        return self._execute_idempotently(
            key=key,
            fingerprint=fingerprint,
            operation=operation,
        )

    def transfer(
        self,
        sender_id: int,
        recipient_id: int,
        amount: int,
        *,
        idempotency_key: str,
        reason: str = "Q Coin transfer",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        settings = self._settings()
        if settings.get("transfer_enabled") is not True:
            raise QCoinDisabledError("Q Coin transfers are disabled in /feature_settings.")
        sender = _positive_int(sender_id, "Sender ID")
        recipient = _positive_int(recipient_id, "Recipient ID")
        if sender == recipient:
            raise ValueError("You cannot transfer Q Coin to yourself.")
        units = _positive_int(amount, "Q Coin amount")
        minimum = int(settings["minimum_transfer"])
        daily_limit = int(settings["daily_transfer_limit"])
        if units < minimum:
            raise QCoinLimitError(f"Minimum transfer is {minimum} Q Coin.")
        if daily_limit <= 0:
            raise QCoinDisabledError(
                "Set a positive daily_transfer_limit before enabling transfers."
            )
        note = _reason(reason)
        key = _idempotency_key(idempotency_key)
        current = _utc_now(now)
        fingerprint = {
            "kind": "transfer",
            "sender": sender,
            "recipient": recipient,
            "amount": units,
            "reason": note,
        }

        def operation(payload: dict[str, Any]) -> dict[str, Any]:
            today = current.date()
            daily_total = sum(
                int(item.get("amount", 0))
                for item in payload["transactions"]
                if item.get("user_id") == sender
                and item.get("type") == "transfer_out"
                and isinstance(item.get("created_at"), str)
                and item["created_at"][:10] == today.isoformat()
            )
            if daily_total + units > daily_limit:
                raise QCoinLimitError("Daily Q Coin transfer limit would be exceeded.")
            if self._balance_in(payload, sender) < units:
                raise QCoinInsufficientFunds("Insufficient Q Coin balance.")
            if self._balance_in(payload, recipient) + units > int(settings["max_balance"]):
                raise QCoinLimitError(
                    "Recipient wallet would exceed the configured maximum balance."
                )
            transfer_id = uuid4().hex
            outgoing = self._append_entry(
                payload, user_id=sender, delta=-units, kind="transfer_out", actor_id=sender,
                reason=note, reference=transfer_id, now=current, counterparty_id=recipient,
            )
            incoming = self._append_entry(
                payload, user_id=recipient, delta=units, kind="transfer_in", actor_id=sender,
                reason=note, reference=transfer_id, now=current, counterparty_id=sender,
            )
            return {"transfer_id": transfer_id, "outgoing": outgoing, "incoming": incoming}

        return self._execute_idempotently(key=key, fingerprint=fingerprint, operation=operation)

# QCOIN_BUTTON_PACK_STAGE10
