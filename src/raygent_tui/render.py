from __future__ import annotations

from .adapters.discovery import SessionDiscovery
from .domain import OperatorSession, TimelineEvent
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


def render_session_review(
    session: OperatorSession,
    width: int = 100,
    *,
    show_debug: bool = False,
) -> str:
    """Render a read-only transcript review from Raygent replay data."""

    width = max(64, width)
    summary = session.summary

    rows: list[str] = []
    rows.append("=" * width)
    rows.append(truncate("RAYGENT SESSION REVIEW", width))
    rows.append("=" * width)
    rows.append(line("Session", f"{summary.label or '(unlabeled)'} [{summary.id}]", width))
    rows.append(line("Source", summary.source, width))
    if summary.cwd:
        rows.append(line("Cwd", summary.cwd, width))
    if summary.mode:
        rows.append(line("Mode", summary.mode, width))
    rows.append(line("Started", _format_time(summary.started_at), width))
    rows.append(line("Updated", _format_time(summary.updated_at), width))
    rows.append(
        line(
            "Counts",
            (
                f"{summary.message_count} messages, "
                f"{summary.compact_boundary_count} compactions, "
                f"{summary.stream_event_count} stream events, "
                f"{summary.content_replacement_count} replacements, "
                f"{summary.tombstone_count} tombstones, "
                f"{summary.warning_count} warnings"
            ),
            width,
        )
    )
    if summary.sidechain_agent_ids:
        rows.append(line("Sidechains", ", ".join(summary.sidechain_agent_ids), width))
    rows.append("")

    rows.append("Timeline")
    rows.append("-" * width)
    for event in session.timeline:
        rows.extend(_render_timeline_event(event, width=width, show_debug=show_debug))
    if not session.timeline:
        rows.append("(none)")
    rows.append("")

    rows.append("Warnings")
    rows.append("-" * width)
    for warning in session.warnings:
        rows.append(truncate(f"WARNING {warning}", width))
    if not session.warnings:
        rows.append("(none)")
    rows.append("=" * width)
    return "\n".join(rows)


def render_session_list(discovery: SessionDiscovery, width: int = 100) -> str:
    """Render a compact workspace list from discovered Raygent transcripts."""

    width = max(72, width)
    rows: list[str] = []
    rows.append("=" * width)
    rows.append(truncate("RAYGENT SESSIONS", width))
    rows.append("=" * width)
    rows.append(line("Transcript Dir", str(discovery.base_dir), width))
    rows.append(line("Sessions", str(len(discovery.sessions)), width))
    rows.append("")

    rows.append("Sessions")
    rows.append("-" * width)
    for item in discovery.sessions:
        summary = item.summary
        label = summary.label or "(unlabeled)"
        rows.append(line("Session", f"{label} [{summary.id}]", width))
        context = _session_context(summary.mode, summary.cwd)
        if context:
            rows.append(line("Context", context, width))
        rows.append(
            line(
                "Times",
                f"started={_format_time(summary.started_at)}, updated={_format_time(summary.updated_at)}",
                width,
            )
        )
        rows.append(
            line(
                "Counts",
                (
                    f"{summary.message_count} messages, "
                    f"{summary.compact_boundary_count} compactions, "
                    f"{summary.stream_event_count} stream events, "
                    f"{summary.warning_count} warnings"
                ),
                width,
            )
        )
        if summary.sidechain_agent_ids:
            rows.append(line("Sidechains", ", ".join(summary.sidechain_agent_ids), width))
        rows.append(line("Path", str(item.transcript_path), width))
        rows.append("")
    if not discovery.sessions:
        rows.append("(none)")
        rows.append("")

    rows.append("Scanner Warnings")
    rows.append("-" * width)
    for warning in discovery.warnings:
        rows.append(truncate(f"WARNING {warning}", width))
    if not discovery.warnings:
        rows.append("(none)")
    rows.append("=" * width)
    return "\n".join(rows)


def _render_timeline_event(
    event: TimelineEvent,
    *,
    width: int,
    show_debug: bool,
) -> list[str]:
    stamp = _format_time(event.created_at).rjust(10)
    agent = f" @{event.agent_id}" if event.agent_id else ""
    detail = f" - {event.detail}" if event.detail else ""
    rendered = [
        truncate(
            f"{stamp} {event.severity.upper():7} {event.kind:<21} {event.title}{agent}{detail}",
            width,
        )
    ]
    if show_debug:
        source = ", ".join(
            part
            for part in (
                f"source_type={event.source_type}" if event.source_type else "",
                f"source_id={event.source_id}" if event.source_id else "",
            )
            if part
        )
        if source:
            rendered.append(truncate(f"{'':>10} DEBUG   {source}", width))
    return rendered


def _format_time(value: float | None) -> str:
    if value is None:
        return "-"
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"


def _session_context(mode: str | None, cwd: str | None) -> str:
    return ", ".join(
        part
        for part in (
            f"mode={mode}" if mode else "",
            f"cwd={cwd}" if cwd else "",
        )
        if part
    )
