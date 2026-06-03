from __future__ import annotations

from typing import Mapping, Protocol

from raygent_tui.domain import OperatorSession, SessionSummary, TimelineEvent


class RaygentRuntimeAdapter(Protocol):
    """Read-only client boundary between Raygent TUI and Raygent runtime facts."""

    def list_sessions(self) -> tuple[SessionSummary, ...]:
        """Return sessions visible through this adapter."""

    def get_session(self, session_id: str) -> OperatorSession:
        """Return a complete-enough operator view for one session."""

    def timeline(self, session_id: str) -> tuple[TimelineEvent, ...]:
        """Return chronological events for one session."""

    def raw_entries(self, session_id: str) -> tuple[Mapping[str, object], ...]:
        """Return underlying Raygent facts for debugger/inspector views."""

