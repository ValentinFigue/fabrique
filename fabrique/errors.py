"""Error types for the fabrique API."""


class FabriqueError(Exception):
    """Base class for all fabrique errors."""


class NotFound(FabriqueError):
    """A row the API was asked for does not exist."""


class DependencyNotDone(FabriqueError):
    """A task cannot be claimed while a dependency is unfinished."""

    def __init__(self, task_id, dependency_id):
        self.task_id = task_id
        self.dependency_id = dependency_id
        super().__init__(
            f"task {task_id} depends on task {dependency_id}, which is not done"
        )


class InvalidTransition(FabriqueError):
    """A status transition is not allowed by the flow."""

    def __init__(self, task_id, current, target):
        self.task_id = task_id
        self.current = current
        self.target = target
        super().__init__(f"task {task_id}: cannot move from {current} to {target}")


class NoVersion(FabriqueError):
    """Publish was attempted on a task that has no version."""


class PlanError(FabriqueError):
    """A plan file is invalid or conflicts with the database."""


class PublishRejected(FabriqueError):
    """Blocking checks failed; the publish is refused."""

    def __init__(self, task_id, failures):
        self.task_id = task_id
        self.failures = failures
        names = ", ".join(failure.name for failure in failures)
        super().__init__(f"task {task_id}: blocking checks failed: {names}")
