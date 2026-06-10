from __future__ import annotations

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
    ControlRepoGroup,
    ControlUiState,
    control_model_option,
    control_model_options,
    control_state_path,
    group_discovered_sessions,
    parse_control_composer_command,
    session_detail_for_row,
)
from raygent_tui.live_sdk import (
    LivePermissionController,
    LiveSDKLaunchConfig,
    ProviderLoadError,
    create_live_sdk_session,
)
from raygent_tui.views.live_sdk import LiveSDKScreen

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
    }

    #control-session-rail {
        width: 30;
        border: solid $surface;
        padding: 0 1;
    }

    #control-main {
        width: 1fr;
        border: solid $surface;
        padding: 0 1;
    }

    #control-toolbar {
        height: auto;
    }

    #control-inspector {
        width: 34;
        border: solid $surface;
        padding: 0 1;
    }

    #control-conversation {
        height: 1fr;
    }

    #control-activity {
        height: 8;
        border-top: solid $surface;
        padding-top: 1;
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
        self._live_session_factory = live_session_factory or create_live_sdk_session

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        inspector_widgets: tuple[Static, ...]
        if self._state.inspector_open:
            inspector_widgets = (
                Static("Events | Agent Loop | Permissions", id="control-tabs"),
                Static("Events", classes="control-inspector-tab"),
                Static("No event selected.", id="control-inspector-events"),
                Static("Agent Loop", classes="control-inspector-tab"),
                Static("No agent-loop activity selected.", id="control-inspector-agent-loop"),
                Static("Permissions", classes="control-inspector-tab"),
                Static("No permission selected.", id="control-inspector-permissions"),
            )
        else:
            inspector_widgets = (
                Static("Inspector closed", id="control-tabs"),
                Static(
                    "Open the inspector to inspect events, agent loop, and permissions.",
                    id="control-inspector-events",
                ),
            )
        yield Horizontal(
            Vertical(
                Label("Sessions", id="control-session-rail-title"),
                Static("", id="control-session-rail-status"),
                ListView(id="control-session-rail-list"),
                id="control-session-rail",
            ),
            Vertical(
                Static("Raygent Control Console", id="control-title"),
                Horizontal(
                    Button("Model", id="control-model-button", compact=True),
                    Button("Commands", id="control-command-palette-button", compact=True),
                    id="control-toolbar",
                ),
                Static(
                    _model_settings_text(self._state.preferred_provider),
                    id="control-model-settings",
                ),
                Horizontal(
                    Select(
                        (("No tools", "none"), ("File tools", "file"), ("Project tools", "project")),
                        value="none",
                        id="control-tools",
                    ),
                    Select(
                        (("No context", "none"), ("Environment", "environment"), ("Project", "project")),
                        value="none",
                        id="control-context",
                    ),
                    Select(
                        (("Default permissions", "default"), ("Accept edits", "acceptEdits"), ("Do not ask", "dontAsk"), ("Plan", "plan")),
                        value="default",
                        id="control-permission-mode",
                    ),
                    id="control-live-options",
                ),
                Vertical(
                    Static("Command palette closed.", id="control-command-palette-status"),
                    Horizontal(
                        Button("Model", id="control-command-model", compact=True),
                        Button("Event Log", id="control-command-event-log", compact=True),
                        Button("Sessions", id="control-command-sessions", compact=True),
                        Button("Search", id="control-command-search", compact=True),
                        Button("Export", id="control-command-export", compact=True),
                        Button("Abort", id="control-command-abort", compact=True),
                        Button("Settings", id="control-command-settings", compact=True),
                    ),
                    id="control-command-palette",
                ),
                Vertical(
                    id="control-conversation",
                ),
                Vertical(
                    Static("Activity", id="control-activity-title"),
                    id="control-activity",
                ),
                Static("", id="control-live-position"),
                Input(
                    placeholder=_composer_placeholder(self._state.preferred_provider),
                    id="control-composer",
                ),
                id="control-main",
            ),
            Vertical(
                Static("Inspector", id="control-inspector-title"),
                *inspector_widgets,
                id="control-inspector",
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
                            "\n".join(
                                (
                                    session.title,
                                    session.last_prompt or "(no prompt)",
                                    f"{session.status} | {session.provider_model}",
                                    session.last_used,
                                )
                            ),
                            classes="control-session-row",
                        )
                    )
                )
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
            self._state = ControlUiState(
                selected_repo=selected_row.repo,
                selected_session_id=(
                    selected_row.session_id
                ),
                inspector_open=self._state.inspector_open,
                preferred_provider=self._state.preferred_provider,
                at_live_bottom=self._state.at_live_bottom,
            )
            self._state.save(self._state_path)
            self._render_selected_session(selected_row)

    def _render_selected_session(self, selected_row: object) -> None:
        detail = session_detail_for_row(selected_row)
        conversation = self.query_one("#control-conversation", Vertical)
        live_position = self.query_one("#control-live-position", Static)
        events_panel = self.query_one("#control-inspector-events", Static)
        agent_loop_panel = (
            self.query_one("#control-inspector-agent-loop", Static)
            if self._state.inspector_open
            else None
        )
        permissions_panel = (
            self.query_one("#control-inspector-permissions", Static)
            if self._state.inspector_open
            else None
        )

        conversation.remove_children()
        self._activity_items = {}
        self._selected_activity_id = None
        activity_index = 0
        for message in detail.messages:
            conversation.mount(
                Static(
                    f"{message.role.title()}: {message.text}",
                    classes="control-message",
                )
            )
            if message.role == "agent" and message.activity:
                conversation.mount(Static("Activity", classes="control-activity-title"))
                for item in message.activity:
                    activity_id = f"control-activity-{activity_index}"
                    activity_index += 1
                    self._activity_items[activity_id] = item
                    if self._selected_activity_id is None and item == detail.selected_activity:
                        self._selected_activity_id = activity_id
                    text = item.title if not item.detail else f"{item.title} - {item.detail}"
                    conversation.mount(
                        Static(
                            f"{item.kind}: {text}",
                            id=activity_id,
                            classes="control-activity-row",
                        )
                    )

        if self._selected_activity_id is not None:
            self._route_activity_to_inspector(
                self._activity_items[self._selected_activity_id],
                events_panel=events_panel,
                agent_loop_panel=agent_loop_panel,
                permissions_panel=permissions_panel,
            )

        if self._state.at_live_bottom:
            live_position.update("")
        else:
            live_position.update("Jump to live")

    def on_click(self, event: events.Click) -> None:
        widget = event.widget
        activity_id = widget.id
        if not widget.has_class("control-activity-row") or activity_id is None:
            return
        selected = self._activity_items.get(activity_id)
        if selected is None:
            return
        self._selected_activity_id = activity_id
        self._route_activity_to_inspector(
            selected,
            events_panel=self.query_one("#control-inspector-events", Static),
            agent_loop_panel=self.query_one("#control-inspector-agent-loop", Static)
            if self._state.inspector_open
            else None,
            permissions_panel=self.query_one("#control-inspector-permissions", Static)
            if self._state.inspector_open
            else None,
        )
        event.stop()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "control-model-button":
            self._open_model_settings()
            event.stop()
        elif button_id == "control-command-palette-button":
            self._show_command_palette()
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
            self._open_model_settings(command.argument or None)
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
    ) -> None:
        inspector_text = _inspector_detail(selected)
        if selected.kind == "permission" and permissions_panel is not None:
            permissions_panel.update(inspector_text)
        elif selected.kind == "agent-loop" and agent_loop_panel is not None:
            agent_loop_panel.update(inspector_text)
        else:
            events_panel.update(inspector_text)

    def _open_model_settings(self, profile_id: str | None = None) -> None:
        if profile_id:
            known_profiles = {option.profile for option in control_model_options()}
            if profile_id not in known_profiles:
                self.query_one("#control-model-settings", Static).update(
                    _model_settings_text(
                        self._state.preferred_provider,
                        note=f"Unknown provider profile: {profile_id}",
                    )
                )
                return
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
        self.query_one("#control-model-settings", Static).update(
            _model_settings_text(self._state.preferred_provider)
        )

    def _show_command_palette(self) -> None:
        self.query_one("#control-command-palette-status", Static).update(
            "Command palette"
        )

    def _run_palette_action(self, action: str) -> None:
        if action in {"model", "settings"}:
            self._open_model_settings()
        elif action == "event-log":
            self.query_one("#control-inspector-events", Static).update(
                "Event log selected."
            )
        else:
            self.query_one("#control-command-palette-status", Static).update(
                f"Selected command: {_palette_action_label(action)}"
            )

    def _start_live_session(self, prompt: str) -> None:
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
        self.app.push_screen(
            LiveSDKScreen(
                attached,
                prompt,
                label="Raygent Control",
                session_id=getattr(attached, "session_id", None),
                permission_controller=permission_controller,
            )
        )


def _composer_placeholder(preferred_provider: str | None) -> str:
    if preferred_provider:
        return f"Message Raygent with {preferred_provider} or type /model"
    return "Message Raygent or type /model"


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
