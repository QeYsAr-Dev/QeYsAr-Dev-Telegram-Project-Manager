from __future__ import annotations

import socket

from aiohttp import ClientSession, TCPConnector
from aiohttp.hdrs import USER_AGENT
from aiohttp.http import SERVER_SOFTWARE
from aiogram.__meta__ import __version__
from aiogram.client.session.aiohttp import AiohttpSession


class RelayAiohttpSession(AiohttpSession):
    def __init__(
        self,
        relay_key: str,
        **kwargs,
    ) -> None:
        self._relay_key = relay_key
        super().__init__(**kwargs)

        self._connector_init["family"] = socket.AF_INET

    async def create_session(self) -> ClientSession:
        if self._should_reset_connector:
            await self.close()

        if self._session is None or self._session.closed:
            self._session = ClientSession(
                connector=self._connector_type(
                    **self._connector_init
                ),
                headers={
                    USER_AGENT: (
                        f"{SERVER_SOFTWARE} "
                        f"aiogram/{__version__}"
                    ),
                    "x-relay-key": self._relay_key,
                },
            )
            self._should_reset_connector = False

        return self._session
