from .q_learning import q_agent
from .state_builder import build_state


def select_action(event):
    state = build_state(event)
    return q_agent.choose_action(state)


def apply_reward(prev_event, action, outcome):
    """
    outcome:
    - success (attacker fooled)
    - repeat_attack
    - false_positive
    """

    reward_map = {
        "success": 5,
        "repeat_attack": 3,
        "false_positive": -5
    }

    reward = reward_map.get(outcome, 0)
    prev_state = build_state(prev_event)
    next_state = prev_state  # simplified for now
    q_agent.update(prev_state, action, reward, next_state)
