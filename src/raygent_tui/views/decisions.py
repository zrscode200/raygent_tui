from __future__ import annotations

import asyncio
from dataclasses import dataclass

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Footer, Header, Static

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow


@dataclass(frozen=True)
class _AllowDecision:
    behavior: str = "allow"
    message: str = "operator allowed"
    decision_reason: str = "operator"
    updated_input: object = None


@dataclass(frozen=True)
class _DenyDecision:
    behavior: str = "deny"
    message: str = "operator denied"
    decision_reason: str = "operator"


class DecisionScreen(Screen):
    BINDINGS = [
        Binding("escape", "pop_screen", "Back"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        requests: list[object],
        *,
        label: str | None = None,
        session_id: str = "live",
    ) -> None:
        super().__init__()
        self._requests = list(requests)
        self._label = label
        self._session_id = session_id
        self._active_task: asyncio.Task[None] | None = None
        self._done: bool = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Container(
            Static("Operator Decisions", id="dec-status"),
            ScrollableContainer(
                DataTable(id="dec-audit"),
            ),
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#dec-audit", DataTable)
        table.cursor_type = "row"
        table.add_columns("Time", "Action", "Tool", "Detail")

        self._process_next()

    def on_unmount(self) -> None:
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()

    def _process_next(self) -> None:
        if not self._requests:
            self._done = True
            self.query_one("#dec-status", Static).update(
                "All decisions processed."
            )
            return

        request = self._requests.pop(0)

        async def responder(summary, _request):
            status = self.query_one("#dec-status", Static)

            status.update(f"Decision: {summary.id}")
            loop = asyncio.get_running_loop()
            decision_future: asyncio.Future[object] = loop.create_future()

            def _resolve(decision: object | None) -> None:
                if not decision_future.done():
                    decision_future.set_result(decision or _DenyDecision())

            await self.app.push_screen(
                PermissionDecisionDialog(summary),
                callback=_resolve,
            )
            decision = await decision_future
            audit = self.query_one("#dec-audit", DataTable)
            behavior = getattr(decision, "behavior", "unknown")
            audit.add_row(
                "",
                behavior,
                summary.tool_name or "",
                summary.reason or "",
            )
            return decision

        flow = OperatorPermissionDecisionFlow(
            responder,
            session_id=self._session_id,
            label=self._label,
        )

        async def _ask_and_next():
            try:
                await flow.ask(request)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._active_task = None
                self.query_one("#dec-status", Static).update(
                    f"Decision failed: {exc}"
                )
            else:
                self._active_task = None
                self._process_next()

        self._active_task = asyncio.create_task(_ask_and_next())


class PermissionDecisionDialog(ModalScreen[object]):
    BINDINGS = [
        Binding("a", "allow", "Allow"),
        Binding("d", "deny", "Deny"),
    ]

    def __init__(self, summary: object) -> None:
        super().__init__()
        self._summary = summary

    def compose(self) -> ComposeResult:
        yield Container(
            Static("Permission Required", id="dec-dialog-title"),
            Static(self._prompt_text(), id="dec-dialog-prompt"),
            Static(self._detail_text(), id="dec-dialog-detail"),
            Static("a = allow  |  d = deny", id="dec-dialog-help"),
            id="dec-dialog",
        )

    def action_allow(self) -> None:
        self.dismiss(_AllowDecision())

    def action_deny(self) -> None:
        self.dismiss(_DenyDecision())

    def _prompt_text(self) -> str:
        tool_name = getattr(self._summary, "tool_name", None) or "unknown"
        reason = (
            getattr(self._summary, "reason", "")
            or getattr(self._summary, "prompt", "")
        )
        return f"Tool: {tool_name}\nReason: {reason}"

    def _detail_text(self) -> str:
        detail_lines = []
        tool_input = getattr(self._summary, "tool_input", {})
        if tool_input:
            detail_lines.append(
                "Input: " + ", ".join(f"{k}={v}" for k, v in tool_input.items())
            )
        affected_scope = getattr(self._summary, "affected_scope", "")
        if affected_scope:
            detail_lines.append(f"Scope: {affected_scope}")
        choices = getattr(self._summary, "choices", ())
        if choices:
            detail_lines.append(f"Choices: {', '.join(choices)}")
        return "\n".join(detail_lines) if detail_lines else ""
