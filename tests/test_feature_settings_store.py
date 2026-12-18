from __future__ import annotations

import json
from pathlib import Path

import pytest

from bot.features.feature_settings_store import (
    FEATURES,
    FeatureSettingsError,
    FeatureSettingsStore,
)


def test_settings_registry_has_fifteen_independent_sections(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    assert len(store.feature_ids()) == 15
    store.ensure_all()
    assert len(list(tmp_path.glob("*.json"))) == 15
    assert all(store.get(feature) == spec["defaults"] for feature, spec in FEATURES.items())


def test_feature_settings_are_saved_in_independent_files(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    store.set("media_studio", "max_assets_per_user", 250)
    store.set("form_builder", "max_fields", 20)
    media = json.loads((tmp_path / "media_studio.json").read_text(encoding="utf-8"))
    form = json.loads((tmp_path / "form_builder.json").read_text(encoding="utf-8"))
    assert media["max_assets_per_user"] == 250
    assert form["max_fields"] == 20
    assert store.get("media_studio")["max_assets_per_user"] == 250
    assert store.get("form_builder")["max_fields"] == 20


def test_boolean_toggle_and_integer_adjustment_are_validated(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    assert store.toggle("form_builder", "one_response_per_user")["one_response_per_user"] is False
    assert store.adjust("form_builder", "max_fields", 1)["max_fields"] == 13
    assert store.adjust("form_builder", "max_fields", 1000)["max_fields"] == 50
    with pytest.raises(FeatureSettingsError):
        store.toggle("form_builder", "max_fields")


def test_invalid_values_do_not_modify_the_previous_file(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    store.set("button_builder", "free_max_buttons", 8)
    path = tmp_path / "button_builder.json"
    before = path.read_bytes()
    with pytest.raises(FeatureSettingsError):
        store.set("button_builder", "free_max_buttons", 0)
    assert path.read_bytes() == before


def test_invalid_json_is_reported_without_replacing_original_data(tmp_path: Path) -> None:
    path = tmp_path / "qdiamond.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{broken", encoding="utf-8")
    store = FeatureSettingsStore(tmp_path)
    with pytest.raises(FeatureSettingsError, match="original file was not changed"):
        store.get("qdiamond")
    assert path.read_text(encoding="utf-8") == "{broken"


def test_reset_only_resets_the_selected_feature(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    store.set("media_studio", "max_assets_per_user", 300)
    store.set("form_builder", "max_fields", 18)
    store.reset("media_studio")
    assert store.get("media_studio")["max_assets_per_user"] == 100
    assert store.get("form_builder")["max_fields"] == 18


def test_list_settings_reject_unknown_or_duplicate_media_types(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    with pytest.raises(FeatureSettingsError):
        store.set("media_studio", "enabled_types", ["photo", "audio"])
    with pytest.raises(FeatureSettingsError):
        store.set("media_studio", "enabled_types", ["photo", "photo"])


def test_qcoin_wallet_can_be_enabled_but_external_payments_remain_out_of_scope(
    tmp_path: Path,
) -> None:
    store = FeatureSettingsStore(tmp_path)
    enabled = store.set("qcoin", "enabled", True)
    assert enabled["enabled"] is True
    assert enabled["transfer_enabled"] is False
    assert enabled["daily_transfer_limit"] == 0

    assert store.set("advanced_modes", "inline_mode_enabled", True)[
        "inline_mode_enabled"
    ] is True
    assert store.set("advanced_modes", "business_mode_enabled", True)[
        "business_mode_enabled"
    ] is True
    assert store.set("advanced_modes", "secretary_mode_enabled", True)[
        "secretary_mode_enabled"
    ] is True


def test_qcoin_settings_validate_wallet_and_transfer_limits(tmp_path: Path) -> None:
    store = FeatureSettingsStore(tmp_path)
    assert store.set("qcoin", "max_balance", 250000)["max_balance"] == 250000
    assert store.set("qcoin", "history_page_size", 20)["history_page_size"] == 20
    with pytest.raises(FeatureSettingsError):
        store.set("qcoin", "max_balance", 0)
    with pytest.raises(FeatureSettingsError):
        store.set("qcoin", "history_page_size", 100)


def test_ensure_all_fills_missing_defaults_without_discarding_custom_values(
    tmp_path: Path,
) -> None:
    media_path = tmp_path / "media_studio.json"
    media_path.parent.mkdir(parents=True, exist_ok=True)
    media_path.write_text('{"max_assets_per_user": 240}', encoding="utf-8")

    store = FeatureSettingsStore(tmp_path)
    store.ensure_all()

    media = json.loads(media_path.read_text(encoding="utf-8"))
    assert media["max_assets_per_user"] == 240
    assert media["enabled"] is True
    assert media["enabled_types"] == ["photo", "video", "document"]

# TELEGRAM_MODES_SETTINGS_TEST_STAGE08

# QCOIN_WALLET_SETTINGS_TEST_STAGE09
