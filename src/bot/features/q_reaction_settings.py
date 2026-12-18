from __future__ import annotations

from pathlib import Path
from typing import Any

from bot.features.feature_settings_store import FeatureSettingsStore

MAX_REACTIONS_PER_POST = 73


def get_q_reaction_settings(root: str | Path | None = None) -> dict[str, Any]:
    """Return validated Q Reactions settings from the dedicated settings file."""
    store = FeatureSettingsStore(root) if root is not None else FeatureSettingsStore()
    values = store.get("q_reactions")
    enabled = values.get("enabled")
    maximum = values.get("max_reactions_per_post")
    custom = values.get("allow_custom_emoji")
    if type(enabled) is not bool or type(custom) is not bool:
        raise ValueError("Q Reactions settings contain invalid boolean values.")
    if type(maximum) is not int or not 1 <= maximum <= MAX_REACTIONS_PER_POST:
        raise ValueError(
            f"Q Reactions max_reactions_per_post must be between 1 and {MAX_REACTIONS_PER_POST}."
        )
    return values


def q_reactions_enabled(root: str | Path | None = None) -> bool:
    return bool(get_q_reaction_settings(root).get("enabled", False))
