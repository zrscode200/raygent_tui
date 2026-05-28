from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol

from .models import RuntimeEvent, RuntimeSnapshot


@dataclass(frozen=True)
class RuntimeCommand:
    name: str
    target_id: str | None = None
    payload: dict[str, object] | None = None


class RuntimeClient(Protocol):
    """Minimal operator-client boundary for a Raygent runtime adapter."""

    def snapshot(self) -> RuntimeSnapshot:
        """Return a cheap, complete-enough view for rendering."""

    def events(self, after_id: str | None = None) -> Iterable[RuntimeEvent]:
        """Return events after a stable event id."""

    def dispatch(self, command: RuntimeCommand) -> RuntimeEvent:
        """Send an explicit operator command and return a receipt event."""

