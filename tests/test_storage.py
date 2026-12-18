from __future__ import annotations

import json
from pathlib import Path

import pytest

from bot.features.storage import FeatureStorageError, read_json, write_json


def test_read_json_returns_default_for_missing_file(tmp_path: Path) -> None:
    target = tmp_path / "missing.json"
    assert read_json(target, {"items": []}) == {"items": []}


def test_write_json_round_trips_unicode_and_replaces_file(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "state.json"
    payload = {"title": "پروژه آزمایشی", "items": [1, 2, 3]}
    write_json(target, payload)
    assert json.loads(target.read_text(encoding="utf-8")) == payload
    assert not target.with_name(target.name + ".tmp").exists()


def test_invalid_json_is_reported_without_replacing_existing_data(tmp_path: Path) -> None:
    target = tmp_path / "invalid.json"
    target.write_text("{broken", encoding="utf-8")

    with pytest.raises(FeatureStorageError, match="existing data was not replaced"):
        read_json(target, [])

    assert target.read_text(encoding="utf-8") == "{broken"


def test_update_json_preserves_concurrent_appends(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from bot.features.storage import update_json

    target = tmp_path / "items.json"

    def add_item(value: int) -> None:
        update_json(target, [], lambda current: [*current, value])

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(add_item, range(100)))

    assert sorted(read_json(target, [])) == list(range(100))
