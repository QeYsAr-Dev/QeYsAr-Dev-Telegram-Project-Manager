from bot.validators.github_validator import (
    extract_github_repository,
    is_valid_github_url,
)
from bot.validators.readme_validator import is_valid_readme_url
from bot.validators.telegram_validator import (
    extract_telegram_post_info,
    is_valid_telegram_post_url,
)


def test_valid_telegram_post_url() -> None:
    url = "https://t.me/qeysar_dev/123"

    assert is_valid_telegram_post_url(url)
    assert extract_telegram_post_info(url) == ("qeysar_dev", 123)


def test_invalid_telegram_post_urls() -> None:
    invalid_urls = [
        "",
        "not-a-url",
        "https://google.com/test/123",
        "https://t.me/qeysar_dev",
        "https://t.me/qeysar_dev/not-a-number",
        "https://t.me/+123456/123",
    ]

    for url in invalid_urls:
        assert not is_valid_telegram_post_url(url)


def test_valid_github_repository_url() -> None:
    url = "https://github.com/QeYsAr-Dev/Professional-Summarizer"

    assert is_valid_github_url(url)
    assert extract_github_repository(url) == (
        "QeYsAr-Dev",
        "Professional-Summarizer",
    )


def test_invalid_github_urls() -> None:
    invalid_urls = [
        "",
        "not-a-url",
        "https://google.com/QeYsAr-Dev/Test",
        "https://github.com/",
        "https://github.com/QeYsAr-Dev",
    ]

    for url in invalid_urls:
        assert not is_valid_github_url(url)


def test_valid_readme_urls() -> None:
    valid_urls = [
        "https://github.com/QeYsAr-Dev/Professional-Summarizer/blob/main/README.md",
        "https://github.com/QeYsAr-Dev/Professional-Summarizer/blob/main/README.md/",
    ]

    for url in valid_urls:
        assert is_valid_readme_url(url)


def test_invalid_readme_urls() -> None:
    invalid_urls = [
        "https://github.com/QeYsAr-Dev/Professional-Summarizer",
        "https://github.com/QeYsAr-Dev/Professional-Summarizer/issues",
        "https://github.com/QeYsAr-Dev/Professional-Summarizer/blob/main/main.py",
        "https://gitlab.com/QeYsAr-Dev/Professional-Summarizer/blob/main/README.md",
    ]

    for url in invalid_urls:
        assert not is_valid_readme_url(url)
