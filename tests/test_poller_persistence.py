import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, Message, Update

from bot.services.worker_poller import WorkerPoller


@pytest.mark.asyncio
async def test_poller_persists_offset_and_restores_it_after_restart(tmp_path):
    offset_path = tmp_path / "poller_offset.json"

    dispatcher = MagicMock()
    dispatcher.feed_update = AsyncMock()

    poller = WorkerPoller(
        bot=MagicMock(),
        dispatcher=dispatcher,
        relay_url="https://relay.example",
        relay_key="test-key",
        offset_path=offset_path,
    )

    update = Update(
        update_id=700,
        message=Message(
            message_id=1,
            date=datetime.now(UTC),
            chat=Chat(id=77, type="private"),
            text="hello",
        ),
    )

    processed = await poller._process_update_once(update)

    assert processed is True
    assert poller.offset == 701
    assert json.loads(offset_path.read_text(encoding="utf-8")) == {
        "offset": 701
    }

    restarted = WorkerPoller(
        bot=MagicMock(),
        dispatcher=MagicMock(),
        relay_url="https://relay.example",
        relay_key="test-key",
        offset_path=offset_path,
    )

    assert restarted.offset == 701


def test_poller_rejects_corrupted_offset_file(tmp_path):
    offset_path = tmp_path / "poller_offset.json"
    offset_path.write_text('{"offset": "invalid"}', encoding="utf-8")

    with pytest.raises(RuntimeError, match="invalid"):
        WorkerPoller(
            bot=MagicMock(),
            dispatcher=MagicMock(),
            relay_url="https://relay.example",
            relay_key="test-key",
            offset_path=offset_path,
        )


@pytest.mark.asyncio
async def test_bad_request_is_logged_and_offset_advances_instead_of_retrying(
    tmp_path, capsys
):
    offset_path = tmp_path / "poller_offset.json"
    dispatcher = MagicMock()
    dispatcher.feed_update = AsyncMock(
        side_effect=TelegramBadRequest(
            method=MagicMock(), message="message is not modified"
        )
    )
    poller = WorkerPoller(
        bot=MagicMock(),
        dispatcher=dispatcher,
        relay_url="https://relay.example",
        relay_key="test-key",
        offset_path=offset_path,
    )
    update = Update(
        update_id=900,
        message=Message(
            message_id=2,
            date=datetime.now(UTC),
            chat=Chat(id=77, type="private"),
            text="menu action",
        ),
    )

    processed = await poller._process_update_once(update)

    assert processed is True
    assert poller.offset == 901
    assert json.loads(offset_path.read_text(encoding="utf-8")) == {"offset": 901}
    output = capsys.readouterr().out
    assert "TelegramBadRequest" in output
    assert "message is not modified" in output
