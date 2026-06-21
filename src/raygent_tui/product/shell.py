from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from inspect import isawaitable
from typing import Literal

from textual import events
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.widgets import Static, TextArea

from raygent_tui.product.command_registry import (
    CommandCompletionRow,
    command_completion_rows,
    command_help_text,
    resolve_command_definition,
    staged_command_detail,
    unknown_command_detail,
)
from raygent_tui.product.commands import (
    AbortTurnCommand,
    GoalAction,
    GoalActionCommand,
    PermissionDecisionCommand,
    ProductCommand,
    RefreshLiveCommand,
    SubmitPromptCommand,
    TaskOutputInspectCommand,
    TranscriptSearchCommand,
)
from raygent_tui.product.decision_panel import (
    DecisionPanel,
    DecisionPanelChoice,
    decision_panel_for_context,
)
from raygent_tui.product.fake_gateway import default_fake_events
from raygent_tui.product.events import ProductEvent
from raygent_tui.product.shell_state import (
    ActionRow,
    CommandPaletteRow,
    ModelProviderProfileRow,
    ObjectDetail,
    ProductShellState,
    SearchMatch,
    ShellSearchResult,
    TranscriptRow,
    TurnTrailRow,
    build_shell_state,
    command_palette_rows,
    model_provider_profile_rows,
    object_detail_for_id,
    search_shell_state,
    select_shell_object,
    session_replay_handoff_command,
)
from raygent_tui.product.status_strip import build_status_strip_text
from raygent_tui.product.theme import RAYGENT_DARK_THEME, raygent_product_css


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

    async def refresh_live(self) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = RefreshLiveCommand(
            command_id=f"refresh-{seq:03d}",
            session_id=self.state.session_id,
        )
        return await self.handle_command(command, seq_start=seq)

    async def search_transcript(
        self,
        query: str,
        *,
        max_results: int = 5,
        include_all_sidechains: bool = False,
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = TranscriptSearchCommand(
            command_id=f"transcript-search-{seq:03d}",
            query=query,
            session_id=self.state.session_id,
            max_results=max_results,
            include_all_sidechains=include_all_sidechains,
        )
        return await self.handle_command(command, seq_start=seq)

    async def inspect_task_output(
        self,
        task_id: str,
        *,
        max_bytes: int = 4096,
        include_preview: bool = True,
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = TaskOutputInspectCommand(
            command_id=f"task-output-{seq:03d}",
            task_id=task_id,
            session_id=self.state.session_id,
            max_bytes=max_bytes,
            include_preview=include_preview,
        )
        return await self.handle_command(command, seq_start=seq)

    async def decide_permission(
        self,
        request_id: str,
        decision: Literal["allow", "deny"],
        *,
        reason: str = "",
        choice_id: str | None = None,
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = PermissionDecisionCommand(
            command_id=f"permission-{seq:03d}",
            request_id=request_id,
            decision=decision,
            reason=reason,
            choice_id=choice_id,
        )
        return await self.handle_command(command, seq_start=seq)

    async def goal_action(
        self,
        action: GoalAction,
        *,
        objective: str | None = None,
        goal_id: str | None = None,
        reason: str = "",
        max_continuations: int | None = None,
    ) -> tuple[ProductEvent, ...]:
        seq = _next_event_seq(self.events)
        command = GoalActionCommand(
            command_id=f"goal-{seq:03d}",
            action=action,
            session_id=self.state.session_id,
            objective=objective,
            goal_id=goal_id,
            reason=reason,
            max_continuations=max_continuations,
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
        action_command: str | None = None,
        overlay_group: str | None = None,
        completion_text: str | None = None,
        classes: str | None = None,
    ) -> None:
        row_classes = "selectable" if classes is None else f"selectable {classes}"
        super().__init__(content, classes=row_classes, markup=False)
        self.selection_object_id = object_id
        self.action_command = action_command
        self.overlay_group = overlay_group
        self.completion_text = completion_text


class ComposerTextArea(TextArea):
    """Prompt composer that treats Enter as submit."""

    async def on_key(self, event: events.Key) -> None:
        if event.key == "ctrl+c":
            event.prevent_default()
            event.stop()
            self.app.exit()
            return
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            submit = getattr(self.app, "submit_composer_from_input", None)
            if callable(submit):
                result = submit()
                if isawaitable(result):
                    await result


class ConversationScroll(VerticalScroll):
    """Conversation scroller that reports operator scroll-away intent."""

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        pause_live_follow = getattr(self.app, "pause_live_follow", None)
        if callable(pause_live_follow):
            pause_live_follow()


class RenewedProductApp(App[None]):
    THEME = RAYGENT_DARK_THEME
    CSS = raygent_product_css(THEME)
    FALLBACKS = THEME.fallbacks
    SKIN = THEME.skin
    COMPACT_WIDTH = 80
    USER_PREVIEW_HEAD_LINES = 2
    USER_PREVIEW_TAIL_LINES = 1
    MESSAGE_PREVIEW_MAX_LINES = 6
    MESSAGE_PREVIEW_MAX_WIDTH = 240
    TURN_FLOW_ITEM_LIMIT = 6

    def __init__(
        self,
        state: ProductShellState | None = None,
        *,
        events: tuple[ProductEvent, ...] | None = None,
        gateway: object | None = None,
        mode_label: str = "fake gateway",
        search_query: str | None = None,
        preferred_provider_profile: str | None = None,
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
        self.active_overlay_group: str | None = None
        self.preferred_provider_profile = preferred_provider_profile
        self.follow_live = True
        self.composer_text = ""

    def compose(self) -> ComposeResult:
        with Container(id="terminal-frame", classes=self._terminal_frame_classes()):
            yield Static(self._status_text(), id="status-rule", markup=False)
            with ConversationScroll(
                id="conversation",
                classes=self._conversation_class(),
            ):
                if self.state.transcript:
                    trails_by_message = self._conversation_trails_by_message()
                    for row in self.state.transcript:
                        yield SelectableRow(
                            self._conversation_message_text(row),
                            object_id=row.object_key,
                            classes=self._conversation_message_classes(row),
                        )
                        trail = trails_by_message.get(row.object_key)
                        if trail is not None:
                            yield SelectableRow(
                                self._turn_trail_text(trail),
                                object_id=trail.object_key,
                                classes=self._turn_trail_classes(trail),
                            )
                else:
                    yield Static(
                        self._empty_conversation_text(),
                        classes=(
                            "muted conversation-empty "
                            f"{self._empty_conversation_class()}"
                        ),
                        markup=False,
                    )
            with Vertical(id="composer-dock"):
                if self._prompt_panel_active():
                    with VerticalScroll(
                        id="prompt-panel",
                        classes=self._prompt_panel_class(),
                    ):
                        yield Static(
                            self._prompt_panel_title(),
                            classes="prompt-panel-title section-title",
                            markup=False,
                        )
                        yield SelectableRow(
                            f"{self.SKIN.close_panel_label} | /panel close",
                            object_id="",
                            action_command="/panel close",
                            classes="prompt-panel-close muted",
                        )
                        decision_panel = self._decision_panel()
                        if decision_panel is not None:
                            yield Static(
                                decision_panel.summary,
                                classes="decision-panel-summary",
                                markup=False,
                            )
                            for line in decision_panel.detail_lines:
                                yield Static(
                                    line,
                                    classes="decision-panel-detail",
                                    markup=False,
                                )
                            if decision_panel.choices:
                                yield Static(
                                    self.SKIN.choices_label,
                                    classes="section-title",
                                )
                                for choice in decision_panel.choices:
                                    command = choice.command if choice.enabled else None
                                    suffix = (
                                        command if command else self.FALLBACKS.unavailable_label
                                    )
                                    yield SelectableRow(
                                        self._decision_choice_text(choice, suffix),
                                        object_id=choice.command if command else "",
                                        action_command=command,
                                        classes=self._decision_choice_class(choice),
                                    )
                            if decision_panel.footer:
                                yield Static(
                                    decision_panel.footer,
                                    classes="decision-panel-footer muted",
                                    markup=False,
                                )
                        elif self.active_overlay_group is not None:
                            palette_rows = self._command_palette_rows()
                            if palette_rows:
                                for row in palette_rows:
                                    command = (
                                        row.command if row.enabled and row.command else None
                                    )
                                    suffix = (
                                        row.command
                                        if row.command
                                        else self.FALLBACKS.unavailable_label
                                    )
                                    yield SelectableRow(
                                        self._palette_row_text(row, suffix),
                                        object_id=row.object_key if command else "",
                                        action_command=command,
                                        classes=(
                                            f"palette-command palette-{row.group_id} "
                                            f"{row.tone} "
                                            f"{'selected' if row.selected else ''}"
                                        ),
                                    )
                            else:
                                yield Static(
                                    self.SKIN.no_commands_label,
                                    classes="muted",
                                )
                        elif self.state.selected_detail is not None:
                            yield Static(self.state.inspector_title, classes="section-title")
                            permission_modality = self._permission_modality_text()
                            if permission_modality is not None:
                                yield Static(
                                    permission_modality,
                                    classes="permission-modality",
                                    markup=False,
                                )
                            action_rows = self._prompt_panel_action_rows()
                            if action_rows:
                                yield Static(
                                    self.SKIN.actions_label,
                                    classes="section-title",
                                )
                                for row in action_rows:
                                    command = self._action_row_command(row)
                                    suffix = (
                                        command if command else self.FALLBACKS.unavailable_label
                                    )
                                    yield SelectableRow(
                                        self._action_row_text(row, suffix),
                                        object_id=row.object_key,
                                        action_command=command,
                                        classes=(
                                            "context-action "
                                            f"{self._action_row_tone(row, command)} "
                                            f"{self._selection_class(row.object_key)}"
                                        ),
                                    )
                            summary = self.state.inspector_summary
                            if summary is not None:
                                yield Static(
                                    self._compact_label(
                                        summary.summary,
                                        max_length=self.FALLBACKS.detail_line_max,
                                    ),
                                    classes="muted inspector-summary",
                                )
                                yield Static(
                                    self.FALLBACKS.separator.join(summary.facts[:3]),
                                    classes="muted inspector-summary",
                                )
                                if len(summary.facts) > 3:
                                    yield Static(
                                        self.FALLBACKS.separator.join(summary.facts[3:5]),
                                        classes="muted inspector-summary",
                                    )
                            for line in self.state.inspector_lines[:4]:
                                yield SelectableRow(
                                    line,
                                    object_id=self.state.selected_object_id or "",
                                    classes=(
                                        "muted inspector-detail "
                                        f"{self._selection_class(self.state.selected_object_id or '')}"
                                    ),
                                )
                        elif self.search_result.active:
                            yield Static(
                                (
                                    f"Search: {self.search_result.query} "
                                    f"({self.search_result.match_count} match(es))"
                                ),
                                classes="section-title",
                                markup=False,
                            )
                            if self.search_result.matches:
                                for match in self.search_result.matches[:6]:
                                    yield SelectableRow(
                                        self._search_match_text(match),
                                        object_id=match.object_key,
                                        classes=(
                                            "search-match "
                                            f"{self._selection_class(match.object_key)}"
                                        ),
                                    )
                            else:
                                yield Static("No safe matches.", classes="muted")
                if not self.follow_live:
                    yield SelectableRow(
                        f"{self.SKIN.jump_live_label} | resume latest conversation",
                        object_id="",
                        action_command="/jump-live",
                        classes="conversation-jump-live",
                    )
                yield Static(
                    self._composer_context_text(),
                    id="composer-context",
                    classes=self._composer_context_class(),
                    markup=False,
                )
                with Horizontal(id="overlay-hooks"):
                    for group_id, label, classes in self._overlay_hook_rows():
                        yield SelectableRow(
                            label,
                            object_id=f"overlay:{group_id}",
                            overlay_group=group_id,
                            classes=classes,
                        )
                with VerticalScroll(
                    id="command-completions",
                    classes=self._command_completion_panel_class(),
                ):
                    for row in self._command_completion_rows():
                        yield SelectableRow(
                            self._command_completion_text(row),
                            object_id="",
                            completion_text=(
                                row.completion_text if row.enabled else None
                            ),
                            classes=f"command-completion {row.tone}",
                        )
                yield ComposerTextArea(
                    self.composer_text,
                    placeholder=self._composer_placeholder(),
                    soft_wrap=True,
                    show_line_numbers=False,
                    tab_behavior="focus",
                    id="composer",
                    classes="composer-input",
                )

    def on_mount(self) -> None:
        self._schedule_scroll_to_live(force=False)

    def on_resize(self, event: events.Resize) -> None:
        if self.is_mounted:
            self._sync_terminal_frame_classes(width=event.size.width)

    def select_object(self, object_id: str | None) -> bool:
        self.base_state = select_shell_object(self.base_state, object_id)
        if object_id is not None:
            self.active_overlay_group = None
        self._apply_search()
        self._refresh_shell(scroll_to_live=False)
        if object_id is None:
            return self.state.selected_object_id is None
        detail = object_detail_for_id(self.base_state, object_id)
        return (
            detail is not None
            and self.state.selected_object_id == detail.object_key
        )

    def set_search_query(self, query: str | None) -> ShellSearchResult:
        self.search_query = query or ""
        self._apply_search()
        self._refresh_shell(scroll_to_live=False)
        return self.search_result

    def select_overlay_group(self, group_id: str | None) -> bool:
        if group_id is None:
            changed = self.active_overlay_group is not None
            self.active_overlay_group = None
        elif group_id not in self._overlay_group_ids():
            return False
        elif self.active_overlay_group == group_id:
            self.active_overlay_group = None
            changed = True
        else:
            self.active_overlay_group = group_id
            changed = True
        if changed:
            self._refresh_shell(scroll_to_live=False)
        return changed

    def pause_live_follow(self) -> bool:
        if not self.follow_live:
            return False
        self.follow_live = False
        self._refresh_shell(scroll_to_live=False)
        return True

    def resume_live_follow(self) -> bool:
        changed = not self.follow_live
        self.follow_live = True
        self._refresh_shell(scroll_to_live=True)
        return changed

    def execute_replay_command(self, text: str) -> ReplayShellCommandResult:
        raw = text.strip()
        if raw in {"/jump-live", "jump-live", "jump live"}:
            return self._jump_to_live_command_result()
        if raw in {"/panel close", "panel close", "/close-panel", "close panel"}:
            return self._close_prompt_panel_command_result()
        registry_result = self._registry_command_result(raw)
        if registry_result is not None:
            return registry_result
        if raw in {"/sessions", "sessions"}:
            return ReplayShellCommandResult(
                command="sessions",
                status="ok",
                detail=_sessions_detail(self.base_state),
                state=self.state,
            )
        if raw in {"/artifacts", "artifacts"}:
            return ReplayShellCommandResult(
                command="artifacts",
                status="ok",
                detail=_artifacts_detail(self.base_state),
                state=self.state,
            )
        if raw in {"/objects", "objects"}:
            return ReplayShellCommandResult(
                command="objects",
                status="ok",
                detail=_objects_detail(self.state),
                state=self.state,
            )
        if raw in {"/matches", "matches"}:
            return ReplayShellCommandResult(
                command="matches",
                status="ok",
                detail=_matches_detail(self.search_result),
                state=self.state,
                matches=self.search_result.matches,
            )
        if raw in {"/model", "model"}:
            return self._model_command_result("")
        if raw.startswith("/model ") or raw.startswith("model "):
            target = raw.removeprefix("/model").removeprefix("model").strip()
            return self._model_command_result(target)
        if raw.startswith("/select ") or raw.startswith("select "):
            target = raw.removeprefix("/select").removeprefix("select").strip()
            return self._select_object_command(target, detail_prefix="replay")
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
        if raw == "/select":
            return ReplayShellCommandResult(
                command="select",
                status="error",
                detail="usage: /select <object-key|unique-display-id>",
                state=self.state,
            )
        if raw in {"/reset", "/replay reset", "reset"}:
            self.base_state = select_shell_object(self.base_state, None)
            self.search_query = ""
            self._apply_search()
            self._refresh_shell(scroll_to_live=True)
            return ReplayShellCommandResult(
                command="reset",
                status="ok",
                detail="replay selection and filters cleared",
                state=self.state,
            )
        if raw == "/open" or raw.startswith("/open ") or raw.startswith("open "):
            target = raw.removeprefix("/open").removeprefix("open").strip()
            return _open_replay_command_result(
                state=self.state,
                base_state=self.base_state,
                target=target,
            )
        if raw == "/resume" or raw.startswith("/resume ") or raw.startswith("resume "):
            target = raw.removeprefix("/resume").removeprefix("resume").strip()
            return _resume_session_command_result(
                state=self.state,
                base_state=self.base_state,
                target=target,
            )
        if raw.startswith("/export artifact ") or raw.startswith("export artifact "):
            artifact_id = raw.removeprefix("/export artifact").removeprefix(
                "export artifact"
            ).strip()
            return _export_artifact_command_result(
                state=self.state,
                base_state=self.base_state,
                artifact_id=artifact_id,
            )
        if raw.startswith("/export ") or raw.startswith("export "):
            artifact_id = raw.removeprefix("/export").removeprefix("export").strip()
            if artifact_id not in {"", "selected"}:
                return _export_artifact_command_result(
                    state=self.state,
                    base_state=self.base_state,
                    artifact_id=artifact_id,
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
                "replay commands: /sessions, /objects, /matches, /select, "
                "/artifacts, /search <query>, /export, /open, /resume, "
                "/jump-live, /reset; live prompt submit remains staged"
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

        safe_result = self._safe_local_command(raw)
        if safe_result is not None:
            return safe_result

        if raw == "/open" or raw.startswith("/open ") or raw.startswith("open "):
            target = raw.removeprefix("/open").removeprefix("open").strip()
            return _open_replay_command_result(
                state=self.state,
                base_state=self.base_state,
                target=target,
            )
        if raw == "/resume" or raw.startswith("/resume ") or raw.startswith("resume "):
            target = raw.removeprefix("/resume").removeprefix("resume").strip()
            return _resume_session_command_result(
                state=self.state,
                base_state=self.base_state,
                target=target,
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
        if raw.startswith("/transcript search "):
            query = raw.removeprefix("/transcript search ").strip()
            if not query:
                return _live_command_error(
                    "transcript.search",
                    "usage: /transcript search <query>",
                    self.state,
                )
            await self.command_runner.search_transcript(query)
            detail = "runtime transcript search requested"
            command = "transcript.search"
        elif raw == "/transcript search":
            return _live_command_error(
                "transcript.search",
                "usage: /transcript search <query>",
                self.state,
            )
        elif raw.startswith("/task-output inspect "):
            target = raw.removeprefix("/task-output inspect ").strip()
            task_id, error = _task_output_inspect_target(self.state, target)
            if error is not None:
                return _live_command_error("task-output.inspect", error, self.state)
            if task_id is None:
                return _live_command_error(
                    "task-output.inspect",
                    "task output target could not be resolved",
                    self.state,
                )
            await self.command_runner.inspect_task_output(task_id)
            detail = f"task output inspected: {task_id}"
            command = "task-output.inspect"
        elif raw == "/task-output inspect":
            return _live_command_error(
                "task-output.inspect",
                "usage: /task-output inspect <task-id|selected>",
                self.state,
            )
        elif raw in {"/reset", "reset"}:
            self.base_state = select_shell_object(self.base_state, None)
            self.search_query = ""
            self._apply_search()
            self._refresh_shell(scroll_to_live=True)
            return ReplayShellCommandResult(
                command="reset",
                status="ok",
                detail="live selection and filters cleared",
                state=self.state,
            )
        elif raw in {"/abort", "abort"}:
            await self.command_runner.abort_turn()
            detail = "abort requested"
            command = "abort"
        elif raw in {"/refresh", "refresh"}:
            await self.command_runner.refresh_live()
            detail = "live state refreshed"
            command = "refresh"
        elif raw == "/goal" or raw.startswith("/goal "):
            goal_command = _parse_goal_command(raw.removeprefix("/goal"))
            if isinstance(goal_command, str):
                return _live_command_error("goal", goal_command, self.state)
            await self.command_runner.goal_action(
                goal_command.action,
                objective=goal_command.objective,
                goal_id=goal_command.goal_id,
                reason=goal_command.reason,
                max_continuations=goal_command.max_continuations,
            )
            detail = f"goal {goal_command.action}"
            command = "goal"
        elif raw == "/allow" or raw.startswith("/allow "):
            request_id, reason = _decision_parts(raw.removeprefix("/allow"))
            request_id, reason = _resolve_decision_target(
                request_id,
                reason,
                self.state,
            )
            if not request_id:
                return _live_command_error(
                    "allow",
                    "usage: /allow <request-id|selected> [reason]",
                    self.state,
                )
            await self.command_runner.decide_permission(
                request_id,
                "allow",
                reason=reason,
            )
            detail = f"permission allowed: {request_id}"
            command = "allow"
        elif raw == "/deny" or raw.startswith("/deny "):
            request_id, reason = _decision_parts(raw.removeprefix("/deny"))
            request_id, reason = _resolve_decision_target(
                request_id,
                reason,
                self.state,
            )
            if not request_id:
                return _live_command_error(
                    "deny",
                    "usage: /deny <request-id|selected> [reason]",
                    self.state,
                )
            await self.command_runner.decide_permission(
                request_id,
                "deny",
                reason=reason,
            )
            detail = f"permission denied: {request_id}"
            command = "deny"
        elif raw.startswith("/"):
            registry_result = self._registry_command_result(raw)
            if registry_result is not None:
                return registry_result
            return _live_command_error(
                "unknown",
                unknown_command_detail(raw),
                self.state,
            )
        else:
            await self.command_runner.submit_prompt(raw)
            self._schedule_live_refresh_poll()
            detail = "prompt submitted"
            command = "prompt"
        self.base_state = self.command_runner.state
        self._apply_search()
        self._refresh_shell(scroll_to_live=True)
        return ReplayShellCommandResult(
            command=command,
            status="ok",
            detail=detail,
            state=self.state,
        )

    async def activate_action(self, action_id: str) -> ReplayShellCommandResult:
        action = next(
            (row for row in self.state.actions if row.action_id == action_id),
            None,
        )
        if action is None:
            return _live_command_error("action", f"unknown action: {action_id}", self.state)
        if not action.enabled:
            return _live_command_error("action", f"action unavailable: {action.label}", self.state)
        return await self.execute_composer_command(action.command)

    async def on_click(self, event: events.Click) -> None:
        completion_text = getattr(event.widget, "completion_text", None)
        if completion_text:
            await self._set_composer_text(completion_text)
            event.stop()
            return
        action_command = getattr(event.widget, "action_command", None)
        if action_command:
            self.run_worker(self.execute_composer_command(action_command))
            event.stop()
            return
        overlay_group = getattr(event.widget, "overlay_group", None)
        if overlay_group:
            self.select_overlay_group(overlay_group)
            event.stop()
            return
        object_id = getattr(event.widget, "selection_object_id", None)
        if object_id:
            self.select_object(object_id)
            event.stop()

    async def on_key(self, event: events.Key) -> None:
        if event.key == "ctrl+c":
            event.prevent_default()
            event.stop()
            self.exit()

    async def submit_composer_from_input(self) -> ReplayShellCommandResult:
        composer = self.query_one("#composer", TextArea)
        text = composer.text
        result = await self.execute_composer_command(text)
        if text.strip():
            self.composer_text = ""
            try:
                current_composer = self.query_one("#composer", TextArea)
            except NoMatches:
                pass
            else:
                current_composer.clear()
            await self._sync_command_completion_panel()
        return result

    async def on_text_area_changed(self, event: object) -> None:
        text_area = getattr(event, "text_area", None)
        if getattr(text_area, "id", None) != "composer":
            return
        previous_panel = self._decision_panel()
        text = str(getattr(text_area, "text", ""))
        self.composer_text = text
        next_panel = self._decision_panel()
        if (
            (previous_panel.panel_id if previous_panel else None)
            != (next_panel.panel_id if next_panel else None)
        ):
            self._refresh_shell(scroll_to_live=False)
            return
        await self._sync_command_completion_panel()

    def _status_text(self) -> str:
        preferred_provider_label = (
            self._preferred_provider_label(self.preferred_provider_profile)
            if self.preferred_provider_profile is not None
            else None
        )
        return build_status_strip_text(
            self.state,
            workspace_label=self._workspace_label(),
            mode_label=self.mode_label,
            preferred_provider_label=preferred_provider_label,
            live_attached=self.command_runner is not None,
            follow_live=self.follow_live,
            pending_permission_count=self._pending_permission_count(),
            compact=self._compact_terminal_active(),
            fallbacks=self.FALLBACKS,
        )

    def _selection_class(self, object_id: str) -> str:
        return "selected" if self.state.selected_object_id == object_id else ""

    def _apply_search(self) -> None:
        self.search_result = search_shell_state(self.base_state, self.search_query)
        self.state = self.search_result.state

    def _prompt_panel_active(self) -> bool:
        return (
            self.active_overlay_group is not None
            or self.search_result.active
            or self.state.selected_detail is not None
            or self._decision_panel() is not None
        )

    def _prompt_panel_class(self) -> str:
        context, modifier = self._prompt_panel_context()
        classes = ["prompt-panel-surface", "prompt-panel-transient"]
        if context:
            classes.append(f"prompt-panel-{context}")
        if context in {"permission", "selected"}:
            classes.append("prompt-panel-detail")
        if context == "overlay" and modifier:
            classes.append(f"prompt-panel-{modifier}")
        decision_panel = self._decision_panel()
        if decision_panel is not None:
            classes.append("decision-panel-surface")
            classes.append(f"decision-panel-{decision_panel.kind}")
            for panel_modifier in decision_panel.modifiers:
                classes.append(f"decision-panel-{panel_modifier}")
        return " ".join(classes)

    def _prompt_panel_context(self) -> tuple[str, str]:
        decision_panel = self._decision_panel()
        if decision_panel is not None and self.active_overlay_group is None:
            return (decision_panel.kind, decision_panel.kind)
        if self.active_overlay_group is not None:
            return ("overlay", self.active_overlay_group)
        if self.state.selected_detail is None:
            if self.search_result.active:
                return ("search", "search")
            return ("", "")
        if self.state.selected_detail.kind == "permission":
            return ("permission", "permission")
        return ("selected", self.state.selected_detail.kind)

    def _prompt_panel_title(self) -> str:
        decision_panel = self._decision_panel()
        if decision_panel is not None:
            return decision_panel.title
        if self.active_overlay_group is not None:
            return f"{self._overlay_group_title(self.active_overlay_group)} panel"
        if self.state.selected_detail is None:
            if self.search_result.active:
                return (
                    f"Search panel: {self.search_result.query} "
                    f"({self.search_result.match_count} match(es))"
                )
            return "Prompt panel"
        if self.state.selected_detail.kind == "permission":
            return f"Permission detail: {self.state.inspector_title}"
        return f"Selected detail: {self.state.inspector_title}"

    def _terminal_frame_classes(self, *, width: int | None = None) -> str:
        density = (
            "terminal-compact"
            if self._compact_terminal_active(width=width)
            else "terminal-roomy"
        )
        return f"terminal-shell {density}"

    def _sync_terminal_frame_classes(self, *, width: int | None = None) -> None:
        terminal_frame = self.query_one("#terminal-frame")
        terminal_frame.set_classes(self._terminal_frame_classes(width=width))

    def _compact_terminal_active(self, *, width: int | None = None) -> bool:
        effective_width = self.size.width if width is None else width
        return bool(effective_width and effective_width <= self.COMPACT_WIDTH)

    def _conversation_class(self) -> str:
        follow_class = (
            "conversation-following" if self.follow_live else "conversation-paused"
        )
        return f"conversation-surface {follow_class}"

    def _refresh_shell(self, *, scroll_to_live: bool) -> None:
        if not self.is_mounted:
            return
        self.refresh(recompose=True)
        if scroll_to_live:
            self._schedule_scroll_to_live(force=True)

    def _schedule_scroll_to_live(self, *, force: bool) -> None:
        if (
            self.follow_live
            and self.is_mounted
            and (force or self._auto_follow_live_on_mount())
        ):
            self.call_after_refresh(self._scroll_conversation_to_live)

    def _schedule_live_refresh_poll(self) -> None:
        if self.command_runner is not None and self.is_mounted:
            self.set_timer(0.2, self._poll_live_refresh)

    async def _poll_live_refresh(self) -> None:
        if self.command_runner is None:
            return
        events = await self.command_runner.refresh_live()
        self.base_state = self.command_runner.state
        self._apply_search()
        self._refresh_shell(scroll_to_live=True)
        if any(
            getattr(event, "type", "") == "status.notice"
            and getattr(event, "detail", "") == "running"
            for event in events
        ):
            self._schedule_live_refresh_poll()

    def _auto_follow_live_on_mount(self) -> bool:
        return self.command_runner is not None or "live" in self.mode_label.casefold()

    def _scroll_conversation_to_live(self) -> None:
        if not self.is_mounted or not self.follow_live:
            return
        try:
            conversation = self.query_one("#conversation", VerticalScroll)
        except NoMatches:
            return
        conversation.scroll_end(animate=False, immediate=True)

    def _command_palette_rows(self) -> tuple[CommandPaletteRow, ...]:
        return command_palette_rows(
            self.base_state,
            self.active_overlay_group,
            search_query=self.search_query,
            search_matches=self.search_result.matches,
            preferred_provider_profile=self.preferred_provider_profile,
            allow_live_permission_commands=self.command_runner is not None,
        )

    def _prompt_panel_action_rows(self) -> tuple[ActionRow, ...]:
        if self.state.selected_detail is None:
            return ()
        selected_rows = tuple(
            row
            for row in self.state.actions
            if (
                "selected" in row.label.casefold()
                or "selected" in row.detail.casefold()
                or "selected" in row.command.casefold()
            )
        )
        general_rows = tuple(
            row for row in self.state.actions if row not in selected_rows
        )
        return (*selected_rows, *general_rows[:3])

    def _decision_panel(self) -> DecisionPanel | None:
        return decision_panel_for_context(
            self.state,
            active_overlay_group=self.active_overlay_group,
            preferred_provider_profile=self.preferred_provider_profile,
            allow_live_permission_commands=self.command_runner is not None,
            composer_text=self.composer_text,
        )

    def _decision_choice_text(
        self,
        choice: DecisionPanelChoice,
        suffix: str,
    ) -> str:
        detail = self._compact_label(
            choice.detail,
            max_length=self.FALLBACKS.palette_detail_max,
        )
        marker = "selected" if choice.selected else choice.tone
        return self.SKIN.inline_separator.join(
            (choice.label, detail, marker, suffix)
        )

    def _decision_choice_class(self, choice: DecisionPanelChoice) -> str:
        tone = choice.tone if choice.enabled else "disabled"
        selected = "selected" if choice.selected else ""
        return f"decision-choice context-action {tone} {selected}"

    def _action_row_command(self, row: ActionRow) -> str | None:
        if not row.enabled:
            return None
        if (
            row.action_id in {"action.permission.allow", "action.permission.deny"}
            and self.command_runner is None
        ):
            return None
        return row.command

    def _action_row_tone(self, row: ActionRow, command: str | None) -> str:
        if row.enabled and command:
            return row.tone
        return "disabled"

    def _conversation_message_text(self, row: TranscriptRow) -> str:
        if row.role == "user":
            return self._user_preview_text(row)
        return self._assistant_response_text(row)

    def _conversation_role_label(self, row: TranscriptRow) -> str:
        if row.role == "user":
            return self.SKIN.user_preview_label
        if row.status == "streaming" or row.streaming:
            return self.SKIN.response_streaming_label
        if row.status == "failed":
            return self.SKIN.response_failed_label
        if row.status == "cancelled":
            return self.SKIN.response_cancelled_label
        return self.SKIN.response_label

    def _user_preview_text(self, row: TranscriptRow) -> str:
        role = self._compact_label(
            self._conversation_role_label(row),
            max_length=self.FALLBACKS.message_role_label_max,
        )
        body = "\n".join(
            self._bounded_text_lines(
                row.text or "(empty message)",
                max_lines=self.MESSAGE_PREVIEW_MAX_LINES,
                max_line_length=self.MESSAGE_PREVIEW_MAX_WIDTH,
                head_lines=self.USER_PREVIEW_HEAD_LINES,
                tail_lines=self.USER_PREVIEW_TAIL_LINES,
            )
        )
        return f"{role}\n{body}"

    def _assistant_response_text(self, row: TranscriptRow) -> str:
        role = self._compact_label(
            self._conversation_role_label(row),
            max_length=self.FALLBACKS.message_role_label_max,
        )
        lines = [role]
        marker = self._assistant_status_marker(row)
        if marker is not None:
            lines.append(marker)
        lines.extend(
            self._bounded_text_lines(
                row.text or "(empty response)",
                max_lines=self.MESSAGE_PREVIEW_MAX_LINES,
                max_line_length=self.MESSAGE_PREVIEW_MAX_WIDTH,
            )
        )
        return "\n".join(lines)

    def _assistant_status_marker(self, row: TranscriptRow) -> str | None:
        if row.status == "failed":
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_attention_label)
            )
        if row.status == "cancelled":
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_interrupted_label)
            )
        if row.status == "streaming" or row.streaming:
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_streaming_label)
            )
        return None

    def _conversation_message_classes(self, row: TranscriptRow) -> str:
        status_class = (
            "message-streaming" if row.streaming else f"message-{row.status}"
        )
        rich_class = (
            "message-user-preview"
            if row.role == "user"
            else "message-response-box"
        )
        interrupted_class = (
            "message-interrupted"
            if row.status in {"failed", "cancelled"}
            else ""
        )
        return (
            "conversation-message message-row "
            f"message-{row.role} {status_class} {rich_class} {interrupted_class} "
            f"{self._selection_class(row.object_key)}"
        )

    def _conversation_trails_by_message(self) -> dict[str, TurnTrailRow]:
        latest_assistant_by_turn: dict[tuple[str, str], str] = {}
        for row in self.state.transcript:
            if row.role != "assistant" or not row.turn_id:
                continue
            latest_assistant_by_turn[(row.session_id, row.turn_id)] = row.object_key

        trails: dict[str, TurnTrailRow] = {}
        for trail in self.state.turn_trails:
            if not trail.items:
                continue
            message_key = latest_assistant_by_turn.get(
                (trail.session_id, trail.turn_id),
            )
            if message_key is not None:
                trails[message_key] = trail
        return trails

    def _turn_trail_text(self, trail: TurnTrailRow) -> str:
        unit = "step" if trail.item_count == 1 else "steps"
        flow = self._turn_trail_flow_label(trail)
        lines = [
            self.SKIN.inline_separator.join((flow, f"{trail.item_count} {unit}"))
        ]
        for item in trail.items[: self.TURN_FLOW_ITEM_LIMIT]:
            lines.append(self._turn_trail_item_text(item))
        omitted = trail.item_count - self.TURN_FLOW_ITEM_LIMIT
        if omitted > 0:
            agent_loop = self.SKIN.agent_loop_label.casefold()
            lines.append(f"More {agent_loop} rows omitted: {omitted}")
        boundary = self._turn_trail_boundary_text(trail)
        if boundary:
            lines.append(boundary)
        return "\n".join(lines)

    def _turn_trail_classes(self, trail: TurnTrailRow) -> str:
        tones = {item.tone for item in trail.items}
        sources = {item.source for item in trail.items}
        status = self._turn_trail_status(trail)
        classes = [
            "turn-trail",
            "turn-flow",
            self._selection_class(trail.object_key),
        ]
        if "tool" in sources:
            classes.append("turn-flow-tool")
        if any(
            source not in {"tool", "permission", "artifact"}
            for source in sources
        ):
            classes.append("turn-flow-reasoning")
        if status in {"failed", "cancelled"}:
            classes.append("turn-flow-interrupted")
        if status == "streaming":
            classes.append("turn-flow-streaming")
        if "permission" in sources and "waiting" in tones:
            classes.append("turn-flow-waiting")
        if "error" in tones:
            classes.append("turn-flow-error")
        elif "success" in tones:
            classes.append("turn-flow-success")
        return " ".join(class_name for class_name in classes if class_name)

    def _turn_trail_flow_label(self, trail: TurnTrailRow) -> str:
        if any(
            item.source == "permission" and item.tone == "waiting"
            for item in trail.items
        ):
            return self.SKIN.permission_waiting_label
        if any(item.tone == "error" for item in trail.items):
            return self.SKIN.turn_attention_label.title()
        if any(item.source == "tool" for item in trail.items):
            return self.SKIN.agent_loop_label
        return self.SKIN.reasoning_preview_label

    def _turn_trail_item_text(self, item: object) -> str:
        source = str(getattr(item, "source", "") or "activity")
        label = str(getattr(item, "label", "") or getattr(item, "object_id", ""))
        detail = str(getattr(item, "detail", "") or "").strip()
        line_kind = self._turn_trail_item_kind(source)
        safe_label = self._compact_label(
            self._skin_tool_label(label) if source == "tool" else label,
            max_length=self.FALLBACKS.trail_summary_max,
        )
        if detail:
            safe_detail = self._safe_inline_text(
                detail,
                max_length=self.FALLBACKS.detail_line_max,
            )
            return self.SKIN.inline_separator.join(
                (line_kind, safe_label, safe_detail)
            )
        return self.SKIN.inline_separator.join((line_kind, safe_label))

    def _turn_trail_item_kind(self, source: str) -> str:
        if source == "tool":
            return self.SKIN.tool_progress_label
        if source == "permission":
            return self.SKIN.permission_decision_label
        if source == "kernel_event":
            return self.SKIN.reasoning_preview_label
        if source == "artifact":
            return self.SKIN.artifact_summary_label
        if source in {"task", "worker"}:
            return self.SKIN.runtime_progress_label
        return self.SKIN.agent_loop_label

    def _skin_tool_label(self, label: str) -> str:
        prefix = "tool:"
        if label.casefold().startswith(prefix):
            suffix = label[len(prefix):].strip()
            return f"{self.SKIN.tool_prefix}: {suffix}"
        return label

    def _turn_trail_boundary_text(self, trail: TurnTrailRow) -> str:
        tones = {item.tone for item in trail.items}
        sources = {item.source for item in trail.items}
        status = self._turn_trail_status(trail)
        if "permission" in sources and "waiting" in tones:
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, "waiting for permission")
            )
        if status == "streaming":
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_streaming_label)
            )
        if status == "cancelled":
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_interrupted_label)
            )
        if status == "failed" or "error" in tones:
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_attention_label)
            )
        if status == "complete":
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_complete_label)
            )
        if trail.item_count:
            return self.SKIN.inline_separator.join(
                (self.SKIN.turn_boundary_label, self.SKIN.turn_activity_label)
            )
        return self.SKIN.inline_separator.join(
            (self.SKIN.turn_boundary_label, "conversation")
        )

    def _turn_trail_status(self, trail: TurnTrailRow) -> str:
        rows_by_key = {row.object_key: row for row in self.state.transcript}
        for object_key in reversed(trail.message_object_keys):
            row = rows_by_key.get(object_key)
            if row is not None and row.role == "assistant":
                if row.streaming:
                    return "streaming"
                return row.status
        return "unknown"

    def _bounded_text_lines(
        self,
        text: str,
        *,
        max_lines: int,
        max_line_length: int,
        head_lines: int | None = None,
        tail_lines: int = 0,
    ) -> tuple[str, ...]:
        normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.split("\n") or [""]
        chosen: list[str]
        if len(lines) <= max_lines:
            chosen = list(lines)
        else:
            head_count = max(1, head_lines or max_lines - 1)
            tail_count = max(0, min(tail_lines, max_lines - head_count - 1))
            head = lines[:head_count]
            tail = lines[-tail_count:] if tail_count else []
            omitted = len(lines) - len(head) - len(tail)
            chosen = [*head, f"... (+{omitted} more lines)", *tail]
        return tuple(
            self._safe_inline_text(line, max_length=max_line_length)
            for line in chosen
        )

    def _safe_inline_text(self, text: str, *, max_length: int) -> str:
        value = " ".join(str(text or "").splitlines())
        if not value.strip():
            return self.FALLBACKS.empty_label
        if len(value) <= max_length:
            return value
        keep = max(8, max_length - 32)
        clipped = len(value) - keep
        return f"{value[:keep].rstrip()}{self.FALLBACKS.ellipsis} ({clipped} chars clipped)"

    def _permission_modality_text(self) -> str | None:
        detail = self.state.selected_detail
        if detail is None or detail.kind != "permission":
            return None
        if "state: pending" not in detail.lines:
            return None
        if self.command_runner is None:
            return (
                "Permission waiting | open a live shell to decide; bounded "
                "request details remain below"
            )
        return (
            "Permission waiting | choose an action below or type "
            "/allow selected or /deny selected"
        )

    def _empty_conversation_text(self) -> str:
        if self.search_result.active:
            return self.SKIN.empty_search_label
        return self.SKIN.empty_ready_label

    def _empty_conversation_class(self) -> str:
        return "empty-search" if self.search_result.active else "empty-ready"

    def _composer_context_text(self) -> str:
        bits = ["Live Raygent" if self.command_runner is not None else "Replay"]
        if self.preferred_provider_profile is not None:
            preferred = self._preferred_provider_label(self.preferred_provider_profile)
            bits.append(
                "preferred provider: "
                f"{self._compact_label(preferred, max_length=24)}"
            )
        pending_permissions = self._pending_permission_count()
        if pending_permissions:
            bits.append(f"{pending_permissions} permission waiting")
        if self.search_result.active:
            query = self._compact_label(
                self.search_result.query,
                max_length=self.FALLBACKS.context_label_max,
            )
            bits.append(
                "search: "
                f"{query}"
            )
        if self.state.selected_detail is not None:
            detail = self.state.selected_detail
            object_id = self._compact_label(
                detail.object_id,
                max_length=self.FALLBACKS.context_label_max,
            )
            bits.append(
                f"selected {detail.kind}: "
                f"{object_id}"
            )
        elif self.state.status:
            bits.append(self.state.status)
        return self.FALLBACKS.separator.join(bits)

    def _composer_context_class(self) -> str:
        classes = ["composer-context"]
        if self.command_runner is not None:
            classes.append("composer-live")
        else:
            classes.append("composer-replay")
        if self._pending_permission_count():
            classes.append("composer-permission-waiting")
        if self.search_result.active:
            classes.append("composer-search-active")
        if self.state.selected_detail is not None:
            classes.append("composer-selected")
        return " ".join(classes)

    def _overlay_hook_rows(self) -> tuple[tuple[str, str, str], ...]:
        selected_kind = (
            self.state.selected_detail.kind if self.state.selected_detail else ""
        )
        active = {
            "overlay-search": self.search_result.active,
            "overlay-artifacts": selected_kind == "artifact",
            "overlay-permissions": self._pending_permission_count() > 0,
            "overlay-selected": bool(selected_kind),
        }
        return tuple(
            (
                hook_group,
                label,
                " ".join(
                    (
                        "overlay-hook",
                        hook_class,
                        "overlay-hook-active" if active.get(hook_class) else "",
                        (
                            "overlay-hook-selected"
                            if self.active_overlay_group == hook_group
                            else ""
                        ),
                    )
                ).strip(),
            )
            for hook_group, label, hook_class in (
                ("model", self._overlay_label("model"), "overlay-model"),
                ("session", self._overlay_label("session"), "overlay-session"),
                ("search", self._overlay_label("search"), "overlay-search"),
                (
                    "artifacts",
                    self._overlay_label("artifacts"),
                    "overlay-artifacts",
                ),
                (
                    "permissions",
                    self._overlay_label("permissions"),
                    "overlay-permissions",
                ),
                ("selected", self._overlay_label("selected"), "overlay-selected"),
            )
        )

    def _overlay_group_ids(self) -> tuple[str, ...]:
        return tuple(group_id for group_id, _, _ in self._overlay_hook_rows())

    def _overlay_group_title(self, group_id: str) -> str:
        return {
            "model": "Model",
            "session": "Session",
            "search": "Search",
            "artifacts": "Artifacts",
            "permissions": "Permissions",
            "selected": "Selected",
        }.get(group_id, group_id.title())

    def _pending_permission_count(self) -> int:
        return sum(
            1
            for detail in self.state.object_details
            if detail.kind == "permission" and "state: pending" in detail.lines
        )

    def _compact_label(self, value: str, *, max_length: int = 36) -> str:
        text = value.strip() or self.FALLBACKS.empty_label
        if max_length <= len(self.FALLBACKS.ellipsis):
            return self.FALLBACKS.ellipsis[:max_length]
        if len(text) <= max_length:
            return text
        cutoff = max_length - len(self.FALLBACKS.ellipsis)
        return f"{text[:cutoff]}{self.FALLBACKS.ellipsis}"

    def _overlay_label(self, value: str) -> str:
        return self._compact_label(
            value,
            max_length=self.FALLBACKS.overlay_label_max,
        )

    def _palette_row_text(self, row: CommandPaletteRow, suffix: str) -> str:
        return self.SKIN.inline_separator.join(
            (
                self._compact_label(
                    row.label,
                    max_length=self.FALLBACKS.palette_label_max,
                ),
                self._compact_label(
                    row.detail,
                    max_length=self.FALLBACKS.palette_detail_max,
                ),
                self._compact_label(
                    suffix,
                    max_length=self.FALLBACKS.command_label_max,
                ),
            )
        )

    def _action_row_text(self, row: ActionRow, suffix: str) -> str:
        return self.SKIN.inline_separator.join(
            (
                self._compact_label(
                    row.label,
                    max_length=self.FALLBACKS.palette_label_max,
                ),
                self._compact_label(
                    row.detail,
                    max_length=self.FALLBACKS.palette_detail_max,
                ),
                self._compact_label(
                    suffix,
                    max_length=self.FALLBACKS.command_label_max,
                ),
            )
        )

    def _search_match_text(self, match: SearchMatch) -> str:
        return self.SKIN.inline_separator.join(
            (
                f"{match.kind}: "
                f"{self._compact_label(match.object_id, max_length=28)}",
                self._compact_label(
                    match.title,
                    max_length=self.FALLBACKS.palette_label_max,
                ),
                self._compact_label(
                    match.excerpt,
                    max_length=self.FALLBACKS.search_excerpt_max,
                ),
            )
        )

    def _safe_local_command(self, raw: str) -> ReplayShellCommandResult | None:
        if raw in {"/model", "model"}:
            return self._model_command_result("")
        if raw.startswith("/model ") or raw.startswith("model "):
            target = raw.removeprefix("/model").removeprefix("model").strip()
            return self._model_command_result(target)
        if raw in {"/jump-live", "jump-live", "jump live"}:
            return self._jump_to_live_command_result()
        if raw in {"/panel close", "panel close", "/close-panel", "close panel"}:
            return self._close_prompt_panel_command_result()
        if raw in {"/sessions", "sessions", "/artifacts", "artifacts"}:
            return self.execute_replay_command(raw)
        if raw in {"/objects", "objects"}:
            return self.execute_replay_command(raw)
        if raw in {"/matches", "matches"}:
            return self.execute_replay_command(raw)
        if raw.startswith("/select ") or raw.startswith("select ") or raw == "/select":
            return self.execute_replay_command(raw)
        if raw in {"/export", "/export selected", "export"}:
            return self.execute_replay_command(raw)
        if raw.startswith("/export artifact ") or raw.startswith("export artifact "):
            return self.execute_replay_command(raw)
        if raw.startswith("/export ") or raw.startswith("export "):
            return self.execute_replay_command(raw)
        if raw == "/resume" or raw.startswith("/resume ") or raw.startswith("resume "):
            return self.execute_replay_command(raw)
        return None

    def _registry_command_result(self, raw: str) -> ReplayShellCommandResult | None:
        definition = resolve_command_definition(raw)
        if definition is None:
            if raw.startswith("/"):
                return ReplayShellCommandResult(
                    command="unknown",
                    status="error",
                    detail=unknown_command_detail(raw),
                    state=self.state,
                )
            return None
        if definition.name in {"help", "commands"}:
            return ReplayShellCommandResult(
                command=definition.name,
                status="ok",
                detail=command_help_text(),
                state=self.state,
            )
        if definition.availability == "staged":
            return ReplayShellCommandResult(
                command=definition.name,
                status="error",
                detail=staged_command_detail(definition),
                state=self.state,
            )
        if definition.scope == "live" and self.command_runner is None:
            return ReplayShellCommandResult(
                command=definition.name,
                status="error",
                detail=(
                    f"{definition.usage} requires an attached live Raygent "
                    "session."
                ),
                state=self.state,
            )
        return None

    def _command_completion_rows(self) -> tuple[CommandCompletionRow, ...]:
        if self._prompt_panel_active():
            return ()
        return command_completion_rows(self.composer_text)

    def _command_completion_panel_class(self) -> str:
        if self._command_completion_rows():
            return "command-completions-surface"
        return "command-completions-surface command-completions-hidden"

    async def _sync_command_completion_panel(self) -> None:
        if not self.is_mounted:
            return
        try:
            panel = self.query_one("#command-completions", VerticalScroll)
        except NoMatches:
            return
        rows = self._command_completion_rows()
        panel.set_class(not rows, "command-completions-hidden")
        await panel.remove_children()
        if rows:
            await panel.mount(
                *(
                    SelectableRow(
                        self._command_completion_text(row),
                        object_id="",
                        completion_text=row.completion_text if row.enabled else None,
                        classes=f"command-completion {row.tone}",
                    )
                    for row in rows
                )
            )

    def _command_completion_text(self, row: CommandCompletionRow) -> str:
        status = row.completion_text if row.enabled else self.FALLBACKS.unavailable_label
        return self.SKIN.inline_separator.join(
            (
                self._compact_label(row.label, max_length=self.FALLBACKS.palette_label_max),
                self._compact_label(row.detail, max_length=self.FALLBACKS.palette_detail_max),
                self._compact_label(status, max_length=self.FALLBACKS.command_label_max),
            )
        )

    async def _set_composer_text(self, text: str) -> None:
        self.composer_text = text
        try:
            composer = self.query_one("#composer", TextArea)
        except NoMatches:
            return
        composer.load_text(text)
        composer.focus()
        await self._sync_command_completion_panel()

    def _workspace_label(self) -> str:
        label = self.mode_label.casefold()
        if "fake" in label:
            return "Demo workspace"
        if "live" in label:
            return "Live SDK workspace"
        if "replay discovery" in label:
            return "Replay discovery workspace"
        if "replay session" in label:
            return "Replay session workspace"
        return self.state.workspace_label

    def _composer_placeholder(self) -> str:
        if self.command_runner is not None:
            return (
                f"{self.SKIN.prompt_symbol} {self.SKIN.live_prompt_label} "
                "or type / for commands"
            )
        return (
            f"{self.SKIN.prompt_symbol} {self.SKIN.replay_prompt_label} "
            "or /search <query>"
        )

    def _model_command_result(self, target: str) -> ReplayShellCommandResult:
        rows = model_provider_profile_rows(
            self.base_state,
            preferred_provider_profile=self.preferred_provider_profile,
        )
        if not target:
            choices = ", ".join(row.profile_id for row in rows)
            current = next((row for row in rows if row.current), None)
            preferred = next((row for row in rows if row.selected), None)
            return ReplayShellCommandResult(
                command="model",
                status="ok",
                detail=(
                    f"current={current.profile_id if current else 'unknown'}; "
                    f"preferred={preferred.profile_id if preferred else 'none'}; "
                    f"choices={choices}"
                ),
                state=self.state,
            )
        resolved = _resolve_model_profile_target(rows, target)
        if resolved is None:
            choices = ", ".join(row.profile_id for row in rows)
            return ReplayShellCommandResult(
                command="model",
                status="error",
                detail=f"unknown provider profile: {target}; choices: {choices}",
                state=self.state,
            )
        self.preferred_provider_profile = resolved.profile_id
        self._refresh_shell(scroll_to_live=False)
        return ReplayShellCommandResult(
            command="model",
            status="ok",
            detail=(
                f"preferred provider profile: {resolved.label} "
                "(local metadata only)"
            ),
            state=self.state,
        )

    def _preferred_provider_label(self, profile_id: str) -> str:
        rows = model_provider_profile_rows(
            self.base_state,
            preferred_provider_profile=profile_id,
        )
        return next(
            (row.label for row in rows if row.profile_id == profile_id),
            profile_id,
        )

    def _select_object_command(
        self,
        target: str,
        *,
        detail_prefix: str,
    ) -> ReplayShellCommandResult:
        if not target:
            return ReplayShellCommandResult(
                command="select",
                status="error",
                detail="usage: /select <object-key|unique-display-id>",
                state=self.state,
            )
        detail, ambiguous = _selectable_object_detail(self.base_state, target)
        if ambiguous:
            return ReplayShellCommandResult(
                command="select",
                status="error",
                detail=f"ambiguous object id: {target}; use a product object key",
                state=self.state,
            )
        if detail is None:
            return ReplayShellCommandResult(
                command="select",
                status="error",
                detail=f"unknown object: {target}",
                state=self.state,
            )
        selected = self.select_object(detail.object_key)
        status = "ok" if selected else "error"
        return ReplayShellCommandResult(
            command="select",
            status=status,
            detail=f"{detail_prefix} selected {detail.kind}: {detail.object_id}",
            state=self.state,
        )

    def _jump_to_live_command_result(self) -> ReplayShellCommandResult:
        self.resume_live_follow()
        return ReplayShellCommandResult(
            command="jump-live",
            status="ok",
            detail="conversation follow-live resumed",
            state=self.state,
        )

    def _close_prompt_panel_command_result(self) -> ReplayShellCommandResult:
        changed = (
            self.active_overlay_group is not None
            or self.search_result.active
            or self.state.selected_detail is not None
        )
        self.active_overlay_group = None
        self.search_query = ""
        self.base_state = select_shell_object(self.base_state, None)
        self._apply_search()
        self._refresh_shell(scroll_to_live=False)
        return ReplayShellCommandResult(
            command="panel.close",
            status="ok",
            detail="prompt panel closed" if changed else "prompt panel already closed",
            state=self.state,
        )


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


def _artifacts_detail(state: ProductShellState) -> str:
    if not state.artifacts:
        return "0 artifact(s)"
    values = tuple(
        f"{row.artifact_id} [{row.kind}/{row.status}]"
        for row in state.artifacts[:5]
    )
    suffix = "" if len(state.artifacts) <= 5 else f", +{len(state.artifacts) - 5} more"
    return f"{len(state.artifacts)} artifact(s): {', '.join(values)}{suffix}"


def _objects_detail(state: ProductShellState) -> str:
    rows = state.object_navigation
    if not rows:
        return "0 object(s)"
    values = tuple(
        f"{row.kind}:{row.object_id} -> {row.object_key}"
        for row in rows[:8]
    )
    suffix = "" if len(rows) <= 8 else f", +{len(rows) - 8} more"
    return f"{len(rows)} object(s): {', '.join(values)}{suffix}"


def _matches_detail(result: ShellSearchResult) -> str:
    if not result.active:
        return "no active search"
    if not result.matches:
        return f"0 match(es) for {result.query}"
    values = tuple(
        f"{row.kind}:{row.object_id} -> {row.object_key}"
        for row in result.matches[:8]
    )
    suffix = (
        ""
        if len(result.matches) <= 8
        else f", +{len(result.matches) - 8} more"
    )
    return (
        f"{result.match_count} match(es) for {result.query}: "
        f"{', '.join(values)}{suffix}"
    )


def _resolve_model_profile_target(
    rows: tuple[ModelProviderProfileRow, ...],
    target: str,
) -> ModelProviderProfileRow | None:
    normalized = target.strip().casefold()
    if not normalized:
        return None
    return next(
        (
            row
            for row in rows
            if normalized in {row.profile_id.casefold(), row.label.casefold()}
        ),
        None,
    )


def _selectable_object_detail(
    state: ProductShellState,
    target: str,
) -> tuple[ObjectDetail | None, bool]:
    detail = object_detail_for_id(state, target)
    if detail is not None:
        return detail, False
    matches = tuple(
        detail for detail in state.object_details if detail.object_id == target
    )
    if len(matches) > 1:
        return None, True
    return None, False


def _export_artifact_command_result(
    *,
    state: ProductShellState,
    base_state: ProductShellState,
    artifact_id: str,
) -> ReplayShellCommandResult:
    if not artifact_id:
        return ReplayShellCommandResult(
            command="export",
            status="error",
            detail="usage: /export artifact <artifact-id>",
            state=state,
        )
    detail, ambiguous = _object_detail_for_kind(
        base_state,
        artifact_id,
        kind="artifact",
    )
    if ambiguous:
        return ReplayShellCommandResult(
            command="export",
            status="error",
            detail=(
                f"ambiguous artifact id: {artifact_id}; "
                "select a specific artifact and run /export selected"
            ),
            state=state,
        )
    if detail is None:
        return ReplayShellCommandResult(
            command="export",
            status="error",
            detail=f"unknown artifact: {artifact_id}",
            state=state,
        )
    return ReplayShellCommandResult(
        command="export",
        status="ok",
        detail=f"exported artifact: {artifact_id}",
        state=state,
        export_payload=_selected_object_export_payload(detail),
    )


def _object_detail_for_kind(
    state: ProductShellState,
    object_id: str,
    *,
    kind: str,
) -> tuple[ObjectDetail | None, bool]:
    detail = object_detail_for_id(state, object_id)
    if detail is not None and detail.kind == kind:
        return detail, False
    matches = tuple(
        item
        for item in state.object_details
        if item.kind == kind and item.object_id == object_id
    )
    if len(matches) == 1:
        return matches[0], False
    if len(matches) > 1:
        return None, True
    return None, False


def _open_replay_command_result(
    *,
    state: ProductShellState,
    base_state: ProductShellState,
    target: str,
) -> ReplayShellCommandResult:
    session_id = target or "selected"
    if session_id == "selected":
        detail = state.selected_detail
        session_id = (
            detail.object_id
            if detail is not None and detail.kind == "session"
            else ""
        )
    if not session_id:
        return ReplayShellCommandResult(
            command="open",
            status="error",
            detail="usage: /open <session-id|selected>",
            state=state,
        )
    row = next(
        (session for session in base_state.sessions if session.session_id == session_id),
        None,
    )
    if row is None:
        return ReplayShellCommandResult(
            command="open",
            status="error",
            detail=f"unknown session: {session_id}",
            state=state,
        )
    command = session_replay_handoff_command(row)
    if command is None:
        return ReplayShellCommandResult(
            command="open",
            status="error",
            detail=f"session is not replay-openable: {session_id}",
            state=state,
        )
    return ReplayShellCommandResult(
        command="open",
        status="ok",
        detail=command,
        state=state,
    )


def _resume_session_command_result(
    *,
    state: ProductShellState,
    base_state: ProductShellState,
    target: str,
) -> ReplayShellCommandResult:
    session_id = target or "selected"
    if session_id == "selected":
        detail = state.selected_detail
        session_id = (
            detail.object_id
            if detail is not None and detail.kind == "session"
            else ""
        )
    if not session_id:
        return ReplayShellCommandResult(
            command="resume",
            status="error",
            detail="usage: /resume <session-id|selected>",
            state=state,
        )
    row = next(
        (session for session in base_state.sessions if session.session_id == session_id),
        None,
    )
    if row is None:
        return ReplayShellCommandResult(
            command="resume",
            status="error",
            detail=f"unknown session: {session_id}",
            state=state,
        )
    continuity = next(
        (
            item
            for item in base_state.session_continuity
            if item.session_id == session_id
        ),
        None,
    )
    if continuity is None or not continuity.recovery_present:
        return ReplayShellCommandResult(
            command="resume",
            status="error",
            detail=f"session has no recovery handoff: {session_id}",
            state=state,
        )
    parts = _resume_handoff_parts(continuity)
    return ReplayShellCommandResult(
        command="resume",
        status="ok",
        detail=(
            f"resume handoff only: {session_id}; Raygent resume is not attached"
            f"{'; ' + ', '.join(parts) if parts else ''}"
        ),
        state=state,
    )


def _resume_handoff_parts(continuity: object) -> tuple[str, ...]:
    parts: list[str] = []
    warning_count = getattr(continuity, "warning_count", 0)
    if warning_count:
        parts.append(f"warnings={warning_count}")
    restored_route_count = getattr(continuity, "restored_route_count", 0)
    if restored_route_count:
        parts.append(f"routes={restored_route_count}")
    task_output_status_count = getattr(continuity, "task_output_status_count", 0)
    if task_output_status_count:
        parts.append(f"task_outputs={task_output_status_count}")
    improvement_chain_status = getattr(continuity, "improvement_chain_status", "")
    if improvement_chain_status:
        parts.append(f"improvement={improvement_chain_status}")
    return tuple(parts)


def _decision_parts(value: str) -> tuple[str, str]:
    parts = value.strip().split(maxsplit=1)
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1].strip()


def _resolve_decision_target(
    request_id: str,
    reason: str,
    state: ProductShellState,
) -> tuple[str, str]:
    if request_id == "selected" or not request_id:
        return _selected_permission_request_id(state) or "", reason
    return request_id, reason


def _selected_permission_request_id(state: ProductShellState) -> str | None:
    detail = state.selected_detail
    if detail is None or detail.kind != "permission":
        return None
    if detail.session_id != state.session_id:
        return None
    if not detail.title.startswith("Permission:"):
        return None
    return detail.object_id


@dataclass(frozen=True)
class GoalCommandSpec:
    action: GoalAction
    objective: str | None = None
    goal_id: str | None = None
    reason: str = ""
    max_continuations: int | None = None


def _parse_goal_command(value: str) -> GoalCommandSpec | str:
    parts = value.strip().split(maxsplit=2)
    if not parts:
        return (
            "usage: /goal status | /goal start <objective> | "
            "/goal resume <id> [reason] | /goal pause [reason] | "
            "/goal cancel <id> [reason] | /goal run --max N"
        )
    verb = parts[0]
    if verb == "status":
        return GoalCommandSpec(action="status")
    if verb == "start":
        objective = value.strip()[len("start"):].strip()
        if not objective:
            return "usage: /goal start <objective>"
        return GoalCommandSpec(action="start", objective=objective)
    if verb == "pause":
        reason = value.strip()[len("pause"):].strip()
        return GoalCommandSpec(action="pause", reason=reason)
    if verb == "resume":
        goal_id, reason = _tail_parts(value.strip()[len("resume"):])
        if not goal_id:
            return "usage: /goal resume <goal-id> [reason]"
        return GoalCommandSpec(action="resume", goal_id=goal_id, reason=reason)
    if verb == "cancel":
        goal_id, reason = _tail_parts(value.strip()[len("cancel"):])
        if not goal_id:
            return "usage: /goal cancel <goal-id> [reason]"
        return GoalCommandSpec(action="cancel", goal_id=goal_id, reason=reason)
    if verb == "run":
        max_continuations = _parse_goal_run_limit(parts[1:])
        if max_continuations is None:
            return "usage: /goal run --max N"
        return GoalCommandSpec(
            action="run_until_idle",
            max_continuations=max_continuations,
        )
    return f"unsupported goal command: {verb}"


def _tail_parts(value: str) -> tuple[str, str]:
    parts = value.strip().split(maxsplit=1)
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1].strip()


def _parse_goal_run_limit(parts: list[str]) -> int | None:
    if len(parts) != 2 or parts[0] != "--max":
        return None
    try:
        value = int(parts[1])
    except ValueError:
        return None
    return value if value > 0 else None


def _live_command_error(
    command: str,
    detail: str,
    state: ProductShellState,
) -> ReplayShellCommandResult:
    return ReplayShellCommandResult(
        command=command,
        status="error",
        detail=detail,
        state=state,
    )


def _task_output_inspect_target(
    state: ProductShellState,
    target: str,
) -> tuple[str | None, str | None]:
    if target and target != "selected":
        return target, None
    detail = state.selected_detail
    if detail is None:
        return None, "select a task or task-output artifact before inspecting output"
    if detail.kind == "task":
        return detail.object_id, None
    if detail.kind != "artifact":
        return None, "selected object is not a task or task-output artifact"
    row = next(
        (
            artifact
            for artifact in state.artifacts
            if artifact.object_key == detail.object_key
            or artifact.artifact_id == detail.object_id
        ),
        None,
    )
    if row is None or row.kind != "task_output":
        return None, "selected artifact is not task output"
    task_id = _metadata_item(row.metadata, "task_id")
    if isinstance(task_id, str) and task_id:
        return task_id, None
    return row.owner_id or row.artifact_id, None


def _metadata_item(
    metadata: tuple[tuple[str, object], ...],
    key: str,
) -> object | None:
    return next((value for item_key, value in metadata if item_key == key), None)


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
