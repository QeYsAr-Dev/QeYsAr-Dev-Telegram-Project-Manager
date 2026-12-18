import pytest

from bot.services.q_reactions_service import QReactionError, QReactionStorage


def test_one_reaction_per_user_toggle_and_replace(tmp_path):
    storage = QReactionStorage(tmp_path / "reactions.json")
    storage.set_enabled("project-a", -100123, 77, "heart", True)
    storage.set_enabled("project-a", -100123, 77, "like", True)

    selected, counts = storage.vote("project-a", -100123, 77, 501, "heart")
    assert selected == "heart"
    assert counts == {"heart": 1, "like": 0}

    selected, counts = storage.vote("project-a", -100123, 77, 501, "like")
    assert selected == "like"
    assert counts == {"heart": 0, "like": 1}

    selected, counts = storage.vote("project-a", -100123, 77, 501, "like")
    assert selected is None
    assert counts == {"heart": 0, "like": 0}


def test_reaction_rejects_wrong_post_and_disabled_choice(tmp_path):
    storage = QReactionStorage(tmp_path / "reactions.json")
    storage.set_enabled("project-a", -100123, 77, "heart", True)

    with pytest.raises(QReactionError):
        storage.vote("project-a", -100999, 77, 501, "heart")

    storage.set_enabled("project-a", -100123, 77, "heart", False)
    with pytest.raises(QReactionError):
        storage.vote("project-a", -100123, 77, 501, "heart")
