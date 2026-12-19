"""Status-flow tests: transitions are validated in one place."""

import unittest

from fabrique.errors import InvalidTransition
from fabrique.status import ALLOWED_TRANSITIONS, TaskStatus, validate


class ValidateTests(unittest.TestCase):
    def test_forward_flow_is_allowed(self):
        flow = ["todo", "claimed", "in_progress", "review", "done"]
        for current, target in zip(flow, flow[1:]):
            validate(1, current, target)  # must not raise

    def test_blocked_is_reachable_from_any_state(self):
        for status in TaskStatus:
            validate(1, status.value, "blocked")

    def test_blocked_requeues_to_todo(self):
        validate(1, "blocked", "todo")

    def test_every_allowed_transition_is_in_the_table(self):
        for current, targets in ALLOWED_TRANSITIONS.items():
            for target in targets:
                validate(1, current.value, target.value)

    def test_skipping_a_state_is_refused(self):
        for current, target in [
            ("todo", "in_progress"),
            ("todo", "review"),
            ("todo", "done"),
            ("claimed", "review"),
            ("claimed", "done"),
            ("in_progress", "done"),
            ("review", "todo"),
            ("done", "todo"),
            ("blocked", "done"),
        ]:
            with self.assertRaises(InvalidTransition, msg=f"{current} → {target}"):
                validate(1, current, target)

    def test_unknown_status_is_refused(self):
        with self.assertRaises(ValueError):
            validate(1, "todo", "archived")


if __name__ == "__main__":
    unittest.main()
