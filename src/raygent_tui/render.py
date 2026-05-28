from __future__ import annotations

from .models import RuntimeSnapshot


def truncate(value: str, width: int) -> str:
    if width <= 0:
        return ""
    if len(value) <= width:
        return value
    if width == 1:
        return "."
    if width <= 3:
        return "." * width
    return value[: width - 3] + "..."


def line(label: str, value: str, width: int) -> str:
    prefix = f"{label}: "
    return truncate(prefix + value, width)


def progress_bar(done: int, total: int, width: int = 18) -> str:
    if total <= 0:
        return "[" + (" " * width) + "]"
    filled = round(width * done / total)
    return "[" + ("#" * filled) + (" " * (width - filled)) + "]"


def render_snapshot(snapshot: RuntimeSnapshot, width: int = 100) -> str:
    width = max(48, width)
    done = sum(1 for task in snapshot.tasks if task.status == "done")
    total = len(snapshot.tasks)
    active_workers = sum(1 for worker in snapshot.workers if worker.status == "running")

    rows: list[str] = []
    rows.append("=" * width)
    rows.append(truncate("RAYGENT OPERATOR", width))
    rows.append("=" * width)
    rows.append(line("Workspace", f"{snapshot.workspace.name} ({snapshot.workspace.runtime})", width))
    rows.append(line("Objective", snapshot.objective.title, width))
    rows.append(line("Status", snapshot.objective.status, width))
    if snapshot.objective.summary:
        rows.append(line("Summary", snapshot.objective.summary, width))
    rows.append(line("Progress", f"{progress_bar(done, total)} {done}/{total} tasks done", width))
    rows.append(line("Workers", f"{active_workers} running / {len(snapshot.workers)} total", width))
    rows.append("")

    rows.append("Tasks")
    rows.append("-" * width)
    for task in snapshot.tasks:
        owner = f" @{task.owner}" if task.owner else ""
        detail = f" - {task.detail}" if task.detail else ""
        rows.append(truncate(f"{task.status.upper():8} {task.id} {task.title}{owner}{detail}", width))
    if not snapshot.tasks:
        rows.append("(none)")
    rows.append("")

    rows.append("Workers")
    rows.append("-" * width)
    for worker in snapshot.workers:
        action = f" - {worker.current_action}" if worker.current_action else ""
        rows.append(truncate(f"{worker.status.upper():8} {worker.id} {worker.label}{action}", width))
    if not snapshot.workers:
        rows.append("(none)")
    rows.append("")

    rows.append("Pending Questions")
    rows.append("-" * width)
    pending = [question for question in snapshot.pending_questions if question.status == "pending"]
    for question in pending:
        source = f" [{question.source}]" if question.source else ""
        rows.append(truncate(f"{question.id}{source} {question.prompt}", width))
    if not pending:
        rows.append("(none)")
    rows.append("")

    rows.append("Recent Events")
    rows.append("-" * width)
    for event in snapshot.recent_events[-8:]:
        stamp = f"{event.ts} " if event.ts else ""
        detail = f" - {event.detail}" if event.detail else ""
        rows.append(truncate(f"{stamp}{event.severity.upper():7} {event.kind}: {event.title}{detail}", width))
    if not snapshot.recent_events:
        rows.append("(none)")
    rows.append("=" * width)
    return "\n".join(rows)
