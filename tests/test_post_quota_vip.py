import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from bot.services import plan_service
from bot.services.button_project_service import ButtonProjectStore
from bot.services.post_quota_service import (
    DailyPostLimitReached,
    DuplicatePaymentReference,
    PostQuotaService,
    PostReservationInProgress,
)


def test_free_user_can_register_three_posts_per_day(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    for index in range(3):
        reservation = quota.reserve_post(
            user_id=1001,
            post_key=f"channel:{index}",
            now=now,
        )
        quota.commit_reservation(reservation)

    status = quota.get_daily_status(1001, now=now)

    assert status["used"] == 3
    assert status["remaining"] == 0

    with pytest.raises(DailyPostLimitReached):
        quota.reserve_post(
            user_id=1001,
            post_key="channel:four",
            now=now,
        )


def test_releasing_reservation_does_not_consume_quota(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    reservation = quota.reserve_post(
        user_id=1001,
        post_key="channel:1",
        now=now,
    )
    quota.release_reservation(reservation)

    status = quota.get_daily_status(1001, now=now)

    assert status["used"] == 0
    assert status["reserved"] == 0
    assert status["remaining"] == 3


def test_pending_reservations_count_toward_daily_limit(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    reservations = [
        quota.reserve_post(
            user_id=1001,
            post_key=f"channel:{index}",
            now=now,
        )
        for index in range(3)
    ]

    assert quota.get_daily_status(1001, now=now)["remaining"] == 0

    with pytest.raises(DailyPostLimitReached):
        quota.reserve_post(
            user_id=1001,
            post_key="channel:extra",
            now=now,
        )

    for reservation in reservations:
        quota.release_reservation(reservation)


def test_same_post_cannot_be_reserved_twice_at_once(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    quota.reserve_post(
        user_id=1001,
        post_key="channel:1",
        now=now,
    )

    with pytest.raises(PostReservationInProgress):
        quota.reserve_post(
            user_id=1001,
            post_key="channel:1",
            now=now,
        )


def test_committed_post_is_idempotent_for_same_day(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    first = quota.reserve_post(
        user_id=1001,
        post_key="channel:1",
        now=now,
    )
    quota.commit_reservation(first)

    repeated = quota.reserve_post(
        user_id=1001,
        post_key="channel:1",
        now=now,
    )

    assert repeated.already_counted
    assert repeated.token is None
    assert quota.get_daily_status(1001, now=now)["used"] == 1


def test_daily_quota_resets_at_utc_midnight(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    first_day = datetime(2026, 12, 17, 23, 59, tzinfo=UTC)

    for index in range(3):
        reservation = quota.reserve_post(
            user_id=1001,
            post_key=f"channel:{index}",
            now=first_day,
        )
        quota.commit_reservation(reservation)

    next_day = first_day + timedelta(minutes=2)
    status = quota.get_daily_status(1001, now=next_day)

    assert status["used"] == 0
    assert status["remaining"] == 3


def test_vip_expires_after_exactly_thirty_days(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    start = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

    expiry = quota.activate_vip(
        1001,
        "verified-payment-001",
        now=start,
    )

    assert expiry == start + timedelta(days=30)
    assert quota.is_vip_active(
        1001,
        now=start + timedelta(days=29),
    )
    assert not quota.is_vip_active(1001, now=expiry)


def test_vip_user_can_register_more_than_three_posts(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    quota.activate_vip(
        1001,
        "verified-payment-002",
        now=now,
    )

    for index in range(10):
        reservation = quota.reserve_post(
            user_id=1001,
            post_key=f"channel:{index}",
            now=now,
        )
        assert reservation.bypassed
        quota.commit_reservation(reservation)

    status = quota.get_daily_status(1001, now=now)

    assert status["is_vip"]
    assert status["remaining"] is None


def test_repeated_payment_reference_does_not_extend_vip_twice(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    expiry = quota.activate_vip(
        1001,
        "payment-repeat",
        now=now,
    )

    repeated = quota.activate_vip(
        1001,
        "payment-repeat",
        now=now + timedelta(days=5),
    )

    assert repeated == expiry


def test_payment_reference_cannot_be_reused_by_another_user(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    quota.activate_vip(
        1001,
        "global-payment-ref",
        now=now,
    )

    with pytest.raises(DuplicatePaymentReference):
        quota.activate_vip(
            2002,
            "global-payment-ref",
            now=now,
        )


def test_vip_renewal_extends_existing_expiration(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    first = quota.activate_vip(
        1001,
        "renewal-1",
        now=start,
    )
    second = quota.activate_vip(
        1001,
        "renewal-2",
        now=start + timedelta(days=10),
    )

    assert second == first + timedelta(days=30)


def test_expired_vip_returns_to_free_quota(tmp_path):
    quota = PostQuotaService(tmp_path / "quota.json")
    start = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    expiry = quota.activate_vip(
        1001,
        "expiry-test",
        now=start,
    )

    status = quota.get_daily_status(1001, now=expiry)

    assert not status["is_vip"]
    assert status["limit"] == 3
    assert status["remaining"] == 3


def test_active_vip_unlocks_premium_button_limit(tmp_path, monkeypatch):
    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime.now(UTC)

    quota.activate_vip(
        1001,
        "plan-entitlement-test",
        now=now,
    )

    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)
    monkeypatch.setattr(
        plan_service,
        "PostQuotaService",
        lambda: quota,
    )

    assert plan_service.get_user_plan(1001) == plan_service.PREMIUM_PLAN
    assert plan_service.get_max_buttons(1001) == 10


class FakeState:
    def __init__(self, data):
        self.data = data
        self.cleared = False

    async def get_data(self):
        return self.data

    async def clear(self):
        self.cleared = True


class FakeBot:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    async def edit_message_reply_markup(
        self,
        *,
        chat_id,
        message_id,
        reply_markup,
    ):
        self.calls.append((chat_id, message_id, reply_markup))

        if self.fail:
            raise RuntimeError("Simulated Telegram rejection")

        return SimpleNamespace(reply_markup=reply_markup)


class FakeCallback:
    def __init__(self, user_id, bot):
        self.from_user = SimpleNamespace(id=user_id)
        self.bot = bot
        self.message = None

    async def answer(self):
        return None


def builder_data():
    return {
        "buttons": [
            {
                "title": "My Portfolio",
                "url": "https://example.com/portfolio",
                "style": None,
            },
            {
                "title": "Contact Me",
                "url": "https://example.com/contact",
                "style": "primary",
            },
        ],
        "layout": "vertical",
        "chat_id": -1001234567890,
        "message_id": 501,
        "post_url": "https://t.me/example_channel/501",
    }


def setup_builder(monkeypatch, tmp_path, quota, bot):
    from bot.handlers import button_builder

    store = ButtonProjectStore(tmp_path / "button_projects.json")

    monkeypatch.setattr(
        button_builder,
        "ButtonProjectStore",
        lambda: store,
    )
    monkeypatch.setattr(
        button_builder,
        "PostQuotaService",
        lambda: quota,
    )
    monkeypatch.setattr(
        button_builder,
        "get_max_buttons",
        lambda user_id: 5,
    )

    callback = FakeCallback(1001, bot)
    state = FakeState(builder_data())

    return button_builder, store, callback, state


def test_confirm_builder_commits_quota_after_telegram_success(
    tmp_path,
    monkeypatch,
):

    quota = PostQuotaService(tmp_path / "quota.json")
    bot = FakeBot()

    handler, store, callback, state = setup_builder(monkeypatch, tmp_path, quota, bot)

    asyncio.run(handler.confirm_builder(callback, state))

    saved = store.get_by_telegram_post(
        chat_id=-1001234567890,
        message_id=501,
    )

    assert saved is not None
    assert state.cleared
    assert len(bot.calls) == 1
    assert quota.get_daily_status(1001)["used"] == 1
    assert quota.get_daily_status(1001)["reserved"] == 0


def test_confirm_builder_releases_quota_when_telegram_rejects(
    tmp_path,
    monkeypatch,
):

    quota = PostQuotaService(tmp_path / "quota.json")
    bot = FakeBot(fail=True)

    handler, store, callback, state = setup_builder(monkeypatch, tmp_path, quota, bot)

    asyncio.run(handler.confirm_builder(callback, state))

    saved = store.get_by_telegram_post(
        chat_id=-1001234567890,
        message_id=501,
    )

    assert saved is None
    assert state.cleared

    status = quota.get_daily_status(1001)
    assert status["used"] == 0
    assert status["reserved"] == 0
    assert status["remaining"] == 3


def test_confirm_builder_does_not_charge_existing_post(
    tmp_path,
    monkeypatch,
):

    quota = PostQuotaService(tmp_path / "quota.json")
    bot = FakeBot()

    handler, store, callback, state = setup_builder(monkeypatch, tmp_path, quota, bot)

    store.save_project(
        owner_id=1001,
        post_url="https://t.me/example_channel/501",
        chat_id=-1001234567890,
        message_id=501,
        buttons=[
            {
                "title": "Existing",
                "url": "https://example.com/existing",
                "style": None,
            }
        ],
        layout="vertical",
        max_buttons=5,
    )

    asyncio.run(handler.confirm_builder(callback, state))

    status = quota.get_daily_status(1001)
    assert status["used"] == 0
    assert status["reserved"] == 0


def test_confirm_builder_blocks_fourth_new_post(
    tmp_path,
    monkeypatch,
):

    quota = PostQuotaService(tmp_path / "quota.json")
    now = datetime.now(UTC)

    for index in range(3):
        reservation = quota.reserve_post(
            user_id=1001,
            post_key=f"previous:{index}",
            now=now,
        )
        quota.commit_reservation(reservation)

    bot = FakeBot()

    handler, store, callback, state = setup_builder(monkeypatch, tmp_path, quota, bot)

    asyncio.run(handler.confirm_builder(callback, state))

    saved = store.get_by_telegram_post(
        chat_id=-1001234567890,
        message_id=501,
    )

    assert saved is None
    assert bot.calls == []
    assert state.cleared
