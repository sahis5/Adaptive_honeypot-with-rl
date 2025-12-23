import json
import os
from collections import defaultdict

Q_PATH = "./backend/data/q_table.json"

ACTIONS = [
    "allow",
    "redirect_honeypot",
    "delay",
    "fake_error",
    "block"
]

ALPHA = 0.2
GAMMA = 0.9
EPSILON = 0.1


class QLearning:
    def __init__(self):
        self.q = defaultdict(lambda: {a: 0.0 for a in ACTIONS})
        self.load()

    def load(self):
        if os.path.exists(Q_PATH):
            with open(Q_PATH, "r") as f:
                self.q.update(json.load(f))

    def save(self):
        with open(Q_PATH, "w") as f:
            json.dump(self.q, f)

    def choose_action(self, state):
        import random
        if random.random() < EPSILON:
            return random.choice(ACTIONS)
        return max(self.q[state], key=self.q[state].get)

    def update(self, state, action, reward, next_state):
        old = self.q[state][action]
        future = max(self.q[next_state].values())
        self.q[state][action] = old + ALPHA * (reward + GAMMA * future - old)
        self.save()


q_agent = QLearning()
