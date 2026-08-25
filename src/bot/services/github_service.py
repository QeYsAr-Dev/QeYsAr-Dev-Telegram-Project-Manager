from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from bot.validators.github_validator import extract_github_repository


class GitHubServiceError(RuntimeError):
    """Base exception for GitHub service errors."""


class GitHubRepositoryNotFoundError(GitHubServiceError):
    """Raised when a GitHub repository does not exist."""


class GitHubReadmeNotFoundError(GitHubServiceError):
    """Raised when a GitHub README cannot be accessed."""


class GitHubValidationError(GitHubServiceError):
    """Raised when a GitHub URL is invalid or inconsistent."""


class GitHubNetworkError(GitHubServiceError):
    """Raised when a network error prevents GitHub validation."""


@dataclass(frozen=True, slots=True)
class GitHubRepository:
    owner: str
    name: str
    html_url: str


class GitHubService:
    def __init__(
        self,
        api_url: str = "https://api.github.com",
        timeout: float = 15.0,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout

    async def _request(
        self,
        method: str,
        url: str,
    ) -> httpx.Response:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "QeYsAr-Dev-Telegram-Project-Manager",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
                headers=headers,
            ) as client:
                return await client.request(method, url)
        except httpx.HTTPError as exc:
            raise GitHubNetworkError(
                "Unable to communicate with GitHub."
            ) from exc

    async def verify_repository(
        self,
        github_url: str,
    ) -> GitHubRepository:
        try:
            owner, repository = extract_github_repository(github_url)
        except ValueError as exc:
            raise GitHubValidationError(
                "Invalid GitHub repository URL."
            ) from exc

        api_url = f"{self.api_url}/repos/{owner}/{repository}"

        response = await self._request("GET", api_url)

        if response.status_code == 404:
            raise GitHubRepositoryNotFoundError(
                f"GitHub repository not found: {owner}/{repository}"
            )

        if response.status_code >= 400:
            raise GitHubServiceError(
                f"GitHub API returned HTTP {response.status_code}."
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubServiceError(
                "GitHub returned an invalid JSON response."
            ) from exc

        return GitHubRepository(
            owner=owner,
            name=repository,
            html_url=str(
                data.get(
                    "html_url",
                    f"https://github.com/{owner}/{repository}",
                )
            ),
        )

    async def verify_readme(
        self,
        readme_url: str,
        expected_owner: str,
        expected_repository: str,
    ) -> bool:
        parsed = urlparse(readme_url)

        if parsed.netloc.lower() not in {
            "github.com",
            "www.github.com",
        }:
            raise GitHubValidationError(
                "README URL must point to GitHub."
            )

        parts = [part for part in parsed.path.split("/") if part]

        if len(parts) < 5:
            raise GitHubValidationError(
                "README URL is incomplete."
            )

        owner = parts[0]
        repository = parts[1]

        if owner.lower() != expected_owner.lower():
            raise GitHubValidationError(
                "README owner does not match the repository."
            )

        if repository.lower() != expected_repository.lower():
            raise GitHubValidationError(
                "README repository does not match the repository."
            )

        response = await self._request("GET", readme_url)

        if response.status_code == 404:
            raise GitHubReadmeNotFoundError(
                "README file was not found."
            )

        if response.status_code >= 400:
            raise GitHubServiceError(
                f"GitHub README request returned HTTP {response.status_code}."
            )

        return True

    async def verify_project(
        self,
        github_url: str,
        readme_url: str,
    ) -> GitHubRepository:
        repository = await self.verify_repository(github_url)

        await self.verify_readme(
            readme_url=readme_url,
            expected_owner=repository.owner,
            expected_repository=repository.name,
        )

        return repository
