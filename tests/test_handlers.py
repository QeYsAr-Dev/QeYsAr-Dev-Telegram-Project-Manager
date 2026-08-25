from bot.handlers.errors import normalize_confirmation


def test_confirmation_normalization() -> None:
    assert normalize_confirmation("  تأیید  ") == "تأیید"
    assert normalize_confirmation(" CONFIRM ") == "confirm"
    assert normalize_confirmation("تایید   است") == "تایید است"
