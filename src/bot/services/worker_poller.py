from __future__ import annotations

import asyncio
import json
import os
import socket
from pathlib import Path
from typing import Any

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Update
from aiohttp import TCPConnector

ALLOWED_UPDATES = (
    "message",
    "callback_query",
    "channel_post",
    "inline_query",
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
)

LONG_POLL_TIMEOUT_SECONDS = 20
HTTP_TOTAL_TIMEOUT_SECONDS = 35
DEFAULT_OFFSET_FILE = Path("data/poller_offset.json")


class WorkerPoller:
    def __init__(
        self,
        bot: Bot,
        dispatcher: Dispatcher,
        relay_url: str,
        relay_key: str,
        offset_path: str | Path | None = None,
    ) -> None:
        self.bot = bot
        self.dispatcher = dispatcher
        self.relay_url = relay_url.rstrip("/")
        self.relay_key = relay_key
        self.offset_path = Path(offset_path) if offset_path is not None else None
        self.offset = self._load_offset()

    def _load_offset(self) -> int | None:
        if self.offset_path is None or not self.offset_path.exists():
            return None

        try:
            payload = json.loads(
                self.offset_path.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                "Poller offset storage is unreadable."
            ) from exc

        if (
            not isinstance(payload, dict)
            or type(payload.get("offset")) is not int
            or payload["offset"] < 0
        ):
            raise RuntimeError("Poller offset storage is invalid.")

        return payload["offset"]

    def _save_offset(self, value: int) -> None:
        if self.offset_path is None:
            return

        self.offset_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.offset_path.with_name(
            self.offset_path.name + ".tmp"
        )

        try:
            with temporary.open("w", encoding="utf-8") as handle:
                json.dump({"offset": value}, handle)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temporary, self.offset_path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise RuntimeError(
                "Unable to persist Telegram update offset."
            ) from exc

    @staticmethod
    def _is_start_update(update: Update) -> bool:
        message = update.message
        text = message.text if message is not None else None

        if not isinstance(text, str) or not text.strip():
            return False

        first_token = text.strip().split(maxsplit=1)[0]
        command = first_token.split("@", 1)[0]

        return command == "/start"

    def _advance_offset(self, update: Update) -> None:
        next_offset = update.update_id + 1
        self._save_offset(next_offset)
        self.offset = next_offset

    async def _process_update_once(self, update: Update) -> bool:
        try:
            await self.dispatcher.feed_update(
                self.bot,
                update,
            )
        except TelegramBadRequest as exc:
            # BadRequest is a permanent Telegram API rejection, not a transient
            # network failure. Retrying the same update would create an endless loop.
            print(
                "[QButtons] Update handler failed: "
                f"update_id={update.update_id} TelegramBadRequest: {exc}",
                flush=True,
            )
            self._advance_offset(update)
            return True
        except Exception as exc:
            print(
                "[QButtons] Update handler failed: "
                f"update_id={update.update_id} {type(exc).__name__}: {exc}",
                flush=True,
            )

            # A broken /start handler must not permanently block
            # every subsequent update in the Telegram queue.
            if not self._is_start_update(update):
                return False

        self._advance_offset(update)
        return True

    async def run(self) -> None:
        timeout = aiohttp.ClientTimeout(
            total=HTTP_TOTAL_TIMEOUT_SECONDS,
            connect=10,
            sock_read=30,
        )

        connector = TCPConnector(
            family=socket.AF_INET,
            limit=4,
            enable_cleanup_closed=True,
        )

        async with aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={
                "x-relay-key": self.relay_key,
            },
        ) as session:
            print("Q Buttons worker poller started.", flush=True)
            print(f"Relay: {self.relay_url}", flush=True)

            while True:
                params: dict[str, Any] = {
                    "limit": 100,
                    "timeout": LONG_POLL_TIMEOUT_SECONDS,
                    "allowed_updates": json.dumps(list(ALLOWED_UPDATES)),
                }

                if self.offset is not None:
                    params["offset"] = self.offset

                url = (
                    f"{self.relay_url}"
                    f"/bot{self.bot.token}/getUpdates"
                )

                retry_current_update = False

                try:
                    async with session.get(
                        url,
                        params=params,
                    ) as response:
                        response.raise_for_status()
                        payload = await response.json()

                    if not isinstance(payload, dict):
                        raise RuntimeError("Invalid relay response.")

                    if not payload.get("ok"):
                        raise RuntimeError(
                            str(payload.get("description", "Telegram API error."))
                        )

                    updates = payload.get("result", [])

                    if not isinstance(updates, list):
                        raise RuntimeError("Invalid Telegram update list.")

                    for raw_update in updates:
                        if not isinstance(raw_update, dict):
                            continue

                        update = Update.model_validate(
                            raw_update,
                            context={"bot": self.bot},
                        )

                        if not await self._process_update_once(update):
                            retry_current_update = True
                            break

                except (
                    TimeoutError,
                    aiohttp.ClientError,
                    RuntimeError,
                    ValueError,
                    OSError,
                ) as exc:
                    print(
                        "[QButtons] Poller error: "
                        f"{type(exc).__name__}",
                        flush=True,
                    )
                    await asyncio.sleep(2)
                    continue

                if retry_current_update:
                    await asyncio.sleep(2)
                else:
                    await asyncio.sleep(0.1)


async def run_poller(
    bot: Bot,
    dispatcher: Dispatcher,
    relay_url: str | None,
    relay_key: str | None,
) -> None:
    if not relay_url:
        raise ValueError("TELEGRAM_RELAY_URL is not configured.")

    if not relay_key:
        raise ValueError("TELEGRAM_RELAY_KEY is not configured.")

    # Remove a previous webhook without dropping queued updates.
    await bot.delete_webhook(drop_pending_updates=False)

    await WorkerPoller(
        bot=bot,
        dispatcher=dispatcher,
        relay_url=relay_url,
        relay_key=relay_key,
        offset_path=DEFAULT_OFFSET_FILE,
    ).run()

# TELEGRAM_MODES_STAGE08
