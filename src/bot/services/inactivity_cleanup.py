from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bot.database import PersistentFileStorage, StateStorage
from bot.services.activity_service import ActivityService
from bot.services.button_project_service import ButtonProjectStore
from bot.services.channel_ownership import ChannelOwnershipStore
from bot.services.language_service import LanguageService
from bot.services.post_quota_service import PostQuotaService
from bot.services.q_reactions_service import QReactionStorage
from bot.services.qdiamond_commerce import QDiamondPurchaseOrderStore
from bot.services.qdiamond_tiers import QDiamondTierService, is_owner
from bot.services.rich_message_studio import RichMessageStudioStore

FREE_INACTIVITY_DAYS = 7
VIP_INACTIVITY_DAYS = 30
CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60


@dataclass(frozen=True, slots=True)
class CleanupCandidate:
    user_id: int
    last_activity_at: datetime
    inactive_days: int
    retention_days: int


@dataclass(frozen=True, slots=True)
class CleanupResult:
    candidates: tuple[CleanupCandidate, ...]
    deleted_user_ids: tuple[int, ...]
    backup_path: str | None


class InactivityCleanupService:
    """User-scoped cleanup with a pre-delete backup and explicit dry-run mode."""

    def __init__(self, *, fsm_storage: PersistentFileStorage | None = None) -> None:
        self.activity = ActivityService()
        self.quota = PostQuotaService()
        self.tiers = QDiamondTierService()
        self.projects = ButtonProjectStore()
        self.channels = ChannelOwnershipStore()
        self.reactions = QReactionStorage()
        self.studio = RichMessageStudioStore()
        self.orders = QDiamondPurchaseOrderStore()
        self.languages = LanguageService()
        self.states = StateStorage()
        self.fsm = fsm_storage or PersistentFileStorage()

    def candidates(self, *, now: datetime | None = None) -> tuple[CleanupCandidate, ...]:
        current = now or datetime.now(UTC)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timezone-aware cleanup timestamp required.")
        current = current.astimezone(UTC)
        result: list[CleanupCandidate] = []
        for user_id, last_activity in self.activity.list_last_activity().items():
            # The configured bot owner is never an inactivity-cleanup candidate.
            if is_owner(user_id):
                continue
            inactivity = current - last_activity
            tier_active = self.tiers.get_subscription(user_id, now=current) is not None
            retention = (
                VIP_INACTIVITY_DAYS
                if self.quota.is_vip_active(user_id, now=current)
                or self.quota.is_qdiamond_active(user_id, now=current)
                or tier_active
                else FREE_INACTIVITY_DAYS
            )
            if inactivity >= timedelta(days=retention):
                result.append(
                    CleanupCandidate(
                        user_id=user_id,
                        last_activity_at=last_activity,
                        inactive_days=max(0, inactivity.days),
                        retention_days=retention,
                    )
                )
        return tuple(sorted(result, key=lambda item: item.last_activity_at))

    @staticmethod
    def _create_backup() -> str | None:
        data_dir = Path("data")
        names = (
            "button_projects.json",
            "channel_ownership.json",
            "q_reactions.json",
            "post_quota.json",
            "qdiamond_plans.json",
+
            "rich_message_studio.json",
            "user_languages.json",
            "states.json",
            "fsm.json",
            "user_activity.json",
            "projects.json",
        )
        existing = [data_dir / name for name in names if (data_dir / name).is_file()]
        if not existing:
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        target = Path("backups") / f"inactivity-cleanup-{stamp}"
        target.mkdir(parents=True, exist_ok=False)
        for source in existing:
            shutil.copy2(source, target / source.name)
        return str(target)

    async def run_once(
        self,
        *,
        dry_run: bool = False,
        now: datetime | None = None,
    ) -> CleanupResult:
        candidates = self.candidates(now=now)
        if dry_run or not candidates:
            return CleanupResult(candidates, (), None)

        backup_path = self._create_backup()
        deleted: list[int] = []
        for candidate in candidates:
            user_id = candidate.user_id
            owned_chat_ids = set(self.channels.remove_user(user_id))
            project_ids = self.projects.delete_user_projects(
                user_id,
                owned_chat_ids=owned_chat_ids,
            )
            for project_id in project_ids:
                self.reactions.delete_project(project_id)
            self.reactions.delete_user_votes(user_id)
            self.languages.delete_user(user_id)
            self.states.delete_user(user_id)
            await self.fsm.delete_user(user_id)
            self.quota.delete_user_data(user_id)
            self.tiers.delete_subscription(user_id)
            self.tiers.redact_user_transactions(user_id)
            self.orders.delete_user_data(user_id)
            self.studio.delete_user_data(user_id)
            from bot.services.registry_service import ProjectRegistry

            ProjectRegistry().delete_user_projects(
                user_id,
                owned_chat_ids=owned_chat_ids,
            )
            self.activity.delete_user(user_id)
            deleted.append(user_id)
        return CleanupResult(candidates, tuple(deleted), backup_path)


async def run_inactivity_cleanup(
    interval_seconds: int = CLEANUP_INTERVAL_SECONDS,
    *,
    storage: PersistentFileStorage | None = None,
) -> None:
    """Run once at startup and then every 24 hours while the local bot runs."""
    service = InactivityCleanupService(fsm_storage=storage)
    while True:
        try:
            result = await service.run_once()
            if result.deleted_user_ids:
                print(
                    "[Q BUTTON] Inactivity cleanup: "
                    f"deleted={len(result.deleted_user_ids)}, backup={result.backup_path}",
                    flush=True,
                )
        except Exception as exc:
            print(
                f"[Q BUTTON] Inactivity cleanup failed: {type(exc).__name__}: {exc}",
                flush=True,
            )
        await asyncio.sleep(interval_seconds)
