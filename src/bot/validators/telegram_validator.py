from urllib.parse import urlparse


class TelegramPostReferenceError(ValueError):
    """Raised when a Telegram post URL is invalid."""


def is_valid_http_url(value: str) -> bool:
    if not isinstance(value, str):
        return False

    value = value.strip()

    if not value:
        return False

    parsed = urlparse(value)

    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_valid_telegram_post_url(value: str) -> bool:
    if not is_valid_http_url(value):
        return False

    parsed = urlparse(value)

    if parsed.netloc.lower() not in {
        "t.me",
        "www.t.me",
        "telegram.me",
        "www.telegram.me",
    }:
        return False

    parts = [part for part in parsed.path.split("/") if part]

    if len(parts) < 2:
        return False

    if parts[0].lower() == "c":
        if len(parts) != 3:
            return False

        return parts[1].isdigit() and parts[2].isdigit()

    if parts[0].startswith("+") or parts[0].lower() == "joinchat":
        return False

    return parts[1].isdigit()


def extract_telegram_post_info(value: str) -> tuple[str, int]:
    if not is_valid_telegram_post_url(value):
        raise TelegramPostReferenceError("Invalid Telegram post URL.")

    parsed = urlparse(value.strip())
    parts = [part for part in parsed.path.split("/") if part]

    if parts[0].lower() == "c":
        return parts[1], int(parts[2])

    return parts[0], int(parts[1])


def parse_telegram_post_url(value: str) -> tuple[str, int]:
    return extract_telegram_post_info(value)
