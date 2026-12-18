from datetime import UTC, datetime, timedelta

from bot.services.activity_service import ActivityService


def test_activity_touch_updates_timestamp_and_delete_is_user_scoped(tmp_path):
    service = ActivityService(tmp_path / "activity.json")
    first = datetime(2026, 12, 1, tzinfo=UTC)
    second = first + timedelta(days=1)
    service.touch(101, now=first)
    service.touch(202, now=first)
    service.touch(101, now=second)

    values = service.list_last_activity()
    assert values[101] == second
    assert values[202] == first

    service.delete_user(101)
    assert 101 not in service.list_last_activity()
    assert 202 in service.list_last_activity()
