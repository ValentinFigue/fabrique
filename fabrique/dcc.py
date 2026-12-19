"""The DCC adapter seam.

An adapter exposes four things: scene state, operations, rendering,
versioned save. Defined here before any adapter exists — Blender comes
in slice 3 — so the task graph never learns bpy. The interface is
DCC-agnostic; Blender is the first implementation.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SceneState:
    """A read-only snapshot of the scene an adapter is working on."""

    file_path: str
    frame_start: int
    frame_end: int
    fps: int
    width: int
    height: int
    objects: tuple = ()


@dataclass(frozen=True)
class Operation:
    """A single DCC operation, e.g. Operation("set_frame", {"frame": 12})."""

    type: str
    params: dict = field(default_factory=dict)


class DCCAdapter(ABC):
    """The seam between the task graph and a DCC (Blender, Maya, Houdini)."""

    @abstractmethod
    def scene_state(self):
        """Read the current scene state; return a SceneState."""

    @abstractmethod
    def apply_operation(self, operation):
        """Apply one Operation to the scene."""

    @abstractmethod
    def render_frame(self, frame, output_path):
        """Render one frame to output_path; return the written Path."""

    @abstractmethod
    def save_version(self, path):
        """Save the scene as a new version at path; return the written Path."""
