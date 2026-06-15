from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from inspect import isawaitable
from typing import Literal

from textual import events
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import Footer, Header, Input, Static

from raygent_tui.product.commands import (
    AbortTurnCommand,
    ProductCommand,
    SubmitPromptCommand,
)
from raygent_tui.product.fake_gateway import default_fake_events
from raygent_tui.product.events import ProductEvent
from raygent_tui.product.shell_state import (
    ObjectDetail,
    ProductShellState,
    SearchMatch,
    ShellSearchResult,
    build_shell_state,
    search_shell_state,
    select_shell_object,
)


class ProductShellCommandRunner:
    """Append product-gateway command results into shell state."""

    def __init__(
        self,
        *,
        gateway: object,
        events: tuple[ProductEvent, ...] = (),
    ) -> None:
        self.gateway = gateway
        self.events = events
        self.state = build_shell_state(events)

    async def submit_prompt(
        self,
        prompt: str,
        *,
        cwd: str | None = None,
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = SubmitPromptCommand(
            command_id=f"prompt-{seq:03d}",
            prompt=prompt,
            session_id=self.state.session_id,
            cwd=cwd,
        )
        return await self.handle_command(command, seq_start=seq)

    async def abort_turn(
        self,
        *,
        reason: str = "operator requested abort",
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = AbortTurnCommand(
            command_id=f"abort-{seq:03d}",
            session_id=self.state.session_id,
            reason=reason,
        )
        return await self.handle_command(command, seq_start=seq)

    async def handle_command(
        self,
        command: ProductCommand,
        *,
        seq_start: int | None = None,
    ) -> tuple[ProductEvent, ...]:
        handle_command = getattr(self.gateway, "handle_command", None)
        if not callable(handle_command):
            raise TypeError("product gateway must expose handle_command(...)")

        result = handle_command(
            command,
            seq_start=seq_start or _next_event_seq(self.events),
        )
        if isawaitable(result):
            result = await result
        returned = tuple(result)
        self.events = (*self.events, *returned)
        self.state = build_shell_state(self.events)
        return returned


ReplayCommandStatus = Literal["ok", "error"]


@dataclass(frozen=True)
class ReplayShellCommandResult:
    command: str
    status: ReplayCommandStatus
    detail: str
    state: ProductShellState
    matches: tuple[SearchMatch, ...] = ()
    export_payload: Mapping[str, object] | None = None


class SelectableRow(Static):
    """Display row carrying a stable product object id for selection."""

    can_focus = True

    def __init__(
        self,
        content: str,
        *,
        object_id: str,
        classes: str | None = None,
    ) -> None:
        row_classes = "selectable" if classes is None else f"selectable {classes}"
        super().__init__(content, classes=row_classes, markup=False)
        self.selection_object_id = object_id


class RenewedProductApp(App[None]):
    CSS = """
    Screen {
        background: #111318;
        color: #edf2f7;
    }

    #workspace {
        height: 1fr;
    }

    #status-rule {
        height: 3;
        padding: 0 1;
        background: #1d2430;
        border-bottom: solid #4f7cff;
    }

    #body {
        height: 1fr;
    }

    #sessions {
        width: 30;
        padding: 1;
        border-right: solid #2d3648;
        background: #151a22;
    }

    #transcript {
        width: 1fr;
        padding: 1 2;
    }

    #activity {
        width: 34;
        padding: 1;
        border-left: solid #2d3648;
        background: #151a22;
    }

    #inspector {
        height: 7;
        padding: 0 2;
        border-top: solid #2d3648;
        background: #10151d;
    }

    #composer {
        height: 3;
        margin: 0 1 1 1;
    }

    .section-title {
        color: #8fb3ff;
    }

    .muted {
        color: #9aa8bb;
    }

    .selectable {
        padding: 0 1;
        border-left: solid #2d3648;
    }

    .selectable:hover {
        background: #202838;
    }

    .selected {
        background: #253247;
        border-left: solid #8fb3ff;
    }
    """

    BINDINGS = [("q", "quit", "Quit")]

    def __init__(
        self,
        state: ProductShellState | None = None,
        *,
        events: tuple[ProductEvent, ...] | None = None,
        gateway: object | None = None,
        mode_label: str = "fake gateway",
        search_query: str | None = None,
    ) -> None:
        if state is not None and events is not None:
            raise ValueError("pass either state or events, not both")
        if state is not None and gateway is not None:
            raise ValueError("pass events, not prebuilt state, with a live gateway")
        super().__init__()
        resolved_events = events if events is not None else default_fake_events()
        self.command_runner = (
            ProductShellCommandRunner(gateway=gateway, events=resolved_events)
            if gateway is not None
            else None
        )
        self.base_state = (
            self.command_runner.state
            if self.command_runner is not None
            else state or build_shell_state(resolved_events)
        )
        self.search_query = search_query or ""
        self.search_result: ShellSearchResult = search_shell_state(
            self.base_state,
            self.search_query,
        )
        self.state = self.search_result.state
        self.mode_label = mode_label

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Container(id="workspace"):
            yield Static(self._status_text(), id="status-rule", markup=False)
            with Horizontal(id="body"):
                with Vertical(id="sessions"):
                    yield Static("Sessions", classes="section-title")
                    if self.state.sessions:
                        for row in self.state.sessions:
                            yield SelectableRow(
                                f"{row.title}\n"
                                f"{row.repo}\n"
                                f"{row.provider_model} | {row.session_id}\n",
                                object_id=row.session_id,
                                classes=self._selection_class(row.session_id),
                            )
                    else:
                        yield Static("No sessions discovered.", classes="muted")
                with VerticalScroll(id="transcript"):
                    yield Static("Transcript", classes="section-title")
                    for row in self.state.transcript:
                        prefix = "You" if row.role == "user" else "Raygent"
                        suffix = " streaming" if row.streaming else ""
                        yield SelectableRow(
                            f"{prefix}{suffix} [{row.object_id}]\n{row.text}\n",
                            object_id=row.object_id,
                            classes=self._selection_class(row.object_id),
                        )
                with Vertical(id="activity"):
                    yield Static("Live Activity", classes="section-title")
                    for row in self.state.activity:
                        yield SelectableRow(
                            f"{row.label}\n{row.detail}\n",
                            object_id=row.object_id,
                            classes=f"{row.tone} {self._selection_class(row.object_id)}",
                        )
            with Vertical(id="inspector"):
                yield Static(self.state.inspector_title, classes="section-title")
                for line in self.state.inspector_lines:
                    yield SelectableRow(
                        line,
                        object_id=self.state.selected_object_id or "",
                        classes="muted inspector-detail",
                    )
            yield Input(
                placeholder=self._composer_placeholder(),
                id="composer",
            )
        yield Footer()

    def select_object(self, object_id: str | None) -> bool:
        self.base_state = select_shell_object(self.base_state, object_id)
        self._apply_search()
        if self.is_mounted:
            self.refresh(recompose=True)
        return self.state.selected_object_id == object_id

    def set_search_query(self, query: str | None) -> ShellSearchResult:
        self.search_query = query or ""
        self._apply_search()
        if self.is_mounted:
            self.refresh(recompose=True)
        return self.search_result

    def execute_replay_command(self, text: str) -> ReplayShellCommandResult:
        raw = text.strip()
        if raw in {"/sessions", "sessions"}:
            return ReplayShellCommandResult(
                command="sessions",
                status="ok",
                detail=_sessions_detail(self.base_state),
                state=self.state,
            )
        if raw.startswith("/search "):
            query = raw.removeprefix("/search ").strip()
            result = self.set_search_query(query)
            return ReplayShellCommandResult(
                command="search",
                status="ok",
                detail=f"{result.match_count} match(es)",
                state=self.state,
                matches=result.matches,
            )
        if raw == "/search":
            return ReplayShellCommandResult(
                command="search",
                status="error",
                detail="usage: /search <query>",
                state=self.state,
            )
        if raw in {"/reset", "/replay reset", "reset"}:
            self.base_state = select_shell_object(self.base_state, None)
            self.search_query = ""
            self._apply_search()
            if self.is_mounted:
                self.refresh(recompose=True)
            return ReplayShellCommandResult(
                command="reset",
                status="ok",
                detail="replay selection and filters cleared",
                state=self.state,
            )
        if raw in {"/export", "/export selected", "export"}:
            detail = self.state.selected_detail
            if detail is None:
                return ReplayShellCommandResult(
                    command="export",
                    status="error",
                    detail="select a replay object before exporting",
                    state=self.state,
                )
            return ReplayShellCommandResult(
                command="export",
                status="ok",
                detail=f"exported {detail.kind}: {detail.object_id}",
                state=self.state,
                export_payload=_selected_object_export_payload(detail),
            )
        return ReplayShellCommandResult(
            command="unknown",
            status="error",
            detail=(
                "replay commands: /sessions, /search <query>, /export, /reset; "
                "live prompt submit remains staged"
            ),
            state=self.state,
        )

    async def execute_composer_command(self, text: str) -> ReplayShellCommandResult:
        raw = text.strip()
        if not raw:
            return ReplayShellCommandResult(
                command="empty",
                status="ok",
                detail="empty composer input ignored",
                state=self.state,
            )
        if self.command_runner is None:
            return self.execute_replay_command(raw)

        if raw in {"/abort", "abort"}:
            await self.command_runner.abort_turn()
            detail = "abort requested"
            command = "abort"
        else:
            await self.command_runner.submit_prompt(raw)
            detail = "prompt submitted"
            command = "prompt"
        self.base_state = self.command_runner.state
        self._apply_search()
        if self.is_mounted:
            self.refresh(recompose=True)
        return ReplayShellCommandResult(
            command=command,
            status="ok",
            detail=detail,
            state=self.state,
        )

    def on_click(self, event: events.Click) -> None:
        object_id = getattr(event.widget, "selection_object_id", None)
        if object_id:
            self.select_object(object_id)
            event.stop()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        await self.execute_composer_command(event.value)
        event.input.value = ""
        event.stop()

    def _status_text(self) -> str:
        return (
            f"{self.state.title} [{self.mode_label}]\n"
            f"{self.state.repo} | {self.state.provider_model} | "
            f"{self.state.status} | diagnostics {self.state.diagnostic_count}"
        )

    def _selection_class(self, object_id: str) -> str:
        return "selected" if self.state.selected_object_id == object_id else ""

    def _apply_search(self) -> None:
        self.search_result = search_shell_state(self.base_state, self.search_query)
        self.state = self.search_result.state

    def _composer_placeholder(self) -> str:
        if self.command_runner is not None:
            return "Message Raygent, or type /abort"
        return "Replay commands: /sessions, /search <query>, /export, /reset"


def run_renewed_product_shell(
    *,
    state: ProductShellState | None = None,
    events: tuple[ProductEvent, ...] | None = None,
    gateway: object | None = None,
    mode_label: str = "fake gateway",
) -> int:
    RenewedProductApp(
        state=state,
        events=events,
        gateway=gateway,
        mode_label=mode_label,
    ).run()
    return 0


def _next_event_seq(events: tuple[ProductEvent, ...]) -> int:
    if not events:
        return 1
    return max(event.seq for event in events) + 1


def _sessions_detail(state: ProductShellState) -> str:
    if not state.sessions:
        return "0 session(s)"
    labels = ", ".join(row.title for row in state.sessions[:5])
    suffix = "" if len(state.sessions) <= 5 else f", +{len(state.sessions) - 5} more"
    return f"{len(state.sessions)} session(s): {labels}{suffix}"


def _selected_object_export_payload(detail: ObjectDetail) -> dict[str, object]:
    return {
        "schema": "raygent_tui.selected_object_export.v1",
        "type": detail.kind,
        "object": {
            "id": detail.object_id,
            "kind": detail.kind,
            "title": detail.title,
            "event_id": detail.event_id,
            "details": list(detail.lines),
        },
    }


__all__ = [
    "ProductShellCommandRunner",
    "ReplayShellCommandResult",
    "RenewedProductApp",
    "SelectableRow",
    "run_renewed_product_shell",
]
