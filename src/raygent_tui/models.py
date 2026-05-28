from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


Severity = Literal["info", "warning", "error"]
ObjectiveStatus = Literal["idle", "running", "blocked", "complete", "failed"]
TaskStatus = Literal["pending", "active", "blocked", "done", "failed"]
WorkerStatus = Literal["idle", "running", "blocked", "complete", "failed"]
QuestionStatus = Literal["pending", "answered", "dismissed"]


@dataclass(frozen=True)
class Workspace:
    id: str
    name: str
    root: str | None = None
    runtime: str = "demo"


@dataclass(frozen=True)
class Objective:
    id: str
    title: str
    status: ObjectiveStatus
    summary: str = ""
    current_thread_id: str | None = None


@dataclass(frozen=True)
class ThreadSummary:
    id: str
    title: str
    status: ObjectiveStatus
    updated_at: str


@dataclass(frozen=True)
class TaskSummary:
    id: str
    title: str
    status: TaskStatus
    owner: str | None = None
    detail: str = ""


@dataclass(frozen=True)
class WorkerSummary:
    id: str
    label: str
    status: WorkerStatus
    current_action: str = ""


@dataclass(frozen=True)
class PendingQuestion:
    id: str
    prompt: str
    status: QuestionStatus = "pending"
    source: str | None = None


@dataclass(frozen=True)
class RuntimeEvent:
    id: str
    kind: str
    title: str
    detail: str = ""
    severity: Severity = "info"
    ts: str = ""


@dataclass(frozen=True)
class RuntimeSnapshot:
    workspace: Workspace
    objective: Objective
    threads: tuple[ThreadSummary, ...] = ()
    tasks: tuple[TaskSummary, ...] = ()
    workers: tuple[WorkerSummary, ...] = ()
    pending_questions: tuple[PendingQuestion, ...] = ()
    recent_events: tuple[RuntimeEvent, ...] = ()

