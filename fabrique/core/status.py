"""The task status flow, validated in one place.

todo → claimed → in_progress → review → done, any state → blocked,
blocked → todo (re-queue). The API in api.py is the only writer; every
transition goes through validate() here.
"""

from enum import Enum

from ..errors import InvalidTransition


class TaskStatus(str, Enum):
    TODO = "todo"
    CLAIMED = "claimed"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    DONE = "done"
    BLOCKED = "blocked"


ALLOWED_TRANSITIONS = {
    TaskStatus.TODO: {TaskStatus.CLAIMED, TaskStatus.BLOCKED},
    TaskStatus.CLAIMED: {TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED},
    TaskStatus.IN_PROGRESS: {TaskStatus.REVIEW, TaskStatus.BLOCKED},
    TaskStatus.REVIEW: {TaskStatus.DONE, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED},
    TaskStatus.DONE: {TaskStatus.BLOCKED},
    TaskStatus.BLOCKED: {TaskStatus.TODO, TaskStatus.BLOCKED},
}


def validate(task_id, current, target):
    """Raise InvalidTransition unless current → target is allowed."""
    current = TaskStatus(current)
    target = TaskStatus(target)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransition(task_id, current.value, target.value)
