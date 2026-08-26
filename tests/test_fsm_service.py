from bot.services.fsm_service import (
    clear_persistent_state,
    save_current_state,
    save_github_data,
    save_post_data,
    save_readme_data,
)


def test_fsm_service_exports() -> None:
    assert callable(save_current_state)
    assert callable(save_post_data)
    assert callable(save_github_data)
    assert callable(save_readme_data)
    assert callable(clear_persistent_state)
