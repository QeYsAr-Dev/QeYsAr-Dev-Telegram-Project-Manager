from urllib.parse import urlparse

from bot.validators.telegram_validator import is_valid_http_url


def is_valid_github_url(value: str) -> bool:
    if not is_valid_http_url(value):
        return False

    parsed = urlparse(value)

    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        return False

    parts = [part for part in parsed.path.split("/") if part]

    return len(parts) >= 2 and all(part not in {".", ".."} for part in parts[:2])


def extract_github_repository(value: str) -> tuple[str, str]:
    if not is_valid_github_url(value):
        raise ValueError("Invalid GitHub repository URL.")

    parsed = urlparse(value)
    parts = [part for part in parsed.path.split("/") if part]

    return parts[0], parts[1]
