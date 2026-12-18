from __future__ import annotations

import os

from bot.services.button_builder_service import (
    MAX_FREE_BUTTONS,
    MAX_PREMIUM_BUTTONS,
)
from bot.services.post_quota_service import PostQuotaService

FREE_PLAN = "free"
PREMIUM_PLAN = "premium"


def _configured_premium_user_ids() -> set[int]:
    """Allow the premium test list only while pytest is executing.

    This prevents an environment variable intended for local tests from
    granting VIP entitlements in a deployed bot process.
    """
    if not os.getenv("PYTEST_CURRENT_TEST"):
        return set()

    raw = os.getenv("QBUTTONS_PREMIUM_USER_IDS", "")
    user_ids: set[int] = set()

    for value in raw.split(","):
        value = value.strip()
        if value.isdigit():
            user_ids.add(int(value))

    return user_ids


def get_user_plan(user_id: int) -> str:
    """Return premium only for test allowlisted users or active VIP members."""
    if user_id in _configured_premium_user_ids():
        return PREMIUM_PLAN

    if PostQuotaService().is_vip_active(user_id):
        return PREMIUM_PLAN

    return FREE_PLAN


def get_max_buttons(user_id: int) -> int:
    if get_user_plan(user_id) == PREMIUM_PLAN:
        return MAX_PREMIUM_BUTTONS
    return MAX_FREE_BUTTONS


def is_qdiamond_active(user_id: int) -> bool:
    """Return only the dedicated Q Diamond entitlement, not general VIP status."""
    return PostQuotaService().is_qdiamond_active(user_id)
