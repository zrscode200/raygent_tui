from __future__ import annotations

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .adapters.discovery import SessionDiscovery
from .domain import OperatorSession, TimelineEvent
from .models import RuntimeSnapshot

_SEVERITY_STYLE: dict[str, str] = {
    "info": "green",
    "warning": "yellow",
    "error": "red bold",
}

_STATUS_STYLE: dict[str, str] = {
    "pending": "dim",
    "running": "blue",
    "completed": "bright_blue",
    "done": "green",
    "failed": "red",
    "killed": "red bold",
    "unknown": "dim",
}

_KIND_ICON: dict[str, str] = {
    "session.metadata": "m",
    "message.user": "u",
    "message.assistant": "a",
    "message.system": "s",
    "message.tool": "t",
    "message.other": "o",
    "compact_boundary": "c",
    "content_replacement": "r",
    "tombstone": "x",
    "stream_event": "~",
    "runtime_event": "e",
    "runtime.terminal": "T",
    "runtime.tool_progress": "w",
    "runtime.task_notification": "n",
    "runtime.permission": "p",
}


def _format_time(value: float | str | None) -> str:
    if value is None:
        return "-"
    if isinstance(value, str):
        return value
    rendered = f"{value:.3f}".rstrip("0").rstrip(".")
    return rendered or "0"


def _session_context(mode: str | None, cwd: str | None) -> str:
    return ", ".join(
        part
        for part in (f"mode={mode}" if mode else "", f"cwd={cwd}" if cwd else "")
        if part
    )


def _meta_table(
    rows: list[tuple[str, str]],
    *,
    width: int,
) -> Table:
    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column("key", style="dim", width=min(16, max(8, width // 6)))
    table.add_column("value", overflow="fold")
    for key, value in rows:
        table.add_row(key, value)
    return table


def rich_render_snapshot(
    snapshot: RuntimeSnapshot,
    width: int = 100,
) -> RenderableType:
    width = max(48, width)
    done = sum(1 for task in snapshot.tasks if task.status == "done")
    total = len(snapshot.tasks)
    active_workers = sum(1 for worker in snapshot.workers if worker.status == "running")

    meta = _meta_table(
        [
            ("Workspace", f"{snapshot.workspace.name} ({snapshot.workspace.runtime})"),
            ("Objective", snapshot.objective.title),
            ("Status", snapshot.objective.status),
        ]
        + ([("Summary", snapshot.objective.summary)] if snapshot.objective.summary else []),
        width=width,
    )

    done_bar = "".join(
        ("[green]" if i < done else "[dim]") + "#" + ("[/]" if i >= done - 1 and i >= done else "")
        for i in range(total)
    ) if total else "[dim](none)"

    summary = Text.assemble(
        ("Progress: ", "dim"),
        f"{done_bar} {done}/{total} tasks done\n",
        ("Workers: ", "dim"),
        f"{active_workers} running / {len(snapshot.workers)} total",
    )

    task_table = Table(title="Tasks", box=None, padding=(0, 1), title_style="bold")
    task_table.add_column("Status", style="dim", width=10)
    task_table.add_column("ID", width=12)
    task_table.add_column("Title", overflow="fold")
    task_table.add_column("Detail", overflow="fold")
    if not snapshot.tasks:
        task_table.add_row("(none)", "", "", "")
    for task in snapshot.tasks:
        status_style = _STATUS_STYLE.get(task.status, "")
        owner = f" @{task.owner}" if task.owner else ""
        detail = f" - {task.detail}" if task.detail else ""
        task_table.add_row(
            Text(task.status.upper(), style=status_style),
            task.id,
            task.title + owner,
            detail,
        )

    worker_table = Table(title="Workers", box=None, padding=(0, 1), title_style="bold")
    worker_table.add_column("Status", style="dim", width=10)
    worker_table.add_column("ID", width=12)
    worker_table.add_column("Label", overflow="fold")
    worker_table.add_column("Action", overflow="fold")
    if not snapshot.workers:
        worker_table.add_row("(none)", "", "", "")
    for worker in snapshot.workers:
        status_style = _STATUS_STYLE.get(worker.status, "")
        action = f" - {worker.current_action}" if worker.current_action else ""
        worker_table.add_row(
            Text(worker.status.upper(), style=status_style),
            worker.id,
            worker.label,
            action,
        )

    pending = [q for q in snapshot.pending_questions if q.status == "pending"]
    pending_text = Text()
    if pending:
        for question in pending:
            source = f" [{question.source}]" if question.source else ""
            pending_text.append(f"{question.id}{source} {question.prompt}\n")
    else:
        pending_text.append("(none)\n")

    event_table = Table(title="Recent Events", box=None, padding=(0, 1), title_style="bold")
    event_table.add_column("Time", style="dim", width=10)
    event_table.add_column("Sev", width=7)
    event_table.add_column("Kind", width=21)
    event_table.add_column("Title", overflow="fold")
    event_table.add_column("Detail", overflow="fold")
    if not snapshot.recent_events:
        event_table.add_row("(none)", "", "", "", "")
    for event in snapshot.recent_events[-8:]:
        stamp = _format_time(event.ts) if event.ts else ""
        severity_style = _SEVERITY_STYLE.get(event.severity, "")
        detail = f" - {event.detail}" if event.detail else ""
        event_table.add_row(
            stamp,
            Text(event.severity.upper(), style=severity_style),
            event.kind,
            event.title,
            detail,
        )

    body = Group(
        meta,
        Text(),
        summary,
        Text(),
        task_table,
        Text(),
        worker_table,
        Text(),
        Text("Pending Questions", style="bold"),
        Text(),
        pending_text,
        Text(),
        event_table,
    )

    return Panel(body, title="RAYGENT OPERATOR", width=width)


def rich_render_session_review(
    session: OperatorSession,
    width: int = 100,
    *,
    show_debug: bool = False,
) -> RenderableType:
    width = max(64, width)
    summary = session.summary

    meta_rows: list[tuple[str, str]] = [
        ("Session", f"{summary.label or '(unlabeled)'} [{summary.id}]"),
        ("Source", summary.source),
    ]
    if summary.cwd:
        meta_rows.append(("Cwd", summary.cwd))
    if summary.mode:
        meta_rows.append(("Mode", summary.mode))
    meta_rows.append(("Started", _format_time(summary.started_at)))
    meta_rows.append(("Updated", _format_time(summary.updated_at)))
    meta_rows.append(
        (
            "Counts",
            (
                f"{summary.message_count} messages, "
                f"{summary.compact_boundary_count} compactions, "
                f"{summary.stream_event_count} stream events, "
                f"{summary.content_replacement_count} replacements, "
                f"{summary.tombstone_count} tombstones, "
                f"{summary.warning_count} warnings"
            ),
        )
    )
    if summary.sidechain_agent_ids:
        meta_rows.append(("Sidechains", ", ".join(summary.sidechain_agent_ids)))

    timeline_table = Table(
        title="Timeline", box=None, padding=(0, 1), title_style="bold"
    )
    timeline_table.add_column("Time", style="dim", width=10)
    timeline_table.add_column("Sev", width=7)
    timeline_table.add_column("Kind", width=21)
    timeline_table.add_column("Event", overflow="fold")
    if show_debug:
        timeline_table.add_column("Source", style="dim", overflow="fold")
    if not session.timeline:
        empty = ["(none)", "", "", ""] + ([""] if show_debug else [])
        timeline_table.add_row(*empty)
    for event in session.timeline:
        stamp = _format_time(event.created_at) if event.created_at else ""
        severity_style = _SEVERITY_STYLE.get(event.severity, "")
        agent = f" @{event.agent_id}" if event.agent_id else ""
        detail = f" - {event.detail}" if event.detail else ""
        row = [
            stamp,
            Text(event.severity.upper(), style=severity_style),
            event.kind,
            event.title + agent + detail,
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
            row.append(source)
        timeline_table.add_row(*row)

    warning_text = Text()
    if session.warnings:
        for warning in session.warnings:
            warning_text.append(f"WARNING {warning}\n", style="yellow")
    else:
        warning_text.append("(none)\n")

    body = Group(
        _meta_table(meta_rows, width=width),
        Text(),
        timeline_table,
        Text(),
        Text("Warnings", style="bold"),
        Text(),
        warning_text,
    )

    return Panel(body, title="RAYGENT SESSION REVIEW", width=width)


def rich_render_session_list(
    discovery: SessionDiscovery,
    width: int = 100,
) -> RenderableType:
    width = max(72, width)

    table = Table(
        title="Sessions", box=None, padding=(0, 1), title_style="bold"
    )
    table.add_column("Session", overflow="fold")
    table.add_column("Context", overflow="fold")
    table.add_column("Updated", width=10)
    table.add_column("Msgs", width=5, justify="right")
    table.add_column("Cmps", width=5, justify="right")
    table.add_column("Warn", width=5, justify="right")
    table.add_column("Sidechains", overflow="fold")
    table.add_column("Path", overflow="fold")

    if not discovery.sessions:
        table.add_row("(none)", "", "", "", "", "", "", "")

    for item in discovery.sessions:
        summary = item.summary
        label = f"{summary.label or '(unlabeled)'} [{summary.id}]"
        context = _session_context(summary.mode, summary.cwd) or "-"
        updated = _format_time(summary.updated_at)
        msgs = str(summary.message_count)
        cmps = str(summary.compact_boundary_count)
        warn_text = Text(str(summary.warning_count))
        if summary.warning_count:
            warn_text.stylize("yellow")
        sidechains = (
            ", ".join(summary.sidechain_agent_ids)
            if summary.sidechain_agent_ids
            else ""
        )
        table.add_row(
            label, context, updated, msgs, cmps, warn_text, sidechains,
            str(item.transcript_path),
        )

    warning_text = Text()
    if discovery.warnings:
        for warning in discovery.warnings:
            warning_text.append(f"WARNING {warning}\n", style="yellow")
    else:
        warning_text.append("(none)\n")

    dir_info = Text()
    dir_info.append("Transcript Dir: ", style="dim")
    dir_info.append(f"{discovery.base_dir}\n")
    dir_info.append("Sessions: ", style="dim")
    dir_info.append(f"{len(discovery.sessions)}\n")

    body = Group(
        dir_info,
        Text(),
        table,
        Text(),
        Text("Scanner Warnings", style="bold"),
        Text(),
        warning_text,
    )

    return Panel(body, title="RAYGENT SESSIONS", width=width)
