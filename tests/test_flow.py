from bot.states import BotState, ProjectFlowStates


def test_required_business_states_exist() -> None:
    expected = {
        "WAITING_FOR_POST",
        "POST_CONFIRMED",
        "WAITING_FOR_GITHUB",
        "GITHUB_CONFIRMED",
        "WAITING_FOR_README",
        "README_CONFIRMED",
        "UPDATING_POST",
        "COMPLETED",
    }

    assert {state.value for state in BotState} == expected


def test_fsm_states_exist() -> None:
    assert ProjectFlowStates.waiting_for_post
    assert ProjectFlowStates.waiting_for_github
    assert ProjectFlowStates.waiting_for_readme
    assert ProjectFlowStates.waiting_for_confirmation


def test_fsm_state_names_are_unique() -> None:
    states = [
        ProjectFlowStates.waiting_for_post,
        ProjectFlowStates.waiting_for_github,
        ProjectFlowStates.waiting_for_readme,
        ProjectFlowStates.waiting_for_confirmation,
    ]

    assert len(set(states)) == 4
