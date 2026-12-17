from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any, cast
from uuid import uuid4

from bot.services.button_builder_service import (
    ALLOWED_LAYOUTS,
    MAX_PREMIUM_BUTTONS,
    MAX_TITLE_LENGTH,
    build_button_keyboard,
    is_valid_button_url,
)

DEFAULT_BUTTON_PROJECTS_FILE = Path("data/button_projects.json")


class ButtonProjectError(RuntimeError):
    """Base exception for saved button projects."""


class ButtonProjectNotFoundError(ButtonProjectError):
    """The project does not exist or is not owned by the requesting user."""


class ButtonProjectOwnershipError(ButtonProjectError):
    """The Telegram post is already registered to another user."""


class ButtonProjectStore:
    """Atomic JSON store for Q BUTTON configurations.

    This is the local-development adapter. Its interface is deliberately small
    so it can later be replaced by a remote database repository.
    """

    def __init__(
        self,
        path: str | Path = DEFAULT_BUTTON_PROJECTS_FILE,
    ) -> None:
        self.path = Path(path)
        self._lock = RLock()
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"version": 1, "projects": []})

    def _read(self) -> dict[str, Any]:
        with self._lock:
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ButtonProjectError(
                    f"Unable to read button project storage: {self.path}"
                ) from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("projects"), list):
            raise ButtonProjectError("Invalid button project storage format.")

        return payload

    def _write(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with self._lock:
            try:
                temporary.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                temporary.replace(self.path)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    temporary.unlink(missing_ok=True)
                raise ButtonProjectError(
                    f"Unable to write button project storage: {self.path}"
                ) from exc

    @staticmethod
    def _copy(project: dict[str, Any]) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(json.dumps(project, ensure_ascii=False)))

    @staticmethod
    def _validate_buttons(
        buttons: list[dict[str, Any]],
        layout: str,
    ) -> None:
        if not isinstance(buttons, list) or len(buttons) > MAX_PREMIUM_BUTTONS:
            raise ValueError("Invalid button list.")
        if layout not in ALLOWED_LAYOUTS:
            raise ValueError("Invalid layout.")
        if buttons:
            # Validate stored button fields, URLs, styles and upper plan limit.
            build_button_keyboard(
                buttons,
                layout,
                max_buttons=MAX_PREMIUM_BUTTONS,
            )

    def save_project(
        self,
        *,
        owner_id: int,
        post_url: str,
        chat_id: int,
        message_id: int,
        buttons: list[dict[str, Any]],
        layout: str,
        max_buttons: int,
    ) -> dict[str, Any]:
        if not isinstance(owner_id, int) or owner_id <= 0:
            raise ValueError("Invalid owner ID.")
        if not isinstance(post_url, str) or not post_url.strip():
            raise ValueError("Invalid post URL.")
        if not 1 <= len(buttons) <= max_buttons <= MAX_PREMIUM_BUTTONS:
            raise ValueError("Button count exceeds the user's plan limit.")
        self._validate_buttons(buttons, layout)

        payload = self._read()
        projects = payload["projects"]
        now = datetime.now(UTC).isoformat()
        existing_index: int | None = None

        for index, project in enumerate(projects):
            if project.get("chat_id") == chat_id and project.get("message_id") == message_id:
                if project.get("owner_id") != owner_id:
                    raise ButtonProjectOwnershipError(
                        "This Telegram post is already managed by another user."
                    )
                existing_index = index
                break

        previous = projects[existing_index] if existing_index is not None else None
        saved = {
            "id": previous.get("id") if previous else uuid4().hex,
            "owner_id": owner_id,
            "post_url": post_url.strip(),
            "chat_id": chat_id,
            "message_id": message_id,
            "buttons": self._copy({"items": buttons})["items"],
            "layout": layout,
            "created_at": previous.get("created_at", now) if previous else now,
            "updated_at": now,
        }

        if existing_index is None:
            projects.append(saved)
        else:
            projects[existing_index] = saved

        self._write(payload)
        return self._copy(saved)

    def list_for_user(self, owner_id: int) -> list[dict[str, Any]]:
        projects = [
            self._copy(project)
            for project in self._read()["projects"]
            if project.get("owner_id") == owner_id
        ]
        return sorted(
            projects,
            key=lambda item: item.get("updated_at", ""),
            reverse=True,
        )

    def get_for_user(
        self,
        project_id: str,
        owner_id: int,
    ) -> dict[str, Any]:
        for project in self._read()["projects"]:
            if project.get("id") == project_id and project.get("owner_id") == owner_id:
                return self._copy(project)
        raise ButtonProjectNotFoundError("Project not found.")

    def get_by_telegram_post(
        self,
        chat_id: int,
        message_id: int,
    ) -> dict[str, Any] | None:
        for project in self._read()["projects"]:
            if project.get("chat_id") == chat_id and project.get("message_id") == message_id:
                return self._copy(project)
        return None

    def update_button(
        self,
        *,
        project_id: str,
        owner_id: int,
        button_index: int,
        changes: dict[str, Any],
    ) -> dict[str, Any]:
        payload = self._read()
        for project in payload["projects"]:
            if project.get("id") == project_id and project.get("owner_id") == owner_id:
                buttons = project.get("buttons")
                if not isinstance(buttons, list) or not 0 <= button_index < len(buttons):
                    raise ButtonProjectNotFoundError("Button not found.")

                allowed_fields = {"title", "url", "style"}
                if not changes or not set(changes).issubset(allowed_fields):
                    raise ValueError("Unsupported button fields.")

                updated_button = dict(buttons[button_index])
                updated_button.update(changes)
                title = updated_button.get("title")
                url = updated_button.get("url")
                if not isinstance(title, str) or not 1 <= len(title) <= MAX_TITLE_LENGTH:
                    raise ValueError("Invalid button title.")
                if not isinstance(url, str) or not is_valid_button_url(url):
                    raise ValueError("Invalid button URL.")

                # The builder validates allowed button styles and layout.
                candidate = list(buttons)
                candidate[button_index] = updated_button
                self._validate_buttons(candidate, project["layout"])
                project["buttons"] = candidate
                project["updated_at"] = datetime.now(UTC).isoformat()
                self._write(payload)
                return self._copy(project)

        raise ButtonProjectNotFoundError("Project not found.")

    def delete_button(
        self,
        *,
        project_id: str,
        owner_id: int,
        button_index: int,
    ) -> dict[str, Any]:
        payload = self._read()
        for project in payload["projects"]:
            if project.get("id") == project_id and project.get("owner_id") == owner_id:
                buttons = project.get("buttons")
                if not isinstance(buttons, list) or not 0 <= button_index < len(buttons):
                    raise ButtonProjectNotFoundError("Button not found.")

                # Remove exactly one element; every other button keeps its order.
                del buttons[button_index]
                project["updated_at"] = datetime.now(UTC).isoformat()
                self._write(payload)
                return self._copy(project)

        raise ButtonProjectNotFoundError("Project not found.")

    def restore_snapshot(
        self,
        *,
        project_id: str,
        owner_id: int,
        snapshot: dict[str, Any] | None,
    ) -> None:
        """Rollback a local change when Telegram rejects the corresponding edit."""
        payload = self._read()
        projects = payload["projects"]
        index = next(
            (
                position
                for position, project in enumerate(projects)
                if project.get("id") == project_id and project.get("owner_id") == owner_id
            ),
            None,
        )

        if snapshot is None:
            if index is not None:
                del projects[index]
        elif index is None:
            projects.append(self._copy(snapshot))
        else:
            projects[index] = self._copy(snapshot)

        self._write(payload)

    def add_button(
        self,
        *,
        project_id: str,
        owner_id: int,
        button: dict[str, Any],
        max_buttons: int,
    ) -> dict[str, Any]:
        if (
            not isinstance(max_buttons, int)
            or isinstance(max_buttons, bool)
            or not 1 <= max_buttons <= MAX_PREMIUM_BUTTONS
        ):
            raise ValueError("Invalid user plan limit.")

        if not isinstance(button, dict):
            raise ValueError("Invalid button.")

        payload = self._read()

        for project in payload["projects"]:
            if project.get("id") != project_id or project.get("owner_id") != owner_id:
                continue

            buttons = project.get("buttons")

            if not isinstance(buttons, list):
                raise ValueError("Invalid stored button list.")

            if len(buttons) >= max_buttons:
                raise ValueError("The user's button limit has been reached.")

            copied_button = self._copy({"items": [button]})["items"][0]
            candidate = list(buttons) + [copied_button]

            self._validate_buttons(candidate, project["layout"])

            project["buttons"] = candidate
            project["updated_at"] = datetime.now(UTC).isoformat()

            self._write(payload)
            return self._copy(project)

        raise ButtonProjectNotFoundError("Project not found.")

    def update_layout(
        self,
        *,
        project_id: str,
        owner_id: int,
        layout: str,
    ) -> dict[str, Any]:
        if not isinstance(layout, str) or layout not in ALLOWED_LAYOUTS:
            raise ValueError("Invalid project layout.")

        payload = self._read()

        for project in payload["projects"]:
            if project.get("id") != project_id or project.get("owner_id") != owner_id:
                continue

            buttons = project.get("buttons")

            if not isinstance(buttons, list):
                raise ValueError("Invalid stored button list.")

            self._validate_buttons(buttons, layout)

            project["layout"] = layout
            project["updated_at"] = datetime.now(UTC).isoformat()

            self._write(payload)
            return self._copy(project)

        raise ButtonProjectNotFoundError("Project not found.")
