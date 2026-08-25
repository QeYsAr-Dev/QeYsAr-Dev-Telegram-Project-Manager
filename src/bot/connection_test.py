from __future__ import annotations

import asyncio

from bot.bot_factory import create_bot


async def test_bot_connection() -> None:
    bot = create_bot()

    try:
        me = await bot.get_me()
        print(f"Bot connected successfully: @{me.username}")
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(test_bot_connection())
