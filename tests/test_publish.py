"""Publish tests: a version is required, blocking checks fail the
publish, advisory checks flag without blocking, and results are
recorded on the version row in all outcomes."""

import json
import unittest

from fabrique.checks.registry import Check, CheckRegistry, Severity
from fabrique.errors import InvalidTransition, NoVersion, PublishRejected
from tests.support import add_shot, add_task, make_pipeline, task_row


def passing(context):
    return True, ""


def failing_blocking(context):
    return False, "frame 12 is black"


def failing_advisory(context):
    return False, "naming convention drift"


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.pipeline, self.tmp = make_pipeline(self)
        self.shot = add_shot(self.pipeline)
        self.task = add_task(
            self.pipeline, "layout", task_type="layout", shot_id=self.shot
        )

    def claim_and_start(self):
        self.pipeline.claim(self.task, agent="agent-1")
        self.pipeline.start(self.task)

    def version_row(self):
        return self.pipeline.conn.execute(
            "SELECT * FROM versions WHERE task_id = ?", (self.task,)
        ).fetchone()

    def results(self):
        return json.loads(self.version_row()["check_results"])

    def test_publish_requires_a_version(self):
        with self.assertRaises(NoVersion):
            self.pipeline.publish(self.task, CheckRegistry())

    def test_publish_requires_in_progress(self):
        self.pipeline.claim(self.task, agent="agent-1")
        with self.assertRaises(InvalidTransition):
            self.pipeline.publish(self.task, CheckRegistry())

    def test_blocking_check_fails_the_publish(self):
        registry = CheckRegistry()
        registry.register(
            "layout",
            Check("no-black-frames", Severity.BLOCKING, failing_blocking),
        )
        self.claim_and_start()
        with self.assertRaises(PublishRejected) as cm:
            self.pipeline.publish(self.task, registry)
        self.assertEqual(
            [f.name for f in cm.exception.failures], ["no-black-frames"]
        )
        self.assertEqual(self.version_row()["status"], "rejected")
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "in_progress")
        recorded = self.results()
        self.assertEqual(recorded[0]["name"], "no-black-frames")
        self.assertEqual(recorded[0]["severity"], "blocking")
        self.assertFalse(recorded[0]["passed"])
        self.assertEqual(recorded[0]["detail"], "frame 12 is black")

    def test_advisory_check_flags_without_blocking(self):
        registry = CheckRegistry()
        registry.register(
            "layout", Check("naming", Severity.ADVISORY, failing_advisory)
        )
        self.claim_and_start()
        self.pipeline.publish(self.task, registry)
        self.assertEqual(self.version_row()["status"], "published")
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "review")
        recorded = self.results()
        self.assertEqual(recorded[0]["severity"], "advisory")
        self.assertFalse(recorded[0]["passed"])

    def test_clean_publish_lands_in_review_then_approve_completes(self):
        registry = CheckRegistry()
        registry.register(
            "layout", Check("file-opens", Severity.BLOCKING, passing)
        )
        self.claim_and_start()
        self.pipeline.publish(self.task, registry)
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "review")
        self.pipeline.approve(self.task)
        self.assertEqual(task_row(self.pipeline, self.task)["status"], "done")

    def test_approve_requires_review(self):
        self.claim_and_start()
        with self.assertRaises(InvalidTransition):
            self.pipeline.approve(self.task)

    def test_checks_see_the_workspace(self):
        seen = {}

        def spy(context):
            seen["workspace"] = context.workspace
            seen["task_name"] = context.task["name"]
            return True, ""

        registry = CheckRegistry()
        registry.register("layout", Check("spy", Severity.BLOCKING, spy))
        self.claim_and_start()
        self.pipeline.publish(self.task, registry)
        self.assertEqual(seen["task_name"], "layout")
        self.assertTrue(str(seen["workspace"]).endswith("layout/v001"))

    def test_registry_is_per_task_type(self):
        registry = CheckRegistry()
        registry.register(
            "anim", Check("other", Severity.BLOCKING, failing_blocking)
        )
        self.claim_and_start()
        # no checks registered for "layout": publish succeeds, records []
        self.pipeline.publish(self.task, registry)
        self.assertEqual(self.results(), [])


if __name__ == "__main__":
    unittest.main()
