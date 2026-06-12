from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, ScrollableContainer
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, DataTable, Footer, Header, Static

from raygent_tui.adapters.permissions import (
    OperatorAllowDecision,
    OperatorDenyDecision,
    OperatorPermissionDecisionFlow,
)


@dataclass(frozen=True)
class PermissionDialogChoice:
    choice_id: str
    label: str
    decision: object | None
    supported: bool = True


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
                    decision_future.set_result(decision or OperatorDenyDecision())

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
        self._choices = _permission_dialog_choices(summary)

    def compose(self) -> ComposeResult:
        yield Container(
            Static("Permission Required", id="dec-dialog-title"),
            Static(self._prompt_text(), id="dec-dialog-prompt"),
            Static(self._detail_text(), id="dec-dialog-detail"),
            *(
                Button(
                    choice.label,
                    id=choice.choice_id,
                    disabled=not choice.supported,
                    classes="dec-dialog-choice",
                )
                for choice in self._choices
            ),
            Static(
                "a = allow  |  d = deny  |  click a supported choice",
                id="dec-dialog-help",
            ),
            id="dec-dialog",
        )

    def action_allow(self) -> None:
        self.dismiss(OperatorAllowDecision())

    def action_deny(self) -> None:
        self.dismiss(OperatorDenyDecision())

    def on_button_pressed(self, event: Button.Pressed) -> None:
        choice = next(
            (
                item
                for item in self._choices
                if item.choice_id == event.button.id
            ),
            None,
        )
        if choice is None or not choice.supported:
            return
        self.dismiss(choice.decision)
        event.stop()

    def on_key(self, event: events.Key) -> None:
        if not event.key.isdigit() or event.key == "0":
            return
        index = int(event.key) - 1
        suggestions = [
            choice
            for choice in self._choices
            if choice.choice_id.startswith("dec-dialog-choice-suggestion-")
        ]
        if index >= len(suggestions):
            return
        choice = suggestions[index]
        if not choice.supported:
            return
        self.dismiss(choice.decision)
        event.stop()

    def _prompt_text(self) -> str:
        tool_name = getattr(self._summary, "tool_name", None) or "unknown"
        reason = (
            getattr(self._summary, "reason", "")
            or getattr(self._summary, "prompt", "")
        )
        return f"Tool: {tool_name}\nReason: {reason}"

    def _detail_text(self) -> str:
        detail_lines = []
        input_summary = _safe_permission_input_summary(
            getattr(self._summary, "tool_input", {})
        )
        if input_summary:
            detail_lines.append(f"Input: {input_summary}")
        affected_scope = getattr(self._summary, "affected_scope", "")
        if affected_scope:
            detail_lines.append(f"Scope: {affected_scope}")
        suggestion_count = sum(
            1
            for choice in self._choices
            if choice.choice_id.startswith("dec-dialog-choice-suggestion-")
        )
        if suggestion_count:
            detail_lines.append(f"Suggestions: {suggestion_count}")
        return "\n".join(detail_lines) if detail_lines else ""


def _permission_dialog_choices(summary: object) -> tuple[PermissionDialogChoice, ...]:
    choices: list[PermissionDialogChoice] = [
        PermissionDialogChoice(
            choice_id="dec-dialog-choice-allow",
            label="Allow",
            decision=OperatorAllowDecision(),
        ),
        PermissionDialogChoice(
            choice_id="dec-dialog-choice-deny",
            label="Deny",
            decision=OperatorDenyDecision(),
        ),
    ]
    suggestion_index = 0
    for raw_label in getattr(summary, "choices", ()) or ():
        label = str(raw_label)
        normalized = label.strip().lower()
        if normalized in {"allow", "deny"}:
            continue
        if _is_bypass_permission_choice(label):
            continue
        supported = _is_supported_permission_suggestion(label)
        rendered_label = (
            f"{suggestion_index + 1}. {label}"
            if supported
            else f"{suggestion_index + 1}. Staged: {label}"
        )
        decision = None
        if supported:
            decision = OperatorAllowDecision(
                decision_reason="operator selected permission suggestion",
                tool_use_id=getattr(summary, "source_id", None),
                accept_feedback=label,
            )
        choices.append(
            PermissionDialogChoice(
                choice_id=f"dec-dialog-choice-suggestion-{suggestion_index}",
                label=rendered_label,
                decision=decision,
                supported=supported,
            )
        )
        suggestion_index += 1
    return tuple(choices)


def _is_supported_permission_suggestion(label: str) -> bool:
    normalized = label.strip().lower()
    return normalized.startswith(
        (
            "add allow rule:",
            "add ask rule:",
            "add deny rule:",
            "replace allow rule:",
            "replace ask rule:",
            "replace deny rule:",
            "remove allow rule:",
            "remove ask rule:",
            "remove deny rule:",
            "set mode ",
            "add directory:",
            "remove directory:",
        )
    )


def _is_bypass_permission_choice(label: str) -> bool:
    return "bypasspermissions" in label.replace("_", "").lower()


def _safe_permission_input_summary(tool_input: object) -> str:
    if not isinstance(tool_input, Mapping):
        return ""
    safe_keys = ("path", "file_path", "filepath", "cwd", "name")
    for key in safe_keys:
        value = tool_input.get(key)
        if value is not None:
            return f"{key}={_short_safe_value(value)}"
    visible_keys = [
        str(key)
        for key in sorted(tool_input.keys(), key=str)
        if str(key).lower()
        not in {
            "body",
            "command",
            "content",
            "message",
            "prompt",
            "repr",
            "text",
            "updated_input",
            "value",
        }
    ]
    if visible_keys:
        return f"fields={', '.join(visible_keys[:4])}"
    if tool_input:
        return "fields redacted"
    return ""


def _short_safe_value(value: object) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, int | float | bool):
        text = str(value)
    else:
        text = type(value).__name__
    text = " ".join(text.split())
    return text if len(text) <= 72 else f"{text[:69]}..."
