from bot.models import Project
from bot.services.registry_service import (
    DuplicateGitHubError,
    DuplicatePostError,
    DuplicateReadmeError,
    ProjectRegistry,
)


def create_registry(tmp_path) -> ProjectRegistry:
    return ProjectRegistry(tmp_path / "projects.json")


def create_project(
    name: str = "Professional-Summarizer",
    post_url: str = "https://t.me/qeysar_dev/100",
    github_url: str = "https://github.com/QeYsAr-Dev/Professional-Summarizer",
    readme_url: str = "https://github.com/QeYsAr-Dev/Professional-Summarizer/blob/main/README.md",
) -> Project:
    return Project(
        name=name,
        post_url=post_url,
        github_url=github_url,
        readme_url=readme_url,
    )


def test_registry_starts_empty(tmp_path) -> None:
    registry = create_registry(tmp_path)

    assert registry.list_projects() == []


def test_add_and_find_project(tmp_path) -> None:
    registry = create_registry(tmp_path)
    project = create_project()

    registry.add(project)

    assert registry.get_by_name(project.name) is not None
    assert registry.get_by_post(project.post_url) is not None
    assert registry.get_by_github(project.github_url) is not None
    assert registry.get_by_readme(project.readme_url) is not None


def test_duplicate_post_is_rejected(tmp_path) -> None:
    registry = create_registry(tmp_path)

    registry.add(create_project())

    duplicate = create_project(
        name="Another-Project",
        github_url="https://github.com/QeYsAr-Dev/Another-Project",
        readme_url="https://github.com/QeYsAr-Dev/Another-Project/blob/main/README.md",
    )

    try:
        registry.add(duplicate)
        raise AssertionError("Duplicate post was not rejected.")
    except DuplicatePostError:
        pass


def test_duplicate_github_is_rejected(tmp_path) -> None:
    registry = create_registry(tmp_path)

    registry.add(create_project())

    duplicate = create_project(
        name="Another-Project",
        post_url="https://t.me/qeysar_dev/101",
        readme_url="https://github.com/QeYsAr-Dev/Another-Project/blob/main/README.md",
    )

    try:
        registry.add(duplicate)
        raise AssertionError("Duplicate GitHub URL was not rejected.")
    except DuplicateGitHubError:
        pass


def test_duplicate_readme_is_rejected(tmp_path) -> None:
    registry = create_registry(tmp_path)

    registry.add(create_project())

    duplicate = create_project(
        name="Another-Project",
        post_url="https://t.me/qeysar_dev/101",
        github_url="https://github.com/QeYsAr-Dev/Another-Project",
    )

    try:
        registry.add(duplicate)
        raise AssertionError("Duplicate README URL was not rejected.")
    except DuplicateReadmeError:
        pass


def test_url_normalization_detects_duplicates(tmp_path) -> None:
    registry = create_registry(tmp_path)

    registry.add(create_project())

    duplicate = create_project(
        name="Another-Project",
        post_url=" https://t.me/qeysar_dev/100/ ",
        github_url="https://github.com/QeYsAr-Dev/Another-Project",
        readme_url="https://github.com/QeYsAr-Dev/Another-Project/blob/main/README.md",
    )

    try:
        registry.add(duplicate)
        raise AssertionError("Normalized duplicate was not rejected.")
    except DuplicatePostError:
        pass
