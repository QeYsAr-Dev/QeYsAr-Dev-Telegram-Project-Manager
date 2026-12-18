from bot.services.plan_service import (
    FREE_PLAN,
    PREMIUM_PLAN,
    get_max_buttons,
    get_user_plan,
)


def test_users_are_free_by_default(monkeypatch):
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)

    assert get_user_plan(1234) == FREE_PLAN
    assert get_max_buttons(1234) == 5


def test_premium_plan_uses_operator_allowlist(monkeypatch):
    monkeypatch.setenv("QBUTTONS_PREMIUM_USER_IDS", "1234, 5678")

    assert get_user_plan(1234) == PREMIUM_PLAN
    assert get_user_plan(5678) == PREMIUM_PLAN
    assert get_max_buttons(1234) == 10
    assert get_user_plan(9999) == FREE_PLAN
    assert get_max_buttons(9999) == 5


def test_invalid_ids_in_allowlist_are_ignored(monkeypatch):
    monkeypatch.setenv("QBUTTONS_PREMIUM_USER_IDS", "abc, 42, -7, , 4.2")

    assert get_user_plan(42) == PREMIUM_PLAN
    assert get_user_plan(7) == FREE_PLAN


def test_premium_allowlist_is_ignored_outside_pytest(monkeypatch):
    monkeypatch.setenv("QBUTTONS_PREMIUM_USER_IDS", "1234")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    assert get_user_plan(1234) == FREE_PLAN
    assert get_max_buttons(1234) == 5



def test_active_qdiamond_subscription_grants_ten_button_capacity(monkeypatch):
    from bot.services import plan_service

    class ActiveTierStore:
        @staticmethod
        def get_tier(user_id, *, now=None):
            return "diamond_2" if user_id == 1234 else "free"

    class NoLegacyVip:
        @staticmethod
        def is_vip_active(user_id):
            return False

    monkeypatch.delenv("QBUTTON_OWNER_ID", raising=False)
    monkeypatch.delenv("QBUTTONS_PREMIUM_USER_IDS", raising=False)
    monkeypatch.setattr(plan_service, "QDiamondTierService", lambda: ActiveTierStore())
    monkeypatch.setattr(plan_service, "PostQuotaService", lambda: NoLegacyVip())

    assert plan_service.get_user_plan(1234) == PREMIUM_PLAN
    assert plan_service.get_max_buttons(1234) == 10
    assert plan_service.get_user_plan(9999) == FREE_PLAN
    assert plan_service.get_max_buttons(9999) == 5
