from __future__ import annotations

import pytest

from bot.handlers.channel_management import _parse_channel_reference


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("@public_channel", "@public_channel"),
        ("public_channel", "@public_channel"),
        ("https://t.me/public_channel/123", "@public_channel"),
        ("t.me/public_channel", "@public_channel"),
        ("https://t.me/c/123456/10", -100123456),
        ("-100123456", -100123456),
    ],
)
def test_parse_channel_reference(value, expected):
    assert _parse_channel_reference(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "https://example.com/channel",
        "https://t.me/+privateInvite",
        "https://t.me/joinchat/inviteToken",
        "https://t.me/ab",
        "123456",
        "@ab",
    ],
)
def test_parse_channel_reference_rejects_unsupported_inputs(value):
    with pytest.raises(ValueError):
        _parse_channel_reference(value)
