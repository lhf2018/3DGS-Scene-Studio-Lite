from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


TaskState = Literal["pending", "running", "done", "failed"]


class TaskRecord(BaseModel):
    task_id: str
    status: TaskState = "pending"
    progress: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    ply_url: str | None = None
    error_msg: str | None = None
    queue_position: int | None = None


class UploadResponse(BaseModel):
    task_id: str
    status: TaskState
    sample_profile: str | None = None

