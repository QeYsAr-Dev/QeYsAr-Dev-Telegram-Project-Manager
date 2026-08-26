from __future__ import annotations

import asyncio
import socket
from typing import Any

import aiohttp
from aiohttp import TCPConnector
from aiogram import Bot, Dispatcher
from aiogram.types import Update


class WorkerPoller:
    def __init__(
        self,
        bot: Bot,
        dispatcher: Dispatcher,
        relay_url: str,
        relay_key: str,
    ) -> None:
        self.bot = bot
        self.dispatcher = dispatcher
        self.relay_url = relay_url.rstrip("/")
        self.relay_key = relay_key
        self.offset: int | None = None

    async def run(self) -> None:
        timeout = aiohttp.ClientTimeout(
            total=20,
            connect=10,
        )

        connector = TCPConnector(
            family=socket.AF_INET,
            limit=10,
            enable_cleanup_closed=True,
        )

        async with aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={
                "x-relay-key": self.relay_key,
            },
        ) as session:
            print("Worker poller started.", flush=True)
            print(
                f"Relay: {self.relay_url}",
                flush=True,
            )

            while True:
                params: dict[str, Any] = {
                    "limit": 100,
                    "timeout": 0,
                }

                if self.offset is not None:
                    params["offset"] = self.offset

                url = (
                    f"{self.relay_url}"
                    f"/bot{self.bot.token}/getUpdates"
                )

                try:
                    async with session.get(
                        url,
                        params=params,
                    ) as response:
                        response.raise_for_status()
                        payload = await response.json()

                    if not isinstance(payload, dict):
                        raise RuntimeError(
                            "Invalid relay response."
                        )

                    if not payload.get("ok"):
                        raise RuntimeError(
                            str(
                                payload.get(
                                    "description",
                                    "Telegram API error.",
                                )
                            )
                        )

                    updates = payload.get(
                        "result",
                        [],
                    )

                    if not isinstance(updates, list):
                        raise RuntimeError(
                            "Invalid update list."
                        )

                    if updates:
                        print(
                            f"Received {len(updates)} update(s).",
                            flush=True,
                        )

                    for raw_update in updates:
                        if not isinstance(
                            raw_update,
                            dict,
                        ):
                            continue

                        update = Update.model_validate(
                            raw_update,
                            context={"bot": self.bot},
                        )

                        print(
                            f"Processing update "
                            f"{update.update_id}",
                            flush=True,
                        )

                        await self.dispatcher.feed_update(
                            self.bot,
                            update,
                        )

                        self.offset = (
                            update.update_id + 1
                        )

                except (
                    aiohttp.ClientError,
                    asyncio.TimeoutError,
                    RuntimeError,
                    ValueError,
                ) as exc:
                    print(
                        f"Poller error: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
                    await asyncio.sleep(2)

                await asyncio.sleep(0.1)


async def run_poller(
    bot: Bot,
    dispatcher: Dispatcher,
    relay_url: str | None,
    relay_key: str | None,
) -> None:
    if not relay_url:
        raise ValueError(
            "TELEGRAM_RELAY_URL is not configured."
        )

    if not relay_key:
        raise ValueError(
            "TELEGRAM_RELAY_KEY is not configured."
        )

    await WorkerPoller(
        bot=bot,
        dispatcher=dispatcher,
        relay_url=relay_url,
        relay_key=relay_key,
    ).run()
