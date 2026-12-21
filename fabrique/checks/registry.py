"""The check registry — publish is verified, not declared.

Each task type declares its checks. A check is a pure function of the
publish context. Blocking checks fail the publish; advisory checks flag
the version for human review without blocking it. Results are recorded
on the version row in all outcomes.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Mapping

from ..dcc.base import DCCAdapter


class Severity(str, Enum):
    BLOCKING = "blocking"
    ADVISORY = "advisory"


@dataclass(frozen=True)
class CheckResult:
    name: str
    severity: Severity
    passed: bool
    detail: str = ""

    def to_dict(self):
        return {
            "name": self.name,
            "severity": self.severity.value,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class CheckContext:
    """What a check may look at: the task, the version, the workspace,
    the shot row (when the task has one), and the DCC adapter (when
    wired). Pure checks ignore the last two."""

    task: Mapping
    version: Mapping
    workspace: Path
    shot: Mapping | None = None
    adapter: DCCAdapter | None = None


@dataclass(frozen=True)
class Check:
    """A named check; fn returns (passed, detail)."""

    name: str
    severity: Severity
    fn: Callable[[CheckContext], tuple[bool, str]]

    def run(self, context):
        passed, detail = self.fn(context)
        return CheckResult(self.name, self.severity, bool(passed), detail)


class CheckRegistry:
    """Maps task types to the checks publish runs for them."""

    def __init__(self):
        self._by_type = {}

    def register(self, task_type, check):
        self._by_type.setdefault(task_type, []).append(check)

    def for_task(self, task_type):
        return list(self._by_type.get(task_type, []))

    def __len__(self):
        return sum(len(checks) for checks in self._by_type.values())
