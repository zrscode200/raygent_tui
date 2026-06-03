from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from raygent_tui.adapters.replay import ReplayAdapter
from raygent_tui.domain import SessionSummary


@dataclass(frozen=True)
class DiscoveredSession:
    """One parent Raygent transcript discovered from a transcript directory."""

    summary: SessionSummary
    transcript_path: Path
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionDiscovery:
    """Read-only result of scanning a Raygent transcript base directory."""

    base_dir: Path
    sessions: tuple[DiscoveredSession, ...] = ()
    warnings: tuple[str, ...] = ()


def discover_transcript_sessions(base_dir: str | Path) -> SessionDiscovery:
    """Discover parent Raygent sessions from top-level transcript JSONL files."""

    root = Path(base_dir)
    if not root.exists():
        return SessionDiscovery(base_dir=root)
    if not root.is_dir():
        return SessionDiscovery(base_dir=root, warnings=(f"not a directory: {root}",))

    discovered: list[DiscoveredSession] = []
    warnings: list[str] = []
    try:
        transcript_paths = _parent_transcript_paths(root)
    except OSError as exc:
        return SessionDiscovery(
            base_dir=root,
            warnings=(f"could not scan transcript directory: {exc}",),
        )

    for path in transcript_paths:
        try:
            adapter = ReplayAdapter.from_path(path)
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"{path.name}: could not read transcript: {exc}")
            continue

        summaries = adapter.list_sessions()
        if not summaries:
            warnings.append(f"{path.name}: no sessions found")
            continue

        sidechain_agent_ids = _sidechain_agent_ids(path)
        for summary in summaries:
            summary = _with_sidechain_agent_ids(summary, sidechain_agent_ids)
            discovered.append(
                DiscoveredSession(
                    summary=summary,
                    transcript_path=path,
                    warnings=adapter.get_session(summary.id).warnings,
                )
            )

    return SessionDiscovery(
        base_dir=root,
        sessions=tuple(sorted(discovered, key=_session_sort_key)),
        warnings=tuple(warnings),
    )


def _parent_transcript_paths(root: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            (
                child
                for child in root.iterdir()
                if child.is_file() and child.suffix == ".jsonl"
            ),
            key=lambda path: path.name,
        )
    )


def _sidechain_agent_ids(parent_transcript_path: Path) -> tuple[str, ...]:
    subagents_dir = parent_transcript_path.with_suffix("") / "subagents"
    if not subagents_dir.exists():
        return ()

    agent_ids: list[str] = []
    seen: set[str] = set()
    try:
        paths = tuple(sorted(subagents_dir.glob("agent-*.jsonl")))
    except OSError:
        return ()

    for path in paths:
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        agent_id = _agent_id_from_sidechain_file(path) or _agent_id_from_filename(path.name)
        if agent_id is None or agent_id in seen:
            continue
        seen.add(agent_id)
        agent_ids.append(agent_id)
    return tuple(agent_ids)


def _agent_id_from_sidechain_file(path: Path) -> str | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            decoded = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(decoded, Mapping):
            continue
        agent_id = decoded.get("agent_id")
        if isinstance(agent_id, str):
            return agent_id
    return None


def _agent_id_from_filename(name: str) -> str | None:
    prefix = "agent-"
    suffix = ".jsonl"
    if not name.startswith(prefix) or not name.endswith(suffix):
        return None
    value = name[len(prefix) : -len(suffix)]
    return value or None


def _with_sidechain_agent_ids(
    summary: SessionSummary,
    sidechain_agent_ids: tuple[str, ...],
) -> SessionSummary:
    agent_ids = tuple(sorted({*summary.sidechain_agent_ids, *sidechain_agent_ids}))
    if agent_ids == summary.sidechain_agent_ids:
        return summary
    return SessionSummary(
        id=summary.id,
        source=summary.source,
        label=summary.label,
        cwd=summary.cwd,
        mode=summary.mode,
        started_at=summary.started_at,
        updated_at=summary.updated_at,
        message_count=summary.message_count,
        compact_boundary_count=summary.compact_boundary_count,
        stream_event_count=summary.stream_event_count,
        content_replacement_count=summary.content_replacement_count,
        tombstone_count=summary.tombstone_count,
        sidechain_agent_ids=agent_ids,
        warning_count=summary.warning_count,
    )


def _session_sort_key(session: DiscoveredSession) -> tuple[bool, float, str]:
    updated_at = session.summary.updated_at
    return (updated_at is None, -(updated_at or 0.0), session.summary.id)
