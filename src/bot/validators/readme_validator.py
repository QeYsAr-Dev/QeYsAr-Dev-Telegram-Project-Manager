from urllib.parse import urlparse

from bot.validators.github_validator import is_valid_github_url


def is_valid_readme_url(value: str) -> bool:
    if not is_valid_github_url(value):
        return False

    parsed = urlparse(value)
    parts = [part for part in parsed.path.split("/") if part]

    if len(parts) < 5:
        return False

    if parts[2].lower() != "blob":
        return False

    filename = parts[-1].lower()

    return filename in {
        "readme",
        "readme.md",
        "readme.markdown",
        "readme.rst",
        "readme.txt",
    }
