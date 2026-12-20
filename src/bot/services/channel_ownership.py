from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

from bot.services.qdiamond_tiers import QDiamondTierService, is_owner

DEFAULT_CHANNEL_OWNERSHIP_FILE = Path("data/channel_ownership.json")
_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class ChannelOwnershipError(RuntimeError):
    """Base error for channel ownership and access checks."""


class ChannelNotRegisteredError(ChannelOwnershipError):
    pass


class ChannelAccessDenied(ChannelOwnershipError):
    pass


class ChannelLimitReached(ChannelAccessDenied):
    """Raised when a user attempts to register more channels than their tier allows."""


class ChannelOwnershipStore:
    """Persistent per-channel owner and explicitly approved administrator list."""

    def __init__(self, path: str | Path = DEFAULT_CHANNEL_OWNERSHIP_FILE) -> None:
        self.path = Path(path)
        key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(key, RLock())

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
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "channels": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ChannelOwnershipError("Unable to read channel ownership storage.") from exc
        if (
            not isinstance(payload, dict)
            or payload.get("version") != 1
            or not isinstance(payload.get("channels"), dict)
        ):
            raise ChannelOwnershipError("Invalid channel ownership storage format.")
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
            raise ChannelOwnershipError("Unable to write channel ownership storage.") from exc

    @staticmethod
    def _key(chat_id: int | str) -> str:
        value = str(chat_id).strip()
        if not value or len(value) > 128:
            raise ValueError("Invalid channel ID.")
        return value

    def get(self, chat_id: int | str) -> dict[str, Any] | None:
        with self._locked():
            record = self._read()["channels"].get(self._key(chat_id))
            return json.loads(json.dumps(record)) if isinstance(record, dict) else None

    def register_creator(
        self,
        *,
        chat_id: int,
        owner_user_id: int,
        title: str,
        username: str | None = None,
        max_channels: int | None = None,
    ) -> dict[str, Any]:
        if chat_id >= 0 or owner_user_id <= 0:
            raise ValueError("Invalid channel or owner ID.")
        if max_channels is not None and (
            isinstance(max_channels, bool)
            or not isinstance(max_channels, int)
            or max_channels < 0
        ):
            raise ValueError("Invalid maximum channel count.")
        now = datetime.now(UTC).isoformat()
        key = self._key(chat_id)
        with self._locked():
            payload = self._read()
            existing = payload["channels"].get(key)
            if existing is not None:
                if not isinstance(existing, dict):
                    raise ChannelOwnershipError("Invalid stored channel record.")
                if existing.get("owner_user_id") != owner_user_id:
                    raise ChannelOwnershipError("Channel already has a registered owner.")
                existing["title"] = title[:255]
                existing["username"] = username
                existing["updated_at"] = now
                self._write(payload)
                return json.loads(json.dumps(existing))
            if max_channels is not None:
                current_count = sum(
                    1
                    for item in payload["channels"].values()
                    if isinstance(item, dict) and item.get("owner_user_id") == owner_user_id
                )
                if current_count >= max_channels:
                    raise ChannelLimitReached(
                        f"Your Q Diamond plan allows {max_channels} registered channel(s). "
                        "Upgrade your plan or remove a channel from Q Diamond > My Channels."
                    )
            record = {
                "chat_id": chat_id,
                "title": title[:255],
                "username": username,
                "owner_user_id": owner_user_id,
                "manager_user_ids": [],
                "created_at": now,
                "updated_at": now,
            }
            payload["channels"][key] = record
            self._write(payload)
            return json.loads(json.dumps(record))

    def transfer_to_creator(
        self,
        *,
        chat_id: int,
        new_owner_user_id: int,
        title: str,
        username: str | None = None,
        max_channels: int | None = None,
    ) -> dict[str, Any]:
        """A newly verified Telegram creator takes ownership; old managers are revoked."""
        if chat_id >= 0 or new_owner_user_id <= 0:
            raise ValueError("Invalid channel or owner ID.")
        if max_channels is not None and (
            isinstance(max_channels, bool)
            or not isinstance(max_channels, int)
            or max_channels < 0
        ):
            raise ValueError("Invalid maximum channel count.")
        now = datetime.now(UTC).isoformat()
        with self._locked():
            payload = self._read()
            key = self._key(chat_id)
            old = payload["channels"].get(key)
            if max_channels is not None:
                current_count = sum(
                    1
                    for item in payload["channels"].values()
                    if isinstance(item, dict) and item.get("owner_user_id") == new_owner_user_id
                )
                if current_count >= max_channels:
                    raise ChannelLimitReached(
                        f"Your Q Diamond plan allows {max_channels} registered channel(s). "
                        "Upgrade your plan or remove a channel from Q Diamond > My Channels."
                    )
            record = {
                "chat_id": chat_id,
                "title": title[:255],
                "username": username,
                "owner_user_id": new_owner_user_id,
                "manager_user_ids": [],
                "created_at": old.get("created_at", now) if isinstance(old, dict) else now,
                "updated_at": now,
            }
            payload["channels"][key] = record
            self._write(payload)
            return json.loads(json.dumps(record))

    def add_manager(self, chat_id: int, owner_user_id: int, manager_user_id: int) -> None:
        if (
            isinstance(owner_user_id, bool)
            or not isinstance(owner_user_id, int)
            or owner_user_id <= 0
            or isinstance(manager_user_id, bool)
            or not isinstance(manager_user_id, int)
            or manager_user_id <= 0
            or manager_user_id == owner_user_id
        ):
            raise ValueError("Invalid manager user ID.")
        with self._locked():
            payload = self._read()
            record = payload["channels"].get(self._key(chat_id))
            if not isinstance(record, dict) or record.get("owner_user_id") != owner_user_id:
                raise ChannelAccessDenied("Only the registered owner can add managers.")
            managers = record.setdefault("manager_user_ids", [])
            if not isinstance(managers, list):
                raise ChannelOwnershipError("Invalid manager list.")
            if manager_user_id not in managers:
                managers.append(manager_user_id)
            record["updated_at"] = datetime.now(UTC).isoformat()
            self._write(payload)

    def remove_channel(self, chat_id: int, owner_user_id: int) -> None:
        """Unregister exactly one channel, only when requested by its stored owner."""
        if (
            isinstance(owner_user_id, bool)
            or not isinstance(owner_user_id, int)
            or owner_user_id <= 0
            or isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or chat_id >= 0
        ):
            raise ValueError("Invalid channel or owner ID.")
        with self._locked():
            payload = self._read()
            key = self._key(chat_id)
            record = payload["channels"].get(key)
            if not isinstance(record, dict):
                raise ChannelNotRegisteredError("Channel is not registered.")
            if record.get("owner_user_id") != owner_user_id:
                raise ChannelAccessDenied("Only the registered channel owner can remove it.")
            del payload["channels"][key]
            self._write(payload)

    def remove_manager(self, chat_id: int, owner_user_id: int, manager_user_id: int) -> None:
        if (
            isinstance(owner_user_id, bool)
            or not isinstance(owner_user_id, int)
            or owner_user_id <= 0
            or isinstance(manager_user_id, bool)
            or not isinstance(manager_user_id, int)
            or manager_user_id <= 0
        ):
            raise ValueError("Invalid manager user ID.")
        with self._locked():
            payload = self._read()
            record = payload["channels"].get(self._key(chat_id))
            if not isinstance(record, dict) or record.get("owner_user_id") != owner_user_id:
                raise ChannelAccessDenied("Only the registered owner can remove managers.")
            managers = record.get("manager_user_ids", [])
            if not isinstance(managers, list):
                raise ChannelOwnershipError("Invalid manager list.")
            record["manager_user_ids"] = [item for item in managers if item != manager_user_id]
            record["updated_at"] = datetime.now(UTC).isoformat()
            self._write(payload)

    def is_authorized(self, chat_id: int | str, user_id: int) -> bool:
        record = self.get(chat_id)
        if not record:
            return False
        managers = record.get("manager_user_ids", [])
        return user_id == record.get("owner_user_id") or (
            isinstance(managers, list) and user_id in managers
        )

    def list_for_owner(self, owner_user_id: int) -> list[dict[str, Any]]:
        with self._locked():
            channels = self._read()["channels"].values()
            result = [
                json.loads(json.dumps(item))
                for item in channels
                if isinstance(item, dict) and item.get("owner_user_id") == owner_user_id
            ]
        return sorted(result, key=lambda item: str(item.get("title", "")).casefold())

    def list_for_user(self, user_id: int) -> list[dict[str, Any]]:
        with self._locked():
            channels = self._read()["channels"].values()
            result = [
                json.loads(json.dumps(item))
                for item in channels
                if isinstance(item, dict)
                and (
                    is_owner(user_id)
                    or item.get("owner_user_id") == user_id
                    or (
                        isinstance(item.get("manager_user_ids"), list)
                        and user_id in item.get("manager_user_ids", [])
                    )
                )
            ]
        return sorted(result, key=lambda item: str(item.get("title", "")).casefold())

    def remove_user(self, user_id: int) -> list[int]:
        """Remove a user's personal channel grants; return channels they owned."""
        owned: list[int] = []
        with self._locked():
            payload = self._read()
            changed = False
            for key, record in list(payload["channels"].items()):
                if not isinstance(record, dict):
                    continue
                if record.get("owner_user_id") == user_id:
                    with suppress(TypeError, ValueError):
                        owned.append(int(record.get("chat_id", key)))
                    del payload["channels"][key]
                    changed = True
                    continue
                managers = record.get("manager_user_ids", [])
                if isinstance(managers, list) and user_id in managers:
                    record["manager_user_ids"] = [item for item in managers if item != user_id]
                    record["updated_at"] = datetime.now(UTC).isoformat()
                    changed = True
            if changed:
                self._write(payload)
        return owned


class ChannelAccessService:
    """Per-operation live Telegram checks for bot, creator and approved admins."""

    def __init__(
        self,
        store: ChannelOwnershipStore | None = None,
        tiers: QDiamondTierService | None = None,
    ) -> None:
        self.store = store or ChannelOwnershipStore()
        self.tiers = tiers or QDiamondTierService()

    @staticmethod
    def _status(member: Any) -> str:
        status = getattr(member, "status", "")
        return str(getattr(status, "value", status))

    async def verify_and_authorize(
        self,
        bot: Any,
        chat_id: int,
        user_id: int,
        *,
        allow_registration: bool = False,
    ) -> dict[str, Any]:
        try:
            chat = await bot.get_chat(chat_id=chat_id)
            if getattr(chat.type, "value", chat.type) != "channel":
                raise ChannelAccessDenied("The target is not a Telegram channel.")
            bot_info = await bot.get_me()
            bot_member = await bot.get_chat_member(chat_id=chat_id, user_id=bot_info.id)
            bot_status = self._status(bot_member)
            bot_can_edit = bot_status == "creator" or (
                bot_status == "administrator"
                and bool(getattr(bot_member, "can_edit_messages", False))
            )
            if not bot_can_edit:
                raise ChannelAccessDenied(
                    "The bot must be an administrator allowed to edit channel posts."
                )
            member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
        except ChannelAccessDenied:
            raise
        except Exception as exc:
            raise ChannelAccessDenied("Telegram could not verify channel permissions.") from exc

        status = self._status(member)
        title = str(getattr(chat, "title", "") or chat_id)
        username = getattr(chat, "username", None)
        record = self.store.get(chat_id)

        if status == "creator":
            if record is None:
                if not allow_registration:
                    raise ChannelAccessDenied(
                        "Register this channel first from Q Diamond > My Channels."
                    )
                return self.store.register_creator(
                    chat_id=chat_id,
                    owner_user_id=user_id,
                    title=title,
                    username=username,
                    max_channels=self.tiers.get_limit(user_id, "channels"),
                )
            if record.get("owner_user_id") != user_id:
                if not allow_registration:
                    raise ChannelAccessDenied(
                        "Transfer this channel registration from Q Diamond > My Channels."
                    )
                return self.store.transfer_to_creator(
                    chat_id=chat_id,
                    new_owner_user_id=user_id,
                    title=title,
                    username=username,
                    max_channels=self.tiers.get_limit(user_id, "channels"),
                )
            return record

        if not isinstance(record, dict):
            raise ChannelAccessDenied(
                "Only the channel creator can register this channel in Q BUTTON."
            )

        registered_owner_id = record.get("owner_user_id")
        if not isinstance(registered_owner_id, int) or registered_owner_id <= 0:
            raise ChannelAccessDenied("Stored channel owner data is invalid.")
        if user_id == registered_owner_id:
            raise ChannelAccessDenied(
                "The registered owner is no longer the Telegram channel creator."
            )

        # A manager grant is valid only while the registered owner is still
        # the Telegram creator. If ownership was transferred, former managers
        # are denied until the new creator registers and takes over.
        try:
            registered_owner = await bot.get_chat_member(
                chat_id=chat_id,
                user_id=registered_owner_id,
            )
        except Exception as exc:
            raise ChannelAccessDenied(
                "The registered channel owner could not be verified."
            ) from exc
        if self._status(registered_owner) != "creator":
            raise ChannelAccessDenied(
                "Channel ownership changed. The new Telegram creator must "
                "register the channel again."
            )

        # The Q BUTTON platform owner may manage HTML posts only when Telegram
        # confirms both live edit and posting rights for this channel.
        if is_owner(user_id):
            if (
                status == "administrator"
                and bool(getattr(member, "can_edit_messages", False))
                and bool(getattr(member, "can_post_messages", False))
            ):
                return record
            raise ChannelAccessDenied(
                "The Q BUTTON owner must be a channel administrator with "
                "can_edit_messages and can_post_messages permissions."
            )

        managers = record.get("manager_user_ids", [])
        if not isinstance(managers, list):
            raise ChannelAccessDenied("Stored channel manager data is invalid.")
        if user_id not in managers:
            raise ChannelAccessDenied("You are not an approved Q BUTTON manager for this channel.")

        if status != "administrator" or not bool(getattr(member, "can_edit_messages", False)):
            self.store.remove_manager(chat_id, registered_owner_id, user_id)
            raise ChannelAccessDenied(
                "Your Telegram channel administrator permission is no longer valid."
            )
        return record

    async def verify_can_post(self, bot: Any, chat_id: int, user_id: int) -> dict[str, Any]:
        "Authorize a creator/approved manager and verify live channel-post rights."
        try:
            chat = await bot.get_chat(chat_id=chat_id)
            if getattr(chat.type, "value", chat.type) != "channel":
                raise ChannelAccessDenied("The target is not a Telegram channel.")

            bot_info = await bot.get_me()
            bot_member = await bot.get_chat_member(chat_id=chat_id, user_id=bot_info.id)
            bot_status = self._status(bot_member)
            bot_can_post = bot_status == "creator" or (
                bot_status == "administrator"
                and bool(getattr(bot_member, "can_post_messages", False))
            )
            if not bot_can_post:
                raise ChannelAccessDenied(
                    "The bot must be an administrator with can_post_messages permission."
                )

            member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
        except ChannelAccessDenied:
            raise
        except Exception as exc:
            raise ChannelAccessDenied(
                "Telegram could not verify channel posting permissions."
            ) from exc

        status = self._status(member)
        record = self.store.get(chat_id)

        if status == "creator":
            if record is None:
                raise ChannelAccessDenied(
                    "Register this channel first from Q Diamond > My Channels."
                )
            if record.get("owner_user_id") != user_id:
                raise ChannelAccessDenied(
                    "Transfer this channel registration from Q Diamond > My Channels."
                )
            return record

        if not isinstance(record, dict):
            raise ChannelAccessDenied(
                "Only the current Telegram channel creator can register this channel in Q BUTTON."
            )

        owner_user_id = record.get("owner_user_id")
        if (
            not isinstance(owner_user_id, int)
            or isinstance(owner_user_id, bool)
            or owner_user_id <= 0
        ):
            raise ChannelAccessDenied("Stored channel owner data is invalid.")
        if user_id == owner_user_id:
            raise ChannelAccessDenied(
                "The registered owner is no longer the Telegram channel creator."
            )

        try:
            owner_member = await bot.get_chat_member(
                chat_id=chat_id,
                user_id=owner_user_id,
            )
        except Exception as exc:
            raise ChannelAccessDenied(
                "The registered channel owner could not be verified."
            ) from exc
        if self._status(owner_member) != "creator":
            raise ChannelAccessDenied(
                "Channel ownership changed. The new Telegram creator must "
                "register the channel again."
            )

        # The configured Q BUTTON owner can publish to registered channels,
        # but only with live Telegram channel-admin posting permission.
        if is_owner(user_id):
            if status == "administrator" and bool(
                getattr(member, "can_post_messages", False)
            ):
                return record
            raise ChannelAccessDenied(
                "The Q BUTTON owner must be a channel administrator with "
                "can_post_messages permission."
            )

        managers = record.get("manager_user_ids", [])
        if not isinstance(managers, list) or user_id not in managers:
            raise ChannelAccessDenied("You are not an approved Q BUTTON manager for this channel.")
        if status != "administrator" or not bool(getattr(member, "can_post_messages", False)):
            raise ChannelAccessDenied(
                "You must be an approved channel administrator with can_post_messages permission."
            )
        return record

    async def verify_manager_candidate(
        self,
        bot: Any,
        chat_id: int,
        owner_user_id: int,
        manager_user_id: int,
    ) -> None:
        if (
            isinstance(owner_user_id, bool)
            or not isinstance(owner_user_id, int)
            or owner_user_id <= 0
            or isinstance(manager_user_id, bool)
            or not isinstance(manager_user_id, int)
            or manager_user_id <= 0
            or manager_user_id == owner_user_id
        ):
            raise ChannelAccessDenied("The selected manager ID is invalid.")
        try:
            owner = await bot.get_chat_member(chat_id=chat_id, user_id=owner_user_id)
            candidate = await bot.get_chat_member(chat_id=chat_id, user_id=manager_user_id)
            bot_info = await bot.get_me()
        except Exception as exc:
            raise ChannelAccessDenied("Telegram could not verify the owner or manager.") from exc
        if manager_user_id == getattr(bot_info, "id", None):
            raise ChannelAccessDenied("The bot account cannot be added as a Q BUTTON manager.")
        if self._status(owner) != "creator":
            raise ChannelAccessDenied(
                "Only the current Telegram channel creator can manage Q BUTTON access."
            )
        if self._status(candidate) != "administrator" or not bool(
            getattr(candidate, "can_edit_messages", False)
        ):
            raise ChannelAccessDenied(
                "The selected user must be a channel administrator with message-edit permission."
            )
