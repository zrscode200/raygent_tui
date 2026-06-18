from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath, PureWindowsPath

from raygent_tui.product.shell_state import ProductShellState, SessionRow
from raygent_tui.product.theme import (
    RAYGENT_DARK_THEME,
    RaygentTerminalFallbackPolicy,
)


@dataclass(frozen=True, slots=True)
class StatusStripSegment:
    label: str
    value: str = ""
    priority: int = 2

    @property
    def text(self) -> str:
        return f"{self.label} {self.value}" if self.value else self.label


def build_status_strip_segments(
    state: ProductShellState,
    *,
    workspace_label: str | None = None,
    mode_label: str = "",
    preferred_provider_label: str | None = None,
    live_attached: bool = False,
    follow_live: bool = True,
    pending_permission_count: int = 0,
    compact: bool = False,
    fallbacks: RaygentTerminalFallbackPolicy = RAYGENT_DARK_THEME.fallbacks,
) -> tuple[StatusStripSegment, ...]:
    active_session = _active_session(state)
    mode = _mode_label(
        mode_label=mode_label,
        live_attached=live_attached,
        active_session=active_session,
    )
    repo_label = _repo_label(state, active_session, fallbacks=fallbacks)
    model_label = _compact(
        state.provider_model or "model unknown",
        max_length=24 if compact else 34,
        fallbacks=fallbacks,
    )
    status_label = _compact(
        _status_label(state, follow_live=follow_live),
        max_length=20 if compact else fallbacks.status_label_max,
        fallbacks=fallbacks,
    )

    segments: list[StatusStripSegment] = [
        StatusStripSegment("Raygent", priority=0),
        StatusStripSegment(mode, priority=1),
        StatusStripSegment(
            _compact(
                workspace_label or state.workspace_label,
                max_length=20 if compact else 28,
                fallbacks=fallbacks,
            ),
            priority=1,
        ),
        StatusStripSegment("model", model_label, priority=1),
        StatusStripSegment("status", status_label, priority=1),
    ]

    session_id = _compact(
        state.session_id,
        max_length=16 if compact else 24,
        fallbacks=fallbacks,
    )
    if session_id:
        segments.append(StatusStripSegment("session", session_id, priority=2))
    if len(state.sessions) > 1:
        segments.append(
            StatusStripSegment("sessions", str(len(state.sessions)), priority=4)
        )
    if repo_label:
        segments.append(StatusStripSegment("repo", repo_label, priority=2))
    if preferred_provider_label:
        segments.append(
            StatusStripSegment(
                "pref",
                _compact(
                    preferred_provider_label,
                    max_length=18 if compact else 24,
                    fallbacks=fallbacks,
                ),
                priority=3,
            )
        )
    if pending_permission_count:
        unit = "permission" if pending_permission_count == 1 else "permissions"
        segments.append(
            StatusStripSegment(unit, str(pending_permission_count), priority=1)
        )
    usage = _usage_segment(state, active_session, fallbacks=fallbacks)
    if usage is not None:
        segments.append(usage)
    turn_count = len(state.turn_trails)
    if turn_count:
        segments.append(StatusStripSegment("turns", str(turn_count), priority=3))
    caps = _capability_summary(active_session.capabilities if active_session else ())
    if caps:
        segments.append(StatusStripSegment("caps", caps, priority=3))
    if not compact:
        count_parts = (
            f"{len(state.activity)} events",
            f"{len(state.object_navigation)} objects",
        )
        segments.append(StatusStripSegment("seen", ", ".join(count_parts), priority=4))

    max_priority = 2 if compact else 4
    return tuple(segment for segment in segments if segment.priority <= max_priority)


def build_status_strip_text(
    state: ProductShellState,
    *,
    workspace_label: str | None = None,
    mode_label: str = "",
    preferred_provider_label: str | None = None,
    live_attached: bool = False,
    follow_live: bool = True,
    pending_permission_count: int = 0,
    compact: bool = False,
    fallbacks: RaygentTerminalFallbackPolicy = RAYGENT_DARK_THEME.fallbacks,
) -> str:
    segments = build_status_strip_segments(
        state,
        workspace_label=workspace_label,
        mode_label=mode_label,
        preferred_provider_label=preferred_provider_label,
        live_attached=live_attached,
        follow_live=follow_live,
        pending_permission_count=pending_permission_count,
        compact=compact,
        fallbacks=fallbacks,
    )
    return fallbacks.separator.join(segment.text for segment in segments)


def _active_session(state: ProductShellState) -> SessionRow | None:
    return next(
        (row for row in state.sessions if row.session_id == state.session_id),
        state.sessions[0] if state.sessions else None,
    )


def _mode_label(
    *,
    mode_label: str,
    live_attached: bool,
    active_session: SessionRow | None,
) -> str:
    lowered = mode_label.casefold()
    if live_attached or "live" in lowered:
        return "live"
    if "fake" in lowered or "demo" in lowered:
        return "demo"
    if "replay" in lowered:
        return "replay"
    if active_session is not None:
        if active_session.kind == "discovery":
            return "discovery"
        return active_session.kind
    return "demo"


def _status_label(state: ProductShellState, *, follow_live: bool) -> str:
    status = state.status or "ready"
    if status == "running" and follow_live:
        return "running, following"
    if status == "running":
        return "running, paused"
    return status


def _repo_label(
    state: ProductShellState,
    active_session: SessionRow | None,
    *,
    fallbacks: RaygentTerminalFallbackPolicy,
) -> str:
    raw = (
        (active_session.repo if active_session else "")
        or (active_session.cwd if active_session else "")
        or state.repo
    )
    if not raw or raw == "(no repo)":
        return ""
    label = _path_leaf(raw)
    return _compact(label, max_length=28, fallbacks=fallbacks)


def _usage_segment(
    state: ProductShellState,
    active_session: SessionRow | None,
    *,
    fallbacks: RaygentTerminalFallbackPolicy,
) -> StatusStripSegment | None:
    goal = next(
        (
            row
            for row in state.goals
            if row.session_id == state.session_id
            and (row.tokens_used is not None or row.token_budget is not None)
        ),
        None,
    )
    if goal is not None:
        if goal.tokens_used is not None and goal.token_budget is not None:
            return StatusStripSegment(
                "usage",
                f"{goal.tokens_used}/{goal.token_budget}",
                priority=2,
            )
        value = goal.tokens_used if goal.tokens_used is not None else goal.token_budget
        return StatusStripSegment("usage", str(value), priority=2)

    context_profile = _metadata_value(
        active_session.metadata if active_session else (),
        "context_profile",
    )
    if isinstance(context_profile, str) and context_profile:
        return StatusStripSegment(
            "ctx",
            _compact(context_profile, max_length=18, fallbacks=fallbacks),
            priority=2,
        )
    return None


def _capability_summary(capabilities: tuple[str, ...]) -> str:
    if not capabilities:
        return ""
    labels: list[str] = []
    mapping = (
        ("prompt.submit", "prompt"),
        ("turn.abort", "abort"),
        ("permission.decide", "permission"),
        ("transcript.search", "transcript"),
        ("task_output.inspect", "output"),
        ("goal.action", "goal"),
        ("runtime.identity", "runtime"),
        ("session.open", "open"),
    )
    for capability, label in mapping:
        if capability in capabilities:
            labels.append(label)
    for capability in capabilities:
        if len(labels) >= 4:
            break
        label = capability.split(".", 1)[0]
        if label not in labels:
            labels.append(label)
    suffix = (
        f"+{len(capabilities) - len(labels)}"
        if len(capabilities) > len(labels)
        else ""
    )
    return "+".join(labels) + suffix


def _metadata_value(
    metadata: tuple[tuple[str, object], ...],
    key: str,
) -> object | None:
    return next((value for item_key, value in metadata if item_key == key), None)


def _path_leaf(raw: str) -> str:
    if "/" in raw:
        return PurePath(raw).name
    if "\\" in raw:
        return PureWindowsPath(raw).name
    return raw


def _compact(
    text: str,
    *,
    max_length: int,
    fallbacks: RaygentTerminalFallbackPolicy,
) -> str:
    value = " ".join(str(text).split())
    if len(value) <= max_length:
        return value
    if max_length <= len(fallbacks.ellipsis):
        return fallbacks.ellipsis[:max_length]
    cutoff = max_length - len(fallbacks.ellipsis)
    return f"{value[:cutoff]}{fallbacks.ellipsis}"
