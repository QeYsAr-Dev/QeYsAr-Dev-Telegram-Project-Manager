import httpx
import pytest

from bot.services.github_service import (
    GitHubReadmeNotFoundError,
    GitHubRepositoryNotFoundError,
    GitHubService,
    GitHubValidationError,
)


def github_response(
    request: httpx.Request,
    status_code: int,
    json_data: dict | None = None,
) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=json_data,
        request=request,
    )


def make_transport(repository_status: int = 200, readme_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/repos/QeYsAr-Dev/Professional-Summarizer"):
            if request.url.path.endswith("/README.md"):
                return github_response(request, readme_status)

            return github_response(
                request,
                repository_status,
                {
                    "html_url": (
                        "https://github.com/"
                        "QeYsAr-Dev/Professional-Summarizer"
                    )
                },
            )

        if request.url.host == "github.com":
            return github_response(request, readme_status)

        return github_response(request, 404)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_verify_repository_success(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        request = httpx.Request(method, url)

        return github_response(
            request,
            200,
            {
                "html_url": (
                    "https://github.com/"
                    "QeYsAr-Dev/Professional-Summarizer"
                )
            },
        )

    monkeypatch.setattr(service, "_request", fake_request)

    result = await service.verify_repository(
        "https://github.com/QeYsAr-Dev/Professional-Summarizer"
    )

    assert result.owner == "QeYsAr-Dev"
    assert result.name == "Professional-Summarizer"


@pytest.mark.asyncio
async def test_verify_repository_not_found(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        return httpx.Response(
            status_code=404,
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(service, "_request", fake_request)

    with pytest.raises(GitHubRepositoryNotFoundError):
        await service.verify_repository(
            "https://github.com/QeYsAr-Dev/Professional-Summarizer"
        )


@pytest.mark.asyncio
async def test_verify_readme_success(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(service, "_request", fake_request)

    result = await service.verify_readme(
        readme_url=(
            "https://github.com/QeYsAr-Dev/"
            "Professional-Summarizer/blob/main/README.md"
        ),
        expected_owner="QeYsAr-Dev",
        expected_repository="Professional-Summarizer",
    )

    assert result is True


@pytest.mark.asyncio
async def test_verify_readme_not_found(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        return httpx.Response(
            status_code=404,
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(service, "_request", fake_request)

    with pytest.raises(GitHubReadmeNotFoundError):
        await service.verify_readme(
            readme_url=(
                "https://github.com/QeYsAr-Dev/"
                "Professional-Summarizer/blob/main/README.md"
            ),
            expected_owner="QeYsAr-Dev",
            expected_repository="Professional-Summarizer",
        )


@pytest.mark.asyncio
async def test_verify_readme_rejects_wrong_repository(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(service, "_request", fake_request)

    with pytest.raises(GitHubValidationError):
        await service.verify_readme(
            readme_url=(
                "https://github.com/QeYsAr-Dev/"
                "Another-Project/blob/main/README.md"
            ),
            expected_owner="QeYsAr-Dev",
            expected_repository="Professional-Summarizer",
        )


@pytest.mark.asyncio
async def test_verify_project_success(monkeypatch) -> None:
    service = GitHubService()

    async def fake_request(method: str, url: str) -> httpx.Response:
        request = httpx.Request(method, url)

        if "/repos/" in url:
            return github_response(
                request,
                200,
                {
                    "html_url": (
                        "https://github.com/"
                        "QeYsAr-Dev/Professional-Summarizer"
                    )
                },
            )

        return github_response(request, 200)

    monkeypatch.setattr(service, "_request", fake_request)

    result = await service.verify_project(
        github_url=(
            "https://github.com/"
            "QeYsAr-Dev/Professional-Summarizer"
        ),
        readme_url=(
            "https://github.com/QeYsAr-Dev/"
            "Professional-Summarizer/blob/main/README.md"
        ),
    )

    assert result.owner == "QeYsAr-Dev"
    assert result.name == "Professional-Summarizer"
