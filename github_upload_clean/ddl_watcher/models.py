"""Core data models for ddl-watcher."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

PlatformId = Literal["mooc", "xuexitong", "yuketang"]
TaskType = Literal["homework", "quiz", "exam", "discussion", "peer_review", "courseware", "other"]
TaskStatus = Literal["pending", "submitted", "expired"]


@dataclass(slots=True)
class TaskItem:
    """Represents a single deadline-bearing course task."""

    platform: PlatformId
    raw_id: str
    course_name: str
    title: str
    task_type: TaskType
    deadline: datetime
    status: TaskStatus = "pending"
    url: str = ""

    @property
    def unique_key(self) -> str:
        """Stable identifier across polling runs."""
        return f"{self.platform}:{self.raw_id}"
