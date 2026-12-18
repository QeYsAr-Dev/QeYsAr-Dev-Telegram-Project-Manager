from bot.models import Project
from bot.services.button_project_service import ButtonProjectStore
from bot.services.channel_ownership import ChannelOwnershipStore
from bot.services.registry_service import ProjectRegistry


def _buttons():
    return [{"title": "Open", "url": "https://example.com", "style": None}]


def test_manager_created_button_project_belongs_to_channel_creator(tmp_path):
    channel_store = ChannelOwnershipStore(tmp_path / "channel_ownership.json")
    channel_store.register_creator(chat_id=-100123, owner_user_id=101, title="Channel")
    channel_store.add_manager(-100123, 101, 202)
    projects = ButtonProjectStore(tmp_path / "button_projects.json")

    saved = projects.save_project(
        owner_id=202,
        post_url="https://t.me/example/77",
        chat_id=-100123,
        message_id=77,
        buttons=_buttons(),
        layout="vertical",
        max_buttons=5,
    )

    assert saved["owner_id"] == 101
    assert projects.get_for_user(saved["id"], 202)["id"] == saved["id"]
    assert projects.delete_user_projects(202) == []
    assert projects.find_by_id(saved["id"]) is not None

    owned = set(channel_store.remove_user(101))
    deleted = projects.delete_user_projects(101, owned_chat_ids=owned)
    assert deleted == [saved["id"]]
    assert projects.find_by_id(saved["id"]) is None


def test_legacy_registry_cleanup_is_scoped_to_owner_or_owned_channel(tmp_path):
    registry = ProjectRegistry(tmp_path / "projects.json")
    first = Project(
        name="one", post_url="https://t.me/a/1", github_url="https://github.com/a/one",
        readme_url="https://github.com/a/one/blob/main/README.md", chat_id=-100123,
        message_id=1, owner_user_id=101,
    )
    second = Project(
        name="two", post_url="https://t.me/b/2", github_url="https://github.com/b/two",
        readme_url="https://github.com/b/two/blob/main/README.md", chat_id=-100456,
        message_id=2, owner_user_id=202,
    )
    legacy_unattributed = Project(
        name="legacy", post_url="https://t.me/c/3", github_url="https://github.com/c/three",
        readme_url="https://github.com/c/three/blob/main/README.md", chat_id=-100789,
        message_id=3,
    )
    registry.add(first)
    registry.add(second)
    registry.add(legacy_unattributed)

    assert registry.delete_user_projects(101, owned_chat_ids={-100123}) == 1
    names = {project.name for project in registry.list_projects()}
    assert names == {"two", "legacy"}
