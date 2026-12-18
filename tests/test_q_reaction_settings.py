from __future__ import annotations

import pytest

from bot.features.feature_settings_store import FeatureSettingsStore
from bot.features.q_reaction_settings import (
    MAX_REACTIONS_PER_POST,
    get_q_reaction_settings,
    q_reactions_enabled,
)
from bot.services import q_reactions_service
from bot.services.q_reactions_service import (
    REACTION_OPTIONS,
    QReactionError,
    QReactionStorage,
)


def test_q_reaction_settings_read_the_dedicated_feature_file(tmp_path):
    store = FeatureSettingsStore(tmp_path)
    store.set("q_reactions", "enabled", False)
    store.set("q_reactions", "max_reactions_per_post", 2)

    settings = get_q_reaction_settings(tmp_path)

    assert settings["enabled"] is False
    assert settings["max_reactions_per_post"] == 2
    assert q_reactions_enabled(tmp_path) is False


def test_missing_q_reaction_settings_use_validated_defaults(tmp_path):
    settings = get_q_reaction_settings(tmp_path)

    assert settings["enabled"] is True
    assert settings["max_reactions_per_post"] == MAX_REACTIONS_PER_POST
    assert settings["allow_custom_emoji"] is True


def test_storage_rejects_reaction_above_configured_per_post_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(
        q_reactions_service,
        "get_q_reaction_settings",
        lambda: {
            "enabled": True,
            "max_reactions_per_post": 1,
            "allow_custom_emoji": False,
        },
    )
    storage = QReactionStorage(tmp_path / "q_reactions.json")
    storage.set_enabled("project-1", -1001234567890, 25, "heart", True)

    with pytest.raises(QReactionError, match="configured limit"):
        storage.set_enabled("project-1", -1001234567890, 25, "like", True)

    assert list(storage.get("project-1")["choices"]) == ["heart"]


def test_disabled_q_reactions_cannot_enable_new_choices(tmp_path, monkeypatch):
    monkeypatch.setattr(
        q_reactions_service,
        "get_q_reaction_settings",
        lambda: {
            "enabled": False,
            "max_reactions_per_post": 4,
            "allow_custom_emoji": False,
        },
    )
    storage = QReactionStorage(tmp_path / "q_reactions.json")

    with pytest.raises(QReactionError, match="disabled in feature settings"):
        storage.set_enabled("project-1", -1001234567890, 25, "heart", True)


def test_existing_choices_can_be_removed_after_feature_is_disabled(tmp_path, monkeypatch):
    settings = {
        "enabled": True,
        "max_reactions_per_post": 4,
        "allow_custom_emoji": False,
    }
    monkeypatch.setattr(q_reactions_service, "get_q_reaction_settings", lambda: settings)
    storage = QReactionStorage(tmp_path / "q_reactions.json")
    storage.set_enabled("project-1", -1001234567890, 25, "heart", True)

    settings["enabled"] = False
    storage.set_enabled("project-1", -1001234567890, 25, "heart", False)

    assert storage.get("project-1")["choices"] == {}


def test_disabled_q_reactions_reject_votes_without_mutating_vote_store(tmp_path, monkeypatch):
    settings = {
        "enabled": True,
        "max_reactions_per_post": 4,
        "allow_custom_emoji": False,
    }
    monkeypatch.setattr(q_reactions_service, "get_q_reaction_settings", lambda: settings)
    storage = QReactionStorage(tmp_path / "q_reactions.json")
    storage.set_enabled("project-1", -1001234567890, 25, "heart", True)

    settings["enabled"] = False
    with pytest.raises(QReactionError, match="disabled in feature settings"):
        storage.vote("project-1", -1001234567890, 25, 77, "heart")

    assert storage.get("project-1")["votes"] == {}


def test_default_limit_preserves_the_full_standard_reaction_catalog(tmp_path, monkeypatch):
    settings = get_q_reaction_settings(tmp_path)
    assert settings["max_reactions_per_post"] == MAX_REACTIONS_PER_POST
    monkeypatch.setattr(q_reactions_service, "get_q_reaction_settings", lambda: settings)
    storage = QReactionStorage(tmp_path / "all-reactions.json")

    for reaction_key in REACTION_OPTIONS:
        storage.set_enabled("project-all", -1001234567890, 25, reaction_key, True)

    assert len(storage.get("project-all")["choices"]) == len(REACTION_OPTIONS)
