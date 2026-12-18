from __future__ import annotations

import os
from datetime import datetime

from bot.features.qcoin_service import QCoinError, QCoinWalletService
from bot.services.button_builder_service import (
    MAX_FREE_BUTTONS,
    MAX_PREMIUM_BUTTONS,
)
from bot.services.post_quota_service import PostQuotaService
from bot.services.qdiamond_tiers import QDiamondTierService, is_owner

FREE_PLAN = "free"
PREMIUM_PLAN = "premium"
# Conservative maximum for one Telegram inline keyboard; not a subscription quota.
OWNER_MAX_BUTTONS = 100


def _configured_premium_user_ids() -> set[int]:
    """Allow the premium test list only while pytest is executing."""
    if not os.getenv("PYTEST_CURRENT_TEST"):
        return set()

    raw = os.getenv("QBUTTONS_PREMIUM_USER_IDS", "")
    user_ids: set[int] = set()

    for value in raw.split(","):
        value = value.strip()
        if value.isascii() and value.isdigit() and int(value) > 0:
            user_ids.add(int(value))

    return user_ids


def get_user_plan(user_id: int) -> str:
    """Return premium for owner, test allowlist, active Q Diamond, or legacy VIP."""
    if is_owner(user_id):
        return PREMIUM_PLAN

    if user_id in _configured_premium_user_ids():
        return PREMIUM_PLAN

    # Q Diamond Stars subscriptions are stored separately from legacy VIP records.
    if get_user_tier(user_id) != "free":
        return PREMIUM_PLAN

    # A time-limited Q Coin add-on grants the same ten-button capacity as Premium.
    # Corrupt/unavailable wallet data fails closed and never grants entitlement.
    try:
        if QCoinWalletService().has_active_button_pack(user_id):
            return PREMIUM_PLAN
    except QCoinError:
        pass

    if PostQuotaService().is_vip_active(user_id):
        return PREMIUM_PLAN

    return FREE_PLAN


def get_max_buttons(user_id: int) -> int:
    """Keep the existing button-builder API and its legacy VIP behavior."""
    if is_owner(user_id):
        return OWNER_MAX_BUTTONS
    if get_user_plan(user_id) == PREMIUM_PLAN:
        return MAX_PREMIUM_BUTTONS
    return MAX_FREE_BUTTONS


def get_user_tier(
    user_id: int,
    *,
    now: datetime | None = None,
) -> str:
    """Return the active Q Diamond tier, including the owner's permanent tier."""
    if is_owner(user_id):
        return "diamond_3"
    return QDiamondTierService().get_tier(user_id, now=now)


def has_feature(
    user_id: int,
    feature: str,
    *,
    now: datetime | None = None,
) -> bool:
    """Resolve a feature through Q Diamond, preserving legacy Q Reactions access."""
    if not isinstance(feature, str) or not feature.strip():
        raise ValueError("Feature name must be a non-empty string.")

    if is_owner(user_id):
        return True

    if QDiamondTierService().has_feature(user_id, feature, now=now):
        return True

    # Existing paid Q Diamond records remain valid; no silent migration is performed.
    if feature != "q_reactions":
        return False

    legacy_quota = PostQuotaService()
    if now is None:
        return legacy_quota.is_qdiamond_active(user_id)
    return legacy_quota.is_qdiamond_active(user_id, now=now)


def get_feature_limit(
    user_id: int,
    limit_name: str,
    *,
    now: datetime | None = None,
) -> int | None:
    """Return the inherited limit; None means unlimited and zero means unavailable."""
    if not isinstance(limit_name, str) or not limit_name.strip():
        raise ValueError("Limit name must be a non-empty string.")

    if is_owner(user_id):
        return None

    return QDiamondTierService().get_limit(user_id, limit_name, now=now)


def is_qdiamond_active(
    user_id: int,
    *,
    now: datetime | None = None,
) -> bool:
    """Backward-compatible feature gate for the existing Q Reactions handlers."""
    return has_feature(user_id, "q_reactions", now=now)

# QCOIN_BUTTON_PACK_STAGE10
