from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.types import InputMediaPhoto, InputMediaVideo

from bot.services.rich_html_media import (
    MAX_RICH_HTML_ATTACHMENTS,
    extract_rich_html_media,
    send_rich_html_media,
)


def test_extracts_largest_photo_file_id_and_caption() -> None:
    message = SimpleNamespace(
        photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="large")],
        caption="Photo caption",
        has_media_spoiler=True,
    )

    assert extract_rich_html_media(message) == {
        "kind": "photo",
        "file_id": "large",
        "caption": "Photo caption",
        "has_spoiler": True,
    }


@pytest.mark.parametrize(
    ("field", "kind"),
    [
        ("video", "video"),
        ("animation", "animation"),
        ("audio", "audio"),
        ("voice", "voice"),
        ("document", "document"),
    ],
)
def test_extracts_supported_non_photo_media(field: str, kind: str) -> None:
    item = SimpleNamespace(file_id=f"{kind}-id")
    message = SimpleNamespace(**{field: item}, caption=None)

    expected = {"kind": kind, "file_id": f"{kind}-id"}
    if kind in {"video", "animation"}:
        expected["has_spoiler"] = False
    assert extract_rich_html_media(message) == expected


def test_unsupported_message_has_no_media() -> None:
    assert extract_rich_html_media(SimpleNamespace(text="just text")) is None


@pytest.mark.asyncio
async def test_sends_supported_media_with_file_ids_and_spoiler() -> None:
    class FakeBot:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        async def send_photo(self, **kwargs: object) -> object:
            self.calls.append(("photo", kwargs))
            return SimpleNamespace(message_id=10)

        async def send_document(self, **kwargs: object) -> object:
            self.calls.append(("document", kwargs))
            return SimpleNamespace(message_id=11)

    bot = FakeBot()
    sent = await send_rich_html_media(
        bot,
        -100123,
        [
            {"kind": "photo", "file_id": "photo-id", "has_spoiler": True},
            {"kind": "document", "file_id": "document-id", "caption": "Appendix"},
        ],
    )

    assert sent.message_id == 10
    assert bot.calls == [
        ("photo", {"chat_id": -100123, "photo": "photo-id", "has_spoiler": True}),
        (
            "document",
            {"chat_id": -100123, "document": "document-id", "caption": "Appendix"},
        ),
    ]


@pytest.mark.asyncio
async def test_rejects_more_than_ten_attachments() -> None:
    attachments = [{"kind": "photo", "file_id": f"id-{index}"} for index in range(11)]

    with pytest.raises(ValueError, match=str(MAX_RICH_HTML_ATTACHMENTS)):
        await send_rich_html_media(SimpleNamespace(), -100123, attachments)



@pytest.mark.asyncio
async def test_media_sender_can_return_every_sent_message_for_post_management() -> None:
    class FakeBot:
        def __init__(self) -> None:
            self.next_id = 30

        async def send_photo(self, **kwargs: object) -> object:
            self.next_id += 1
            return SimpleNamespace(message_id=self.next_id)

        async def send_document(self, **kwargs: object) -> object:
            self.next_id += 1
            return SimpleNamespace(message_id=self.next_id)

    sent = await send_rich_html_media(
        FakeBot(),
        -100123,
        [
            {"kind": "photo", "file_id": "photo-id"},
            {"kind": "document", "file_id": "document-id"},
        ],
        return_all=True,
    )

    assert [item.message_id for item in sent] == [31, 32]

# FEATURE24_PART3_ALBUM_INTEGRATION_TESTS



@pytest.mark.asyncio
async def test_photo_video_album_preserves_order_and_returns_all_messages():
    class FakeBot:
        def __init__(self):
            self.calls = []

        async def send_media_group(self, **kwargs):
            self.calls.append(("album", kwargs))
            return [
                SimpleNamespace(message_id=101),
                SimpleNamespace(message_id=102),
            ]

        async def send_document(self, **kwargs):
            self.calls.append(("document", kwargs))
            return SimpleNamespace(message_id=103)

    bot = FakeBot()

    sent = await send_rich_html_media(
        bot,
        -100123,
        [
            {"kind": "photo", "file_id": "photo-1", "caption": "First"},
            {
                "kind": "video",
                "file_id": "video-1",
                "caption": "Second",
                "has_spoiler": True,
            },
            {"kind": "document", "file_id": "document-1"},
        ],
        return_all=True,
    )

    assert [item.message_id for item in sent] == [101, 102, 103]
    assert len(bot.calls) == 2

    album = bot.calls[0][1]["media"]

    assert len(album) == 2
    assert isinstance(album[0], InputMediaPhoto)
    assert isinstance(album[1], InputMediaVideo)

    assert album[0].media == "photo-1"
    assert album[0].caption == "First"
    assert album[1].media == "video-1"
    assert album[1].caption == "Second"
    assert album[1].has_spoiler is True

    assert bot.calls[1][0] == "document"
    assert bot.calls[1][1]["document"] == "document-1"


@pytest.mark.asyncio
async def test_media_after_document_starts_a_separate_album():
    class FakeBot:
        def __init__(self):
            self.calls = []
            self.next_id = 200

        async def send_media_group(self, **kwargs):
            self.calls.append(("album", kwargs))
            self.next_id += 1
            first = SimpleNamespace(message_id=self.next_id)
            self.next_id += 1
            second = SimpleNamespace(message_id=self.next_id)
            return [first, second]

        async def send_document(self, **kwargs):
            self.calls.append(("document", kwargs))
            self.next_id += 1
            return SimpleNamespace(message_id=self.next_id)

    bot = FakeBot()

    sent = await send_rich_html_media(
        bot,
        -100123,
        [
            {"kind": "photo", "file_id": "photo-1"},
            {"kind": "photo", "file_id": "photo-2"},
            {"kind": "document", "file_id": "document-1"},
            {"kind": "video", "file_id": "video-1"},
            {"kind": "video", "file_id": "video-2"},
        ],
        return_all=True,
    )

    assert [item.message_id for item in sent] == [
        201, 202, 203, 204, 205
    ]

    assert [call[0] for call in bot.calls] == [
        "album",
        "document",
        "album",
    ]

    first_album = bot.calls[0][1]["media"]
    second_album = bot.calls[2][1]["media"]

    assert [item.media for item in first_album] == [
        "photo-1",
        "photo-2",
    ]

    assert [item.media for item in second_album] == [
        "video-1",
        "video-2",
    ]


@pytest.mark.asyncio
async def test_single_photo_is_sent_individually():
    class FakeBot:
        def __init__(self):
            self.calls = []

        async def send_photo(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(message_id=301)

        async def send_media_group(self, **kwargs):
            raise AssertionError("A single photo must not create an album.")

    bot = FakeBot()

    sent = await send_rich_html_media(
        bot,
        -100123,
        [{"kind": "photo", "file_id": "photo-single"}],
        return_all=True,
    )

    assert len(sent) == 1
    assert sent[0].message_id == 301
    assert bot.calls == [
        {
            "chat_id": -100123,
            "photo": "photo-single",
            "has_spoiler": False,
        }
    ]


@pytest.mark.asyncio
async def test_album_sender_rejects_invalid_group_response():
    class FakeBot:
        async def send_media_group(self, **kwargs):
            return None

    with pytest.raises(
        ValueError,
        match="invalid media group response",
    ):
        await send_rich_html_media(
            FakeBot(),
            -100123,
            [
                {"kind": "photo", "file_id": "photo-1"},
                {"kind": "video", "file_id": "video-1"},
            ],
            return_all=True,
        )
