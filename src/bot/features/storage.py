from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from threading import RLock
from typing import Any

_LOCKS: dict[str, RLock] = {}
_LOCKS_GUARD = RLock()


class FeatureStorageError(RuntimeError):
    """Raised when persistent feature data cannot safely be read or written."""


def _lock_for(path: Path) -> RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, RLock())


def _clone(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def read_json(path: Path, default: Any) -> Any:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(path):
        if not path.exists():
            return _clone(default)
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FeatureStorageError(
                f"Could not read {path}; existing data was not replaced."
            ) from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_for(path):
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(value, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        except (OSError, TypeError, ValueError) as exc:
            with contextlib.suppress(OSError):
                os.unlink(temp_name)
            raise FeatureStorageError(f"Could not safely write {path}.") from exc


def update_json(
    path: Path,
    default: Any,
    updater: Callable[[Any], Any],
) -> Any:
    """Apply one read/modify/write operation under the file's process lock."""
    with _lock_for(path):
        current = read_json(path, default)
        updated = updater(current)
        write_json(path, updated)
        return _clone(updated)
