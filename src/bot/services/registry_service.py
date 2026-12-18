from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any

from bot.models import Project


class RegistryError(Exception):
    """Base exception for Project Registry errors."""


class DuplicatePostError(RegistryError):
    """Raised when a Telegram post is already registered."""


class DuplicateGitHubError(RegistryError):
    """Raised when a GitHub repository is already registered."""


class DuplicateReadmeError(RegistryError):
    """Raised when a README URL is already registered."""


class ProjectNotFoundError(RegistryError):
    """Raised when a requested project does not exist."""


def _synchronized(method: Any) -> Any:
    @wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class ProjectRegistry:
    def __init__(
        self,
        path: str | Path = "data/projects.json",
    ) -> None:
        self.path = Path(path)
        self._lock = RLock()
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        if not self.path.exists():
            self._write([])

    def _read(self) -> list[Project]:
        with self._lock:
            try:
                raw = json.loads(
                    self.path.read_text(
                        encoding="utf-8-sig",
                    )
                )
            except (
                OSError,
                json.JSONDecodeError,
            ) as exc:
                raise RegistryError(
                    f"Unable to read registry: {self.path}"
                ) from exc

        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("projects"), list)
        ):
            raise RegistryError(
                "Invalid registry format."
            )

        try:
            return [
                Project.model_validate(item)
                for item in raw["projects"]
            ]
        except Exception as exc:
            raise RegistryError(
                "Invalid registry data."
            ) from exc

    def _write(
        self,
        projects: list[Project],
    ) -> None:
        payload = {
            "projects": [
                project.model_dump(
                    exclude_none=True,
                )
                for project in projects
            ]
        }

        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with self._lock:
                temporary.write_text(
                    json.dumps(
                        payload,
                        indent=4,
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                temporary.replace(self.path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise RegistryError(
                f"Unable to write registry: {self.path}"
            ) from exc

    @staticmethod
    def _normalize(value: str) -> str:
        return value.strip().rstrip("/").lower()

    def list_projects(self) -> list[Project]:
        return self._read()

    @_synchronized
    def delete_user_projects(
        self,
        user_id: int,
        *,
        owned_chat_ids: set[int] | None = None,
    ) -> int:
        """Delete user-owned projects and legacy projects in their registered channels."""
        owned_chat_ids = owned_chat_ids or set()
        projects = self._read()
        kept = [
            project for project in projects
            if project.owner_user_id != user_id and project.chat_id not in owned_chat_ids
        ]
        removed = len(projects) - len(kept)
        if removed:
            self._write(kept)
        return removed

    def get_by_name(
        self,
        name: str,
    ) -> Project | None:
        normalized = self._normalize(name)

        return next(
            (
                project
                for project in self._read()
                if self._normalize(project.name)
                == normalized
            ),
            None,
        )

    def get_by_post(
        self,
        post_url: str,
    ) -> Project | None:
        normalized = self._normalize(post_url)

        return next(
            (
                project
                for project in self._read()
                if self._normalize(project.post_url)
                == normalized
            ),
            None,
        )

    def get_by_github(
        self,
        github_url: str,
    ) -> Project | None:
        normalized = self._normalize(github_url)

        return next(
            (
                project
                for project in self._read()
                if self._normalize(project.github_url)
                == normalized
            ),
            None,
        )

    def get_by_readme(
        self,
        readme_url: str,
    ) -> Project | None:
        normalized = self._normalize(readme_url)

        return next(
            (
                project
                for project in self._read()
                if self._normalize(project.readme_url)
                == normalized
            ),
            None,
        )

    @_synchronized
    def add(
        self,
        project: Project,
    ) -> Project:
        projects = self._read()

        if self.get_by_post(project.post_url):
            raise DuplicatePostError(
                "This Telegram post is already registered."
            )

        if self.get_by_github(project.github_url):
            raise DuplicateGitHubError(
                "This GitHub repository is already registered."
            )

        if self.get_by_readme(project.readme_url):
            raise DuplicateReadmeError(
                "This README is already registered."
            )

        now = datetime.now(UTC).isoformat()

        project = project.model_copy(
            update={
                "created_at": project.created_at or now,
                "updated_at": now,
            }
        )

        projects.append(project)
        self._write(projects)

        return project

    @_synchronized
    def update(
        self,
        project: Project,
    ) -> Project:
        projects = self._read()

        for index, existing in enumerate(projects):
            if existing.name == project.name:
                # The project handler has already revalidated the channel Creator
                # through ChannelAccessService; this permits a verified ownership transfer.
                updated = project.model_copy(
                    update={
                        "created_at": existing.created_at,
                        "updated_at": (
                            datetime.now(UTC).isoformat()
                        ),
                    }
                )

                projects[index] = updated
                self._write(projects)

                return updated

        raise ProjectNotFoundError(
            f"Project not found: {project.name}"
        )
