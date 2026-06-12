from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
from typing import Protocol

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    Select,
    Static,
)

from raygent_tui.adapters.sdk import RaygentSDKUnavailableError
from raygent_tui.adapters.discovery import discover_transcript_sessions
from raygent_tui.control import (
    ControlActivityItem,
    ControlAction,
    ControlConversationMessage,
    ControlRepoGroup,
    ControlSessionRow,
    ControlSessionDetail,
    ControlUiState,
    ControlObjectRef,
    control_session_detail_from_operator_session,
    control_action_for_command,
    control_action_for_id,
    control_action_status,
    control_actions,
    control_inspector_detail_for_ref,
    control_inspector_detail_for_activity,
    control_model_option,
    control_model_options,
    control_state_path,
    group_discovered_sessions,
    parse_control_composer_command,
    session_detail_for_row,
)
from raygent_tui.live_control import (
    LiveControlSnapshot,
    LiveRunState,
    LiveSDKController,
)
from raygent_tui.live_sdk import (
    LivePermissionController,
    LiveSDKLaunchConfig,
    ProviderLoadError,
    create_live_sdk_session,
)
from raygent_tui.views.decisions import PermissionDecisionDialog

class LiveSessionFactory(Protocol):
    def __call__(
        self,
        config: LiveSDKLaunchConfig,
        *,
        permission_responder: object | None = None,
    ) -> object: ...


class ControlScreen(Screen):
    BINDINGS = [
        Binding("q", "quit", "Quit"),
    ]

    DEFAULT_CSS = """
    #control-shell {
        height: 1fr;
        background: $background;
    }

    #control-session-rail {
        width: 30;
        border-right: solid $surface;
        padding: 0 1;
        background: $surface;
    }

    #control-session-rail-title {
        text-style: bold;
        margin-top: 1;
    }

    #control-session-rail-caption {
        color: $text-muted;
        height: 1;
    }

    #control-session-rail-status {
        color: $text-muted;
        margin: 1 0 0 0;
    }

    #control-session-rail-live {
        height: 3;
        color: $success;
        margin-bottom: 1;
    }

    #control-session-rail-list {
        height: 1fr;
    }

    .control-repo-header {
        text-style: bold;
        color: $accent;
    }

    .control-session-row {
        height: 4;
        padding: 0 1;
    }

    .control-session-live {
        color: $success;
    }

    .control-session-waiting {
        color: $warning;
    }

    .control-session-error {
        color: $error;
    }

    .control-session-replay {
        color: $text;
    }

    #control-main {
        width: 1fr;
        padding: 0 1;
    }

    #control-title {
        text-style: bold;
        margin-top: 1;
        height: 2;
    }

    #control-live-pulse {
        height: 3;
        border: solid $accent;
        padding: 0 1;
        margin: 0 0 1 0;
        background: $boost;
    }

    #control-toolbar {
        height: 2;
        margin-bottom: 0;
    }

    #control-toolbar-status {
        width: 1fr;
        color: $text-muted;
        padding: 0 1;
    }

    .control-toolbar-chip {
        width: 12;
        height: 2;
        border: solid $surface;
        padding: 0 1;
        color: $accent;
    }

    #control-settings-strip {
        height: 2;
        border: solid $surface;
        padding: 0 1;
        margin-bottom: 1;
    }

    #control-settings-strip.control-settings-open {
        height: 4;
    }

    #control-settings-strip.control-settings-closed {
        height: 2;
    }

    #control-model-settings {
        width: 1fr;
        color: $text-muted;
        padding-right: 1;
    }

    #control-live-options {
        width: 42;
        height: 3;
    }

    .control-setting-field {
        width: 1fr;
        padding: 0 1;
    }

    .control-field-label {
        color: $text-muted;
        height: 1;
    }

    #control-command-palette {
        height: 2;
        border: solid $surface;
        padding: 0 1;
        margin-bottom: 1;
    }

    #control-command-palette.control-command-palette-open {
        height: 6;
    }

    #control-command-palette.control-command-palette-closed {
        height: 2;
    }

    #control-command-palette-status {
        color: $text-muted;
        height: 1;
    }

    #control-command-row-primary {
        height: 2;
    }

    #control-command-row-secondary {
        height: 2;
    }

    .control-command-button {
        height: 2;
    }

    #control-inspector {
        width: 36;
        border-left: solid $surface;
        padding: 0 1;
        background: $panel;
    }

    #control-inspector.control-inspector-closed {
        width: 13;
    }

    #control-inspector.control-inspector-open {
        width: 36;
    }

    #control-inspector-title {
        text-style: bold;
        margin-top: 1;
    }

    #control-inspector-toggle {
        height: 2;
        color: $accent;
        padding: 0 1;
        border: solid $surface;
        margin-bottom: 1;
    }

    #control-tabs {
        color: $accent;
        margin-bottom: 1;
    }

    .control-inspector-tab {
        text-style: bold;
        margin-top: 1;
    }

    #control-conversation {
        height: 1fr;
        border: solid $surface;
        padding: 0 1;
        background: $panel;
    }

    .control-message {
        margin-bottom: 0;
    }

    .control-chat-message {
        height: auto;
        padding: 0 1;
    }

    .control-message-user {
        text-style: bold;
        color: $accent;
    }

    .control-message-agent {
        color: $text;
    }

    .control-mini-timeline-title {
        color: $text-muted;
        text-style: bold;
        padding: 0 1;
    }

    .control-activity-chip {
        height: 2;
        padding: 0 1;
        margin-bottom: 0;
    }

    .control-activity-row {
        height: 2;
        padding: 0 1;
        margin-bottom: 0;
        border-left: solid $accent;
    }

    .control-activity-tool {
        color: $accent;
    }

    .control-activity-permission {
        color: $warning;
    }

    .control-activity-agent-loop {
        color: $text-muted;
    }

    .control-activity-artifact {
        color: $success;
    }

    #control-activity {
        height: 1;
        color: $text-muted;
        padding: 0 1;
    }

    #control-stage-footer {
        height: 2;
    }

    #control-live-position {
        width: 18;
        height: 2;
        color: $warning;
        border: solid $surface;
        padding: 0 1;
    }

    #control-composer-hint {
        width: 1fr;
        height: 2;
        color: $text-muted;
        padding: 0 1;
    }

    #control-composer {
        margin-top: 0;
    }
    """

    def __init__(
        self,
        base_dir: str | Path = ".raygent/transcripts",
        *,
        state_path: str | Path | None = None,
        groups: tuple[ControlRepoGroup, ...] | None = None,
        live_session_factory: LiveSessionFactory | None = None,
    ) -> None:
        super().__init__()
        self._base_dir = Path(base_dir)
        self._state_path = Path(state_path) if state_path is not None else control_state_path()
        self._groups = groups
        self._state = ControlUiState.load(self._state_path)
        self._activity_items: dict[str, ControlActivityItem] = {}
        self._selected_activity_id: str | None = None
        self._selected_detail: ControlSessionDetail | None = None
        self._selected_object_ref: ControlObjectRef | None = None
        self._live_session_factory = live_session_factory or create_live_sdk_session
        self._live_controller: LiveSDKController | None = None
        self._live_run_task: asyncio.Task[None] | None = None
        self._live_permission_task: asyncio.Task[None] | None = None
        self._live_render_generation = 0
        self._live_provider_model: str | None = None
        self._live_pending_permissions: dict[str, object] = {}
        self._live_permission_history: list[str] = []
        self._session_rows_by_index: dict[int, ControlSessionRow] = {}
        self._settings_open = False
        self._commands_open = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Horizontal(
            Vertical(
                Label("Sessions", id="control-session-rail-title"),
                Static("Grouped by repo, latest first", id="control-session-rail-caption"),
                Static("", id="control-session-rail-status"),
                Static("Live work\nReady", id="control-session-rail-live"),
                ListView(id="control-session-rail-list"),
                id="control-session-rail",
            ),
            Vertical(
                Static("Raygent Control Console\nLive cockpit", id="control-title"),
                Static("Runtime pulse loading.", id="control-live-pulse"),
                Horizontal(
                    Button("Model", id="control-model-button", compact=True),
                    Button("Commands", id="control-command-palette-button", compact=True),
                    Static("Settings", id="control-settings-button", classes="control-toolbar-chip"),
                    Static("Prompt-first command deck", id="control-toolbar-status"),
                    id="control-toolbar",
                ),
                Horizontal(
                    Static(
                        _model_settings_text(self._state.preferred_provider),
                        id="control-model-settings",
                    ),
                    Horizontal(
                        Vertical(
                            Label("Tools", classes="control-field-label"),
                            Select(
                                (("No tools", "none"), ("File tools", "file"), ("Project tools", "project")),
                                value="none",
                                id="control-tools",
                            ),
                            classes="control-setting-field",
                        ),
                        Vertical(
                            Label("Context", classes="control-field-label"),
                            Select(
                                (("No context", "none"), ("Environment", "environment"), ("Project", "project")),
                                value="none",
                                id="control-context",
                            ),
                            classes="control-setting-field",
                        ),
                        Vertical(
                            Label("Permission", classes="control-field-label"),
                            Select(
                                (("Default", "default"), ("Accept edits", "acceptEdits"), ("Do not ask", "dontAsk"), ("Plan", "plan")),
                                value="default",
                                id="control-permission-mode",
                            ),
                            classes="control-setting-field",
                        ),
                        id="control-live-options",
                    ),
                    id="control-settings-strip",
                    classes="control-settings-closed",
                ),
                Vertical(
                    Static("Command deck closed.", id="control-command-palette-status"),
                    Horizontal(
                        *(
                            Button(
                                action.label,
                                id=f"control-command-{action.id}",
                                compact=True,
                                classes="control-command-button",
                            )
                            for action in control_actions()[:4]
                        ),
                        id="control-command-row-primary",
                    ),
                    Horizontal(
                        *(
                            Button(
                                action.label,
                                id=f"control-command-{action.id}",
                                compact=True,
                                classes="control-command-button",
                            )
                            for action in control_actions()[4:]
                        ),
                        id="control-command-row-secondary",
                    ),
                    id="control-command-palette",
                    classes="control-command-palette-closed",
                ),
                Vertical(
                    id="control-conversation",
                ),
                Vertical(
                    Static("Mini timeline: select chips for inspector details.", id="control-activity-title"),
                    id="control-activity",
                ),
                Horizontal(
                    Static("Live", id="control-live-position"),
                    Static(
                        _composer_hint_text(self._state.preferred_provider),
                        id="control-composer-hint",
                    ),
                    id="control-stage-footer",
                ),
                Input(
                    placeholder=_composer_placeholder(self._state.preferred_provider),
                    id="control-composer",
                ),
                id="control-main",
            ),
            Vertical(
                Static("Inspector\nSelected object", id="control-inspector-title"),
                Static("Open", id="control-inspector-toggle"),
                Static(
                    "Inspector collapsed - select a chip, permission, or Details.",
                    id="control-tabs",
                ),
                Static("Events", classes="control-inspector-tab control-inspector-section"),
                Static(
                    "No event selected.",
                    id="control-inspector-events",
                    classes="control-inspector-section",
                ),
                Static(
                    "Reasoning / Agent Loop",
                    classes="control-inspector-tab control-inspector-section",
                ),
                Static(
                    "No agent-loop activity selected.",
                    id="control-inspector-agent-loop",
                    classes="control-inspector-section",
                ),
                Static("Permissions", classes="control-inspector-tab control-inspector-section"),
                Static(
                    "No permission selected.",
                    id="control-inspector-permissions",
                    classes="control-inspector-section",
                ),
                Static("Tools", classes="control-inspector-tab control-inspector-section"),
                Static(
                    "No tool selected.",
                    id="control-inspector-tools",
                    classes="control-inspector-section",
                ),
                Static("Artifacts", classes="control-inspector-tab control-inspector-section"),
                Static(
                    "No artifact selected.",
                    id="control-inspector-artifacts",
                    classes="control-inspector-section",
                ),
                id="control-inspector",
                classes="control-inspector-open"
                if self._state.inspector_open
                else "control-inspector-closed",
            ),
            id="control-shell",
        )
        yield Footer()

    def on_mount(self) -> None:
        groups = self._groups
        if groups is None:
            groups = group_discovered_sessions(
                discover_transcript_sessions(self._base_dir)
            )
        self._groups = groups

        status = self.query_one("#control-session-rail-status", Static)
        session_list = self.query_one("#control-session-rail-list", ListView)
        if not groups:
            status.update(f"No sessions found in {self._base_dir}.")
        else:
            session_count = sum(len(group.sessions) for group in groups)
            status.update(f"{session_count} session(s) in {len(groups)} repo group(s).")

        first_row = None
        selected_row = None
        selected_index = None
        self._session_rows_by_index = {}
        for group in groups:
            session_list.append(
                ListItem(Label(f"Repo: {group.sessions[0].repo_label}", classes="control-repo-header"))
            )
            for session in group.sessions:
                if first_row is None:
                    first_row = session
                row_index = len(session_list.children)
                session_list.append(
                    ListItem(
                        Static(
                            _session_row_text(session),
                            id=f"control-session-row-{_css_safe_fragment(session.session_id)}",
                            classes=_session_row_classes(session),
                        )
                    )
                )
                self._session_rows_by_index[row_index] = session
                if (
                    session.repo == self._state.selected_repo
                    and session.session_id == self._state.selected_session_id
                ):
                    selected_row = session
                    selected_index = row_index

        selected_row = selected_row or first_row
        if selected_index is not None:
            session_list.index = selected_index

        if selected_row is not None:
            self._select_session_row(selected_row)
        self._sync_inspector_visibility()
        self._sync_command_palette_visibility()
        self._sync_settings_visibility()

    async def on_unmount(self) -> None:
        if self._live_run_task is not None and not self._live_run_task.done():
            self._live_run_task.cancel()
            if self._live_controller is not None:
                self._live_controller.abort_attached()
            with suppress(asyncio.CancelledError):
                await self._live_run_task
        if self._live_controller is not None:
            self._live_controller.close_permission_controller()
        if (
            self._live_permission_task is not None
            and not self._live_permission_task.done()
        ):
            self._live_permission_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._live_permission_task
        if self._live_controller is not None:
            await self._live_controller.close_attached()

    def _render_selected_session(self, selected_row: object) -> None:
        detail = session_detail_for_row(selected_row)
        self._render_session_detail(detail)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if event.list_view.id != "control-session-rail-list":
            return
        selected_row = self._session_rows_by_index.get(event.index)
        if selected_row is None:
            return
        self._select_session_row(selected_row)
        event.stop()

    def _select_session_row(self, selected_row: ControlSessionRow) -> None:
        self._state = ControlUiState(
            selected_repo=selected_row.repo,
            selected_session_id=selected_row.session_id,
            inspector_open=self._state.inspector_open,
            preferred_provider=self._state.preferred_provider,
            at_live_bottom=self._state.at_live_bottom,
        )
        self._state.save(self._state_path)
        self._render_selected_session(selected_row)

    def _render_session_detail(
        self,
        detail: ControlSessionDetail,
        *,
        activity_id_prefix: str = "control-activity",
    ) -> None:
        conversation = self.query_one("#control-conversation", Vertical)
        live_position = self.query_one("#control-live-position", Static)
        events_panel = self.query_one("#control-inspector-events", Static)
        agent_loop_panel = self.query_one("#control-inspector-agent-loop", Static)
        permissions_panel = self.query_one("#control-inspector-permissions", Static)
        tools_panel = self.query_one("#control-inspector-tools", Static)
        artifacts_panel = self.query_one("#control-inspector-artifacts", Static)

        conversation.remove_children()
        self._selected_detail = detail
        self._activity_items = {}
        self._selected_activity_id = None
        self._selected_object_ref = (
            detail.spine.session.ref if detail.spine.session is not None else None
        )
        activity_index = 0
        for message in detail.messages:
            conversation.mount(
                Static(
                    _message_text(message),
                    classes=_message_classes(message),
                )
            )
            if message.role == "agent" and message.activity:
                conversation.mount(
                    Static(
                        _mini_timeline_title(message.activity),
                        classes="control-activity-title control-mini-timeline-title",
                    )
                )
                for item in message.activity:
                    activity_id = f"{activity_id_prefix}-{activity_index}"
                    activity_index += 1
                    self._activity_items[activity_id] = item
                    if self._selected_activity_id is None and item == detail.selected_activity:
                        self._selected_activity_id = activity_id
                    conversation.mount(
                        Static(
                            _activity_chip_text(item),
                            id=activity_id,
                            classes=_activity_chip_classes(item),
                        )
                    )

        if self._selected_activity_id is not None:
            selected = self._activity_items[self._selected_activity_id]
            self._selected_object_ref = selected.object_ref
            self._route_activity_to_inspector(
                selected,
                events_panel=events_panel,
                agent_loop_panel=agent_loop_panel,
                permissions_panel=permissions_panel,
                tools_panel=tools_panel,
                artifacts_panel=artifacts_panel,
            )

        if self._state.at_live_bottom:
            live_position.update("Live")
        else:
            live_position.update("Jump to live")
        self._update_live_pulse()

    def on_click(self, event: events.Click) -> None:
        widget = event.widget
        if widget.id == "control-jump-live" or widget.id == "control-live-position":
            self._jump_to_live()
            event.stop()
            return
        if widget.id == "control-inspector-toggle":
            self._set_inspector_open(not self._state.inspector_open)
            event.stop()
            return
        if widget.id == "control-settings-button":
            self._toggle_settings_drawer()
            event.stop()
            return
        activity_id = widget.id
        if not widget.has_class("control-activity-row") or activity_id is None:
            return
        selected = self._activity_items.get(activity_id)
        if selected is None:
            return
        self._selected_activity_id = activity_id
        self._set_inspector_open(True)
        self._route_activity_to_inspector(
            selected,
            events_panel=self.query_one("#control-inspector-events", Static),
            agent_loop_panel=self.query_one("#control-inspector-agent-loop", Static),
            permissions_panel=self.query_one("#control-inspector-permissions", Static),
            tools_panel=self.query_one("#control-inspector-tools", Static),
            artifacts_panel=self.query_one("#control-inspector-artifacts", Static),
        )
        event.stop()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "control-model-button":
            self._open_model_settings()
            event.stop()
        elif button_id == "control-command-palette-button":
            self._toggle_command_palette()
            event.stop()
        elif button_id and button_id.startswith("control-command-"):
            self._run_palette_action(button_id.removeprefix("control-command-"))
            event.stop()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "control-composer":
            return
        command = parse_control_composer_command(event.value)
        if command is None:
            prompt = event.value.strip()
            if prompt:
                self._start_live_session(prompt)
                event.input.value = ""
                event.stop()
            return
        if command.name == "model":
            action = control_action_for_command(command.name)
        else:
            action = control_action_for_command(command.name)
        if action is not None:
            self._run_control_action(action, argument=command.argument or None)
            event.input.value = ""
            event.stop()
            return
        self.query_one("#control-command-palette-status", Static).update(
            f"Unknown command: /{command.name}"
        )
        event.stop()

    def _route_activity_to_inspector(
        self,
        selected: ControlActivityItem,
        *,
        events_panel: Static,
        agent_loop_panel: Static | None,
        permissions_panel: Static | None,
        tools_panel: Static | None,
        artifacts_panel: Static | None,
    ) -> None:
        self._selected_object_ref = selected.object_ref
        if self._selected_detail is None:
            inspector_text = _inspector_detail(selected)
            section = "permissions" if selected.kind == "permission" else selected.kind
        else:
            detail = control_inspector_detail_for_activity(
                self._selected_detail.spine,
                selected,
            )
            inspector_text = detail.text
            section = detail.section
        target = _inspector_target_for_activity(selected, section)
        _update_inspector_target(
            target,
            inspector_text,
            events_panel=events_panel,
            agent_loop_panel=agent_loop_panel,
            permissions_panel=permissions_panel,
            tools_panel=tools_panel,
            artifacts_panel=artifacts_panel,
        )

    def _open_model_settings(self, profile_id: str | None = None) -> bool:
        self._settings_open = True
        self._sync_settings_visibility()
        if profile_id:
            known_profiles = {option.profile for option in control_model_options()}
            if profile_id not in known_profiles:
                self.query_one("#control-model-settings", Static).update(
                    _model_settings_text(
                        self._state.preferred_provider,
                        note=f"Unknown provider profile: {profile_id}",
                    )
                )
                self.query_one("#control-command-palette-status", Static).update(
                    f"Unknown provider profile: {profile_id}"
                )
                return False
            self._state = ControlUiState(
                selected_repo=self._state.selected_repo,
                selected_session_id=self._state.selected_session_id,
                inspector_open=self._state.inspector_open,
                preferred_provider=profile_id,
                at_live_bottom=self._state.at_live_bottom,
            )
            self._state.save(self._state_path)
            self.query_one("#control-composer", Input).placeholder = _composer_placeholder(
                profile_id
            )
            self.query_one("#control-composer-hint", Static).update(
                _composer_hint_text(profile_id)
            )
        self.query_one("#control-model-settings", Static).update(
            _model_settings_text(self._state.preferred_provider)
        )
        self._update_live_pulse()
        return True

    def _show_command_palette(self) -> None:
        self._commands_open = True
        self._sync_command_palette_visibility()
        self.query_one("#control-command-palette-status", Static).update(
            _command_center_status_text()
        )

    def _toggle_command_palette(self) -> None:
        self._commands_open = not self._commands_open
        self._sync_command_palette_visibility()
        if self._commands_open:
            self.query_one("#control-command-palette-status", Static).update(
                _command_center_status_text()
            )
        else:
            self.query_one("#control-command-palette-status", Static).update(
                "Command deck closed."
            )

    def _run_palette_action(self, action: str) -> None:
        control_action = control_action_for_id(action)
        if control_action is None:
            self.query_one("#control-command-palette-status", Static).update(
                f"Unknown command: {_palette_action_label(action)}"
            )
            return
        self._run_control_action(control_action)

    def _run_control_action(
        self,
        action: ControlAction,
        *,
        argument: str | None = None,
    ) -> None:
        if action.id in {"model", "settings"}:
            if self._open_model_settings(argument):
                self.query_one("#control-command-palette-status", Static).update(
                    f"Selected command: {action.label}"
                )
        elif action.id == "event-log":
            self._set_inspector_open(True)
            self.query_one("#control-inspector-events", Static).update(
                "Event log selected."
            )
            self.query_one("#control-command-palette-status", Static).update(
                f"Selected command: {action.label}"
            )
        elif action.id == "details":
            self._show_selected_object_details()
        elif action.id == "abort":
            self._abort_live_run()
        else:
            self.query_one("#control-command-palette-status", Static).update(
                control_action_status(action, selected_ref=self._selected_object_ref)
            )

    def _show_selected_object_details(self) -> None:
        if self._selected_detail is None or self._selected_object_ref is None:
            self.query_one("#control-command-palette-status", Static).update(
                "Select an object before opening details."
            )
            return
        self._set_inspector_open(True)
        detail = control_inspector_detail_for_ref(
            self._selected_detail.spine,
            self._selected_object_ref,
        )
        _update_inspector_target(
            _inspector_target_for_ref(self._selected_object_ref, detail.section),
            detail.text,
            events_panel=self.query_one("#control-inspector-events", Static),
            agent_loop_panel=self.query_one("#control-inspector-agent-loop", Static),
            permissions_panel=self.query_one("#control-inspector-permissions", Static),
            tools_panel=self.query_one("#control-inspector-tools", Static),
            artifacts_panel=self.query_one("#control-inspector-artifacts", Static),
        )
        self.query_one("#control-command-palette-status", Static).update(
            "Selected command: Details"
        )

    def _start_live_session(self, prompt: str) -> None:
        if self._live_run_task is not None and not self._live_run_task.done():
            self.query_one("#control-command-palette-status", Static).update(
                "Raygent control run is still running."
            )
            return
        if (
            self._live_controller is not None
            and self._live_controller.accepting_prompts
        ):
            self._start_live_turn(prompt)
            return
        provider_profile = self._state.preferred_provider
        if provider_profile is None or provider_profile == "custom":
            self.query_one("#control-command-palette-status", Static).update(
                "Select a provider profile with /model before starting a live session."
            )
            return
        cwd = self._state.selected_repo
        if not cwd:
            self.query_one("#control-command-palette-status", Static).update(
                "Select a repo session before starting a live Raygent session."
            )
            return
        tools = _select_value(self.query_one("#control-tools", Select), default="none")
        context = _select_value(self.query_one("#control-context", Select), default="none")
        permission_mode = _select_value(
            self.query_one("#control-permission-mode", Select),
            default="default",
        )
        permission_controller = LivePermissionController() if tools != "none" else None
        config = LiveSDKLaunchConfig(
            provider=None,
            model=None,
            prompt=prompt,
            cwd=cwd,
            tools=tools,  # type: ignore[arg-type]
            context=context,  # type: ignore[arg-type]
            permission_mode=permission_mode,  # type: ignore[arg-type]
            provider_profile=provider_profile,  # type: ignore[arg-type]
        )
        try:
            attached = self._live_session_factory(
                config,
                permission_responder=(
                    permission_controller.respond
                    if permission_controller is not None
                    else None
                ),
            )
        except (ProviderLoadError, RaygentSDKUnavailableError, ValueError) as exc:
            self.query_one("#control-command-palette-status", Static).update(
                f"Could not start live Raygent session: {exc}"
            )
            return
        self._live_controller = LiveSDKController(
            attached,  # type: ignore[arg-type]
            prompt,
            label="Raygent Control",
            session_id=getattr(attached, "session_id", None),
            permission_controller=permission_controller,
        )
        self._live_provider_model = _live_provider_model(
            provider_profile,
            attached=attached,
        )
        if permission_controller is not None:
            self._live_permission_task = asyncio.create_task(
                self._pump_live_permissions()
            )
        self._start_live_turn(prompt)

    def _start_live_turn(self, prompt: str) -> None:
        if self._live_controller is None:
            return
        turn_number = self._live_controller.begin_turn(prompt)
        status = self._live_controller.running_status(turn_number)
        self.query_one("#control-command-palette-status", Static).update(status)
        self._update_live_pulse(status=status)
        self._render_live_snapshot(self._live_controller.snapshot(state="running"))
        self._live_run_task = asyncio.create_task(
            self._run_live_prompt(prompt, turn_number)
        )

    async def _run_live_prompt(self, prompt: str, turn_number: int) -> None:
        if self._live_controller is None:
            return
        controller = self._live_controller
        try:
            self.query_one("#control-command-palette-status", Static).update(
                controller.running_status(turn_number)
            )
            snapshot = await controller.run_turn(
                prompt,
                on_recorded=lambda _message: self._render_live_snapshot(
                    controller.snapshot(state="running")
                ),
            )
            if controller.turn_aborted:
                close_error = await controller.close_after_abort()
                if close_error is None:
                    snapshot = controller.snapshot(state="aborted_closed")
                else:
                    snapshot = controller.snapshot(state="aborted")
            self._render_live_snapshot(snapshot)
            if controller.turn_aborted and close_error is not None:
                self.query_one("#control-command-palette-status", Static).update(
                    close_error
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - exercised through UI tests indirectly
            state: LiveRunState = "failed"
            close_error = None
            controller.capture_active_events_as_completed()
            if controller.turn_aborted:
                close_error = await controller.close_after_abort()
                if close_error is None:
                    state = "aborted_closed"
                else:
                    state = "aborted"
            self._render_live_snapshot(controller.snapshot(state=state))
            if close_error is not None:
                self.query_one("#control-command-palette-status", Static).update(
                    close_error
                )
            elif state != "aborted_closed":
                self.query_one("#control-command-palette-status", Static).update(
                    f"Raygent control run failed: {exc}"
                )
        finally:
            if asyncio.current_task() is self._live_run_task:
                self._live_run_task = None

    async def _pump_live_permissions(self) -> None:
        if self._live_controller is None:
            return
        controller = self._live_controller
        while True:
            ask = await controller.next_permission_ask()
            if ask is None:
                return
            self._track_live_permission_ask(ask.summary)
            self._render_live_snapshot(controller.snapshot(state="running"))
            self._render_live_permission_status()
            loop = asyncio.get_running_loop()
            decision_future: asyncio.Future[object | None] = loop.create_future()

            def _resolve(decision: object | None) -> None:
                if not decision_future.done():
                    decision_future.set_result(decision)

            await self.app.push_screen(
                PermissionDecisionDialog(ask.summary),
                callback=_resolve,
            )
            decision = await decision_future
            controller.resolve_permission_ask(ask, decision)
            self._resolve_live_permission_ask(ask.summary, decision)
            await asyncio.sleep(0)
            self._render_live_snapshot(controller.snapshot(state="running"))
            self._render_live_permission_status()

    def _abort_live_run(self) -> None:
        if (
            self._live_controller is None
            or self._live_run_task is None
            or self._live_run_task.done()
        ):
            self.query_one("#control-command-palette-status", Static).update(
                "No active live Raygent run to abort."
            )
            self._update_live_pulse(status="No active live Raygent run.")
            return
        self._live_controller.request_abort()
        self.query_one("#control-command-palette-status", Static).update(
            "Abort requested - waiting for Raygent to stop."
        )
        self._update_live_pulse(status="Abort requested - waiting for Raygent.")

    def _render_live_snapshot(self, snapshot: LiveControlSnapshot) -> None:
        attached = self._live_controller.attached if self._live_controller else None
        detail = control_session_detail_from_operator_session(
            _live_session_row(
                snapshot,
                repo=self._state.selected_repo or "",
                attached=attached,
                provider_model=self._live_provider_model,
            ),
            snapshot.session,
            prompts=snapshot.submitted_prompts,
        )
        self._live_render_generation += 1
        self._render_session_detail(
            detail,
            activity_id_prefix=f"control-live-{self._live_render_generation}-activity",
        )
        self.query_one("#control-command-palette-status", Static).update(snapshot.status)
        self.query_one("#control-live-position", Static).update(snapshot.status)
        self._update_live_pulse(status=snapshot.status)

    def _track_live_permission_ask(self, summary: object) -> None:
        self._live_pending_permissions[_permission_summary_id(summary)] = summary

    def _resolve_live_permission_ask(
        self,
        summary: object,
        decision: object | None,
    ) -> None:
        summary_id = _permission_summary_id(summary)
        self._live_pending_permissions.pop(summary_id, None)
        behavior = getattr(decision, "behavior", None) or "deny"
        self._live_permission_history.insert(
            0,
            f"{_permission_summary_label(summary)}: {behavior}",
        )
        del self._live_permission_history[5:]

    def _render_live_permission_status(self) -> None:
        if self._live_pending_permissions:
            self._set_inspector_open(True)
            lines = ["Pending live permissions"]
            lines.extend(
                _permission_summary_label(summary)
                for summary in self._live_pending_permissions.values()
            )
            rendered = "\n".join(lines)
            self.query_one("#control-inspector-permissions", Static).update(rendered)
            self.query_one("#control-command-palette-status", Static).update(
                lines[1] if len(lines) > 1 else "Permission pending."
            )
            self.query_one("#control-live-position", Static).update(
                "Permission pending"
            )
            self._update_live_pulse(status="Permission pending")
            return
        if self._live_permission_history:
            self.query_one("#control-inspector-permissions", Static).update(
                "Recent permission decisions\n"
                + "\n".join(self._live_permission_history)
            )
        self._update_live_pulse()

    def _jump_to_live(self) -> None:
        if self._state.at_live_bottom:
            self.query_one("#control-command-palette-status", Static).update(
                "Already showing live output."
            )
            return
        self._state = ControlUiState(
            selected_repo=self._state.selected_repo,
            selected_session_id=self._state.selected_session_id,
            inspector_open=self._state.inspector_open,
            preferred_provider=self._state.preferred_provider,
            at_live_bottom=True,
        )
        self._state.save(self._state_path)
        self.query_one("#control-live-position", Static).update("Live")
        self.query_one("#control-command-palette-status", Static).update(
            "Jumped to live output."
        )

    def _set_inspector_open(self, is_open: bool) -> None:
        if self._state.inspector_open == is_open:
            self._sync_inspector_visibility()
            return
        self._state = ControlUiState(
            selected_repo=self._state.selected_repo,
            selected_session_id=self._state.selected_session_id,
            inspector_open=is_open,
            preferred_provider=self._state.preferred_provider,
            at_live_bottom=self._state.at_live_bottom,
        )
        self._state.save(self._state_path)
        self._sync_inspector_visibility()

    def _sync_inspector_visibility(self) -> None:
        inspector = self.query_one("#control-inspector")
        if self._state.inspector_open:
            inspector.remove_class("control-inspector-closed")
            inspector.add_class("control-inspector-open")
            self.query_one("#control-inspector-toggle", Static).update("Close")
            self.query_one("#control-tabs", Static).update(
                "Events | Agent Loop | Permissions | Tools | Artifacts"
            )
        else:
            inspector.remove_class("control-inspector-open")
            inspector.add_class("control-inspector-closed")
            self.query_one("#control-inspector-toggle", Static).update("Open")
            self.query_one("#control-tabs", Static).update(
                "Collapsed - select chip, permission, or Details"
            )
        for widget in self.query(".control-inspector-section"):
            widget.display = self._state.inspector_open

    def _sync_command_palette_visibility(self) -> None:
        palette = self.query_one("#control-command-palette")
        if self._commands_open:
            palette.remove_class("control-command-palette-closed")
            palette.add_class("control-command-palette-open")
        else:
            palette.remove_class("control-command-palette-open")
            palette.add_class("control-command-palette-closed")

    def _toggle_settings_drawer(self) -> None:
        self._settings_open = not self._settings_open
        self._sync_settings_visibility()
        status = "Settings drawer open." if self._settings_open else "Settings drawer quiet."
        self.query_one("#control-toolbar-status", Static).update(status)
        self.query_one("#control-command-palette-status", Static).update(status)
        if self._settings_open:
            self.query_one("#control-model-settings", Static).update(
                _model_settings_text(self._state.preferred_provider)
            )

    def _sync_settings_visibility(self) -> None:
        settings = self.query_one("#control-settings-strip")
        if self._settings_open:
            settings.remove_class("control-settings-closed")
            settings.add_class("control-settings-open")
        else:
            settings.remove_class("control-settings-open")
            settings.add_class("control-settings-closed")

    def _update_live_pulse(self, *, status: str | None = None) -> None:
        pulse = self.query_one("#control-live-pulse", Static)
        detail = self._selected_detail
        session = detail.spine.session if detail is not None else None
        provider_model = session.provider_model if session is not None else ""
        pulse.update(
            _live_pulse_text(
                preferred_provider=self._state.preferred_provider,
                repo=self._state.selected_repo,
                session_id=self._state.selected_session_id,
                provider_model=provider_model,
                status=status,
                permission_count=len(self._live_pending_permissions),
            )
        )


def _live_session_row(
    snapshot: LiveControlSnapshot,
    *,
    repo: str,
    attached: object | None,
    provider_model: str | None,
) -> ControlSessionRow:
    repo_label = Path(repo).name if repo else "live"
    transcript_path = getattr(attached, "transcript_path", None)
    return ControlSessionRow(
        repo=repo,
        repo_label=repo_label,
        session_id=snapshot.session_id,
        title=snapshot.label,
        last_prompt=snapshot.active_prompt,
        status=snapshot.state,
        provider_model=provider_model or _live_provider_model(None, attached=attached),
        last_used=_live_last_used(snapshot),
        updated_at=snapshot.session.summary.updated_at,
        transcript_path=Path(str(transcript_path or "")),
    )


def _live_provider_model(
    preferred_provider: str | None,
    *,
    attached: object | None,
) -> str:
    attached_model = getattr(attached, "model", None)
    if isinstance(attached_model, str) and attached_model:
        provider = getattr(attached, "provider_profile", None)
        if isinstance(provider, str) and provider and provider != "custom":
            return f"{provider}/{attached_model}"
        return attached_model
    selected = control_model_option(preferred_provider)
    if selected.profile == "custom":
        return selected.default_model
    return f"{selected.profile}/{selected.default_model}"


def _live_last_used(snapshot: LiveControlSnapshot) -> str:
    updated_at = snapshot.session.summary.updated_at
    if updated_at is None:
        return "live"
    return str(updated_at)


def _permission_summary_id(summary: object) -> str:
    value = getattr(summary, "id", None)
    return str(value) if value else f"permission:{id(summary)}"


def _permission_summary_label(summary: object) -> str:
    tool_name = getattr(summary, "tool_name", None) or "tool"
    state = getattr(summary, "state", None) or "pending"
    scope = getattr(summary, "affected_scope", None) or ""
    choices = getattr(summary, "choices", ()) or ()
    parts = [f"Permission {state}: {tool_name}"]
    if scope:
        parts.append(f"scope={scope}")
    if choices:
        parts.append(f"choices={', '.join(str(choice) for choice in choices)}")
    return " | ".join(parts)


def _session_row_text(session: ControlSessionRow) -> str:
    badge = _session_badge(session.status)
    return "\n".join(
        (
            f"[{badge}] {session.title}",
            session.last_prompt or "(no prompt)",
            f"{session.status} | {session.provider_model}",
            session.last_used,
        )
    )


def _session_row_classes(session: ControlSessionRow) -> str:
    return (
        "control-session-row "
        f"control-session-{_css_safe_fragment(_session_badge(session.status))}"
    )


def _session_badge(status: str) -> str:
    normalized = status.strip().lower()
    if normalized in {"live", "running", "active"}:
        return "live"
    if normalized in {"waiting", "pending", "permission", "blocked"}:
        return "waiting"
    if normalized in {"error", "failed", "failure"}:
        return "error"
    return "replay"


def _inspector_target_for_activity(
    item: ControlActivityItem,
    section: str,
) -> str:
    ref = item.object_ref
    if ref is not None:
        return _inspector_target_for_ref(ref, section)
    if item.kind == "tool":
        return "tools"
    if item.kind == "artifact":
        return "artifacts"
    if item.kind == "permission":
        return "permissions"
    if item.kind == "agent-loop":
        return "agent-loop"
    return section


def _inspector_target_for_ref(ref: ControlObjectRef, section: str) -> str:
    if ref.kind == "tool_call":
        return "tools"
    if ref.kind == "artifact":
        return "artifacts"
    if ref.kind == "permission":
        return "permissions"
    return section


def _update_inspector_target(
    target: str,
    text: str,
    *,
    events_panel: Static,
    agent_loop_panel: Static | None,
    permissions_panel: Static | None,
    tools_panel: Static | None,
    artifacts_panel: Static | None,
) -> None:
    if target == "tools" and tools_panel is not None:
        tools_panel.update(text)
    elif target == "artifacts" and artifacts_panel is not None:
        artifacts_panel.update(text)
    elif target == "permissions" and permissions_panel is not None:
        permissions_panel.update(text)
    elif target == "agent-loop" and agent_loop_panel is not None:
        agent_loop_panel.update(text)
    else:
        events_panel.update(text)


def _message_text(message: ControlConversationMessage) -> str:
    label = {
        "user": "You",
        "agent": "Raygent",
        "assistant": "Raygent",
        "system": "System",
    }.get(message.role, message.role.title())
    return f"{label}: {message.text}"


def _message_classes(message: ControlConversationMessage) -> str:
    role = _css_safe_fragment(message.role or "message")
    return f"control-message control-chat-message control-message-{role}"


def _mini_timeline_title(activity: tuple[ControlActivityItem, ...]) -> str:
    count = len(activity)
    label = "1 live update" if count == 1 else f"{count} live updates"
    return f"Activity timeline - {label}"


def _activity_chip_text(item: ControlActivityItem) -> str:
    parts = [_activity_kind_label(item.kind)]
    if item.kind == "tool" and item.tool_name:
        parts.append(item.tool_name)
    elif item.title:
        parts.append(item.title)
    if item.input_summary:
        parts.append(f"input {item.input_summary}")
    if item.output_summary:
        parts.append(f"output {item.output_summary}")
    if item.permission_decision:
        parts.append(item.permission_decision)
    if item.duration:
        parts.append(item.duration)
    if item.detail and item.detail not in parts:
        parts.append(item.detail)
    return " | ".join(parts)


def _activity_kind_label(kind: str) -> str:
    labels = {
        "agent-loop": "Agent loop",
        "artifact": "Artifact",
        "finalization": "Result",
        "permission": "Permission",
        "retry": "Retry",
        "tool": "Tool",
    }
    return labels.get(kind, kind.replace("-", " ").title())


def _activity_chip_classes(item: ControlActivityItem) -> str:
    kind = _css_safe_fragment(item.kind)
    classes = [
        "control-activity-row",
        "control-activity-chip",
        f"control-activity-{kind}",
    ]
    if item.permission_decision:
        classes.append(
            f"control-permission-{_css_safe_fragment(item.permission_decision)}"
        )
    return " ".join(classes)


def _css_safe_fragment(value: str) -> str:
    safe = "".join(
        character.lower() if character.isalnum() else "-"
        for character in value.strip()
    ).strip("-")
    return safe or "item"


def _composer_placeholder(preferred_provider: str | None) -> str:
    if preferred_provider:
        return f"Message Raygent with {preferred_provider} or type /model"
    return "Message Raygent or type /model"


def _composer_hint_text(preferred_provider: str | None) -> str:
    selected = control_model_option(preferred_provider)
    provider = selected.profile if selected.profile != "custom" else "custom"
    return (
        f"Prompt first | provider: {provider} | "
        "/model /sessions /details /abort /settings"
    )


def _command_center_status_text() -> str:
    commands = ", ".join(
        f"/{action.slash_names[0]}"
        for action in control_actions()
        if action.slash_names
    )
    return f"Command center: {commands}"


def _live_pulse_text(
    *,
    preferred_provider: str | None,
    repo: str | None,
    session_id: str | None,
    provider_model: str,
    status: str | None,
    permission_count: int,
) -> str:
    selected = control_model_option(preferred_provider)
    provider_label = selected.profile if selected.profile != "custom" else "custom"
    repo_label = Path(repo).name if repo else "no repo selected"
    session_label = session_id or "no session selected"
    model_label = provider_model or selected.default_model
    run_state = status or "Ready"
    permission_label = (
        f"{permission_count} permission wait"
        if permission_count == 1
        else f"{permission_count} permission waits"
    )
    return "\n".join(
        (
            f"Live pulse: {run_state}",
            f"Repo: {repo_label} | Session: {session_label}",
            f"Provider: {provider_label} | Model: {model_label} | {permission_label}",
        )
    )


def _model_settings_text(preferred_provider: str | None, *, note: str = "") -> str:
    selected = control_model_option(preferred_provider)
    option_lines = ", ".join(option.profile for option in control_model_options())
    lines = [
        f"Model: {selected.label} ({selected.profile})",
        f"Default model: {selected.default_model}",
        f"Provider factory: {selected.provider_import}",
        f"Credential: {selected.credential_hint}",
        f"Profiles: {option_lines}",
    ]
    if note:
        lines.append(note)
    return "\n".join(lines)


def _palette_action_label(action: str) -> str:
    if action == "event-log":
        return "Event Log"
    return action.replace("-", " ").title()


def _select_value(select: Select, *, default: str) -> str:
    value = select.value
    return value if isinstance(value, str) else default


def _inspector_detail(item: object) -> str:
    lines = [
        f"Type: {item.kind}",
        f"Title: {item.title}",
    ]
    if item.tool_name:
        lines.append(f"Tool: {item.tool_name}")
    if item.input_summary:
        lines.append(f"Input: {item.input_summary}")
    if item.output_summary:
        lines.append(f"Output: {item.output_summary}")
    if item.permission_decision:
        lines.append(f"Permission: {item.permission_decision}")
    if item.duration:
        lines.append(f"Duration: {item.duration}")
    if item.detail:
        lines.append(f"Detail: {item.detail}")
    return "\n".join(lines)
