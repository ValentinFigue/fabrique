"""Status-flow tests: transitions are validated in one place, and the
API-level flow respects them — claim respects dependencies, blocked
tasks name their blocker."""

import unittest

from fabrique.checks.registry import CheckRegistry
from fabrique.errors import DependencyNotDone, FabriqueError, InvalidTransition
from fabrique.core.status import ALLOWED_TRANSITIONS, TaskStatus, validate
from tests.support import add_shot, add_task, make_pipeline, task_row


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

    def test_review_can_send_back_to_in_progress(self):
        validate(1, "review", "in_progress")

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


class FlowTests(unittest.TestCase):
    """The API-level flow, against a real database."""

    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.shot = add_shot(self.pipeline)

    def test_claim_respects_dependencies(self):
        first = add_task(self.pipeline, "layout", shot_id=self.shot)
        second = add_task(self.pipeline, "anim", shot_id=self.shot, deps=[first])
        with self.assertRaises(DependencyNotDone) as cm:
            self.pipeline.claim(second, agent="agent-1")
        self.assertEqual(cm.exception.dependency_id, first)
        self.pipeline.claim(first, agent="agent-1")
        # claimed is not done: the dependent task stays unclaimable
        with self.assertRaises(DependencyNotDone):
            self.pipeline.claim(second, agent="agent-1")

    def test_next_task_hands_out_the_oldest_ready_task(self):
        first = add_task(self.pipeline, "layout", shot_id=self.shot)
        add_task(self.pipeline, "anim", shot_id=self.shot, deps=[first])
        third = add_task(self.pipeline, "lighting", shot_id=self.shot)
        self.assertEqual(self.pipeline.next_task()["id"], first)
        self.pipeline.claim(first, agent="agent-1")
        self.assertEqual(self.pipeline.next_task()["id"], third)
        self.pipeline.claim(third, agent="agent-1")
        self.assertIsNone(self.pipeline.next_task())

    def test_start_requires_a_claimed_task(self):
        task = add_task(self.pipeline, "layout", shot_id=self.shot)
        with self.assertRaises(InvalidTransition):
            self.pipeline.start(task)
        self.pipeline.claim(task, agent="agent-1")
        self.pipeline.start(task)
        self.assertEqual(task_row(self.pipeline, task)["status"], "in_progress")
        with self.assertRaises(InvalidTransition):
            self.pipeline.start(task)

    def test_blocked_task_names_its_blocker(self):
        task = add_task(self.pipeline, "layout", shot_id=self.shot)
        with self.assertRaises(FabriqueError):
            self.pipeline.block(task, "   ")
        self.pipeline.claim(task, agent="agent-1")
        self.pipeline.block(task, "missing reference image")
        row = task_row(self.pipeline, task)
        self.assertEqual(row["status"], "blocked")
        self.assertEqual(row["blocker"], "missing reference image")
        listed = {t["id"]: t for t in self.pipeline.status()}
        self.assertEqual(listed[task]["blocker"], "missing reference image")

    def test_requeue_clears_blocker_and_assignee(self):
        task = add_task(self.pipeline, "layout", shot_id=self.shot)
        self.pipeline.claim(task, agent="agent-1")
        self.pipeline.block(task, "missing reference image")
        self.pipeline.requeue(task)
        row = task_row(self.pipeline, task)
        self.assertEqual(row["status"], "todo")
        self.assertIsNone(row["blocker"])
        self.assertIsNone(row["assignee"])

    def test_requeue_requires_blocked(self):
        task = add_task(self.pipeline, "layout", shot_id=self.shot)
        with self.assertRaises(InvalidTransition):
            self.pipeline.requeue(task)


class FullFlowTests(unittest.TestCase):
    """End to end: claim → start → publish → review → approve → done,
    and only then does the dependent task become claimable."""

    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.shot = add_shot(self.pipeline)

    def test_full_flow_unblocks_the_dependent_task(self):
        first = add_task(self.pipeline, "layout", shot_id=self.shot)
        second = add_task(self.pipeline, "anim", shot_id=self.shot, deps=[first])
        self.pipeline.claim(first, agent="agent-1")
        self.pipeline.start(first)
        self.pipeline.publish(first, CheckRegistry())
        self.assertEqual(task_row(self.pipeline, first)["status"], "review")
        self.pipeline.approve(first)
        self.assertEqual(task_row(self.pipeline, first)["status"], "done")
        self.assertEqual(self.pipeline.next_task()["id"], second)
        self.pipeline.claim(second, agent="agent-1")

    def test_review_can_send_the_task_back_to_in_progress(self):
        task = add_task(self.pipeline, "layout", shot_id=self.shot)
        self.pipeline.claim(task, agent="agent-1")
        self.pipeline.start(task)
        self.pipeline.publish(task, CheckRegistry())
        self.assertEqual(task_row(self.pipeline, task)["status"], "review")
        self.pipeline.send_back(task)
        self.assertEqual(task_row(self.pipeline, task)["status"], "in_progress")
        with self.assertRaises(InvalidTransition):
            self.pipeline.send_back(task)


if __name__ == "__main__":
    unittest.main()
