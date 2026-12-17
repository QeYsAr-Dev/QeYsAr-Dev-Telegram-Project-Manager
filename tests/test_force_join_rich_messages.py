import ast
from pathlib import Path

from aiogram.types import InputRichMessage

from bot.services.rich_message_service import build_plain_rich_message


def test_force_join_text_is_localized_in_persian_and_english():
    from bot.services.language_service import get_text

    for key in (
        "force_join_subscribe",
        "force_join_check",
        "force_join_verified_alert",
        "force_join_verified_message",
        "force_join_not_member_alert",
        "force_join_callback_alert",
        "force_join_required",
    ):
        assert get_text("fa", key)
        assert get_text("en-US", key)

    assert "عضویت" in get_text("fa", "force_join_check")
    assert "membership" in get_text("en-US", "force_join_check").lower()


def test_force_join_has_two_rich_user_sends():
    tree = ast.parse(Path("src/bot/services/force_join.py").read_text(encoding="utf-8-sig"))
    sends = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "answer_rich"
    ]
    assert len(sends) == 2


def test_force_join_callback_acknowledgements_are_preserved():
    tree = ast.parse(Path("src/bot/services/force_join.py").read_text(encoding="utf-8-sig"))
    sends = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "event"
        and node.func.attr == "answer"
    ]
    assert len(sends) == 3


def test_force_join_keeps_two_callback_alerts():
    tree = ast.parse(Path("src/bot/services/force_join.py").read_text(encoding="utf-8-sig"))
    alerts = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "event"
        and node.func.attr == "answer"
        and any(keyword.arg == "show_alert" for keyword in node.keywords)
    ]
    assert len(alerts) == 2


def test_plain_rich_message_persian_rtl():
    result = build_plain_rich_message(
        "First paragraph\n\nSecond paragraph",
        "fa",
    )
    assert isinstance(result, InputRichMessage)
    assert result.is_rtl is True
    assert len(result.blocks) == 2


def test_plain_rich_message_english_ltr():
    result = build_plain_rich_message("Join the channel", "en-US")
    assert result.is_rtl is False
    assert len(result.blocks) == 1
