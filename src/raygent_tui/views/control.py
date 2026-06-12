from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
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
    ControlRepoGroup,
    ControlSessionRow,
    ControlSessionDetail,
    ControlUiState,
    ControlObjectRef,
    control_session_detail_from_operator_session,
    control_action_for_command,
    control_action_for_id,
    control_action_status,
    control_inspector_detail_for_ref,
    control_inspector_detail_for_activity,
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
from raygent_tui.views.control_components import (
    CONTROL_SCREEN_CSS,
    build_control_shell,
)
from raygent_tui.views.control_formatters import (
    activity_chip_classes as _activity_chip_classes,
    activity_chip_text as _activity_chip_text,
    command_center_status_text as _command_center_status_text,
    composer_hint_text as _composer_hint_text,
    composer_placeholder as _composer_placeholder,
    css_safe_fragment as _css_safe_fragment,
    inspector_detail as _inspector_detail,
    inspector_target_for_activity as _inspector_target_for_activity,
    inspector_target_for_ref as _inspector_target_for_ref,
    live_attention_state as _live_attention_state,
    live_provider_model as _live_provider_model,
    live_pulse_text as _live_pulse_text,
    live_session_row as _live_session_row,
    message_classes as _message_classes,
    message_text as _message_text,
    mini_timeline_title as _mini_timeline_title,
    model_settings_text as _model_settings_text,
    palette_action_label as _palette_action_label,
    permission_summary_id as _permission_summary_id,
    selected_provider_profile as _selected_provider_profile,
    session_row_classes as _session_row_classes,
    session_row_text as _session_row_text,
    update_inspector_target as _update_inspector_target,
)
from raygent_tui.views.decisions import PermissionDecisionDialog


_ATTENTION_CLASSES = (
    "control-attention-ready",
    "control-attention-running",
    "control-attention-permission",
    "control-attention-stale",
    "control-attention-complete",
    "control-attention-failed",
    "control-attention-aborted",
)
_STATUS_UNSET = object()


@dataclass(frozen=True)
class LivePermissionQueueEntry:
    summary_id: str
    summary: object
    queue_state: str
    decision: str = "pending"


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

    DEFAULT_CSS = CONTROL_SCREEN_CSS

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
        self._live_status: str | None = None
        self._live_pending_permissions: dict[str, LivePermissionQueueEntry] = {}
        self._live_permission_history: list[LivePermissionQueueEntry] = []
        self._live_permission_rows: dict[str, LivePermissionQueueEntry] = {}
        self._session_rows_by_index: dict[int, ControlSessionRow] = {}
        self._settings_open = False
        self._commands_open = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield build_control_shell(self._state)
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
        goals_panel = self.query_one("#control-inspector-goals", Static)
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
                goals_panel=goals_panel,
                tools_panel=tools_panel,
                artifacts_panel=artifacts_panel,
            )

        live_position.update("Live" if self._state.at_live_bottom else "Jump to live")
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
        permission_row_id = widget.id
        if widget.has_class("control-permission-row") and permission_row_id is not None:
            entry = self._live_permission_rows.get(permission_row_id)
            if entry is None:
                return
            self._select_live_permission_entry(entry)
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
            goals_panel=self.query_one("#control-inspector-goals", Static),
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

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id != "control-provider-profile":
            return
        if not self._settings_open:
            event.stop()
            return
        profile_id = event.value
        if not isinstance(profile_id, str):
            return
        if self._open_model_settings(profile_id):
            self.query_one("#control-command-palette-status", Static).update(
                f"Selected provider profile: {profile_id}"
            )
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
        goals_panel: Static | None,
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
            goals_panel=goals_panel,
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
            profile_select = self.query_one("#control-provider-profile", Select)
            selected_profile = _selected_provider_profile(profile_id)
            if _select_value(profile_select, default="custom") != selected_profile:
                profile_select.value = selected_profile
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
            goals_panel=self.query_one("#control-inspector-goals", Static),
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
        self._update_live_pulse(status=snapshot.status)

    def _track_live_permission_ask(self, summary: object) -> None:
        summary_id = _permission_summary_id(summary)
        self._live_pending_permissions[summary_id] = LivePermissionQueueEntry(
            summary_id=summary_id,
            summary=summary,
            queue_state="pending",
        )

    def _resolve_live_permission_ask(
        self,
        summary: object,
        decision: object | None,
    ) -> None:
        summary_id = _permission_summary_id(summary)
        pending = self._live_pending_permissions.pop(summary_id, None)
        behavior = getattr(decision, "behavior", None) or "deny"
        self._live_permission_history.insert(
            0,
            LivePermissionQueueEntry(
                summary_id=summary_id,
                summary=pending.summary if pending is not None else summary,
                queue_state="recent",
                decision=str(behavior),
            ),
        )
        del self._live_permission_history[5:]

    def _render_live_permission_status(self) -> None:
        pending_entries = tuple(self._live_pending_permissions.values())
        recent_entries = tuple(self._live_permission_history)
        self._render_live_permission_queue(pending_entries, recent_entries)
        if self._live_pending_permissions:
            self._set_inspector_open(True)
            rendered = self._permission_status_text(
                pending_entries,
                recent_entries,
            )
            self.query_one("#control-inspector-permissions", Static).update(rendered)
            self.query_one("#control-command-palette-status", Static).update(
                self._permission_queue_row_text(pending_entries[0])
                if pending_entries
                else "Permission pending."
            )
            self._update_live_pulse(status="Permission pending")
            return
        if self._live_permission_history:
            self.query_one("#control-inspector-permissions", Static).update(
                self._permission_status_text(pending_entries, recent_entries)
            )
        self._update_live_pulse()

    def _render_live_permission_queue(
        self,
        pending_entries: tuple[LivePermissionQueueEntry, ...],
        recent_entries: tuple[LivePermissionQueueEntry, ...],
    ) -> None:
        queue = self.query_one("#control-permission-queue", Vertical)
        queue.remove_children()
        self._live_permission_rows = {}
        if not pending_entries and not recent_entries:
            queue.mount(
                Static(
                    "No live permission queue.",
                    id="control-permission-queue-empty",
                    classes="control-permission-empty",
                )
            )
            return
        if pending_entries:
            queue.mount(
                Static("Pending", classes="control-permission-queue-title")
            )
            for entry in pending_entries:
                self._mount_live_permission_row(queue, entry)
        if recent_entries:
            queue.mount(
                Static("Recent", classes="control-permission-queue-title")
            )
            for entry in recent_entries:
                self._mount_live_permission_row(queue, entry)

    def _mount_live_permission_row(
        self,
        queue: Vertical,
        entry: LivePermissionQueueEntry,
    ) -> None:
        row_id = self._permission_queue_row_id(entry)
        self._live_permission_rows[row_id] = entry
        queue.mount(
            Static(
                self._permission_queue_row_text(entry),
                id=row_id,
                classes=(
                    "control-permission-row "
                    f"control-permission-{entry.queue_state} "
                    f"control-permission-{_css_safe_fragment(entry.decision)}"
                ),
            )
        )

    def _select_live_permission_entry(self, entry: LivePermissionQueueEntry) -> None:
        ref = self._permission_ref_for_entry(entry)
        self._selected_activity_id = None
        self._selected_object_ref = ref
        self._set_inspector_open(True)
        self.query_one("#control-inspector-permissions", Static).update(
            self._live_permission_detail(entry, ref)
        )
        self.query_one("#control-command-palette-status", Static).update(
            f"Selected permission: {self._permission_queue_row_text(entry)}"
        )

    def _permission_ref_for_entry(
        self,
        entry: LivePermissionQueueEntry,
    ) -> ControlObjectRef:
        if self._selected_detail is not None:
            prefix = f"{entry.summary_id}:"
            candidates = tuple(
                permission
                for permission in self._selected_detail.spine.permissions
                if permission.ref.id.startswith(prefix)
            )
            preferred = _preferred_permission_ref(candidates, entry)
            if preferred is not None:
                return preferred
        return ControlObjectRef(
            "permission",
            f"live:{entry.summary_id}",
            _permission_tool_name(entry.summary),
        )

    def _live_permission_detail(
        self,
        entry: LivePermissionQueueEntry,
        ref: ControlObjectRef,
    ) -> str:
        detail_text = ""
        if self._selected_detail is not None:
            detail = control_inspector_detail_for_ref(
                self._selected_detail.spine,
                ref,
            )
            detail_text = detail.text
        if "Object: permission" not in detail_text:
            detail_text = "\n".join(
                (
                    "Type: permission",
                    "Object: permission",
                    "Title: Live permission",
                    f"Permission: {_permission_state_label(entry.decision)}",
                )
            )
        lines = detail_text.splitlines()
        lines.append(f"Queue: {entry.queue_state}")
        if entry.decision != "pending":
            lines.append(f"Decision: {entry.decision}")
        input_summary = _safe_permission_input_summary(entry.summary)
        if input_summary and not any(line.startswith("Input:") for line in lines):
            lines.append(f"Input: {input_summary}")
        return "\n".join(lines)

    def _permission_status_text(
        self,
        pending_entries: tuple[LivePermissionQueueEntry, ...],
        recent_entries: tuple[LivePermissionQueueEntry, ...],
    ) -> str:
        lines: list[str] = []
        if pending_entries:
            lines.append("Pending live permissions")
            lines.extend(
                self._permission_queue_row_text(entry) for entry in pending_entries
            )
        if recent_entries:
            if lines:
                lines.append("")
            lines.append("Recent permission decisions")
            lines.extend(
                self._permission_queue_row_text(entry) for entry in recent_entries
            )
        return "\n".join(lines) if lines else "No permission selected."

    def _permission_queue_row_id(self, entry: LivePermissionQueueEntry) -> str:
        return (
            "control-permission-row-"
            f"{_css_safe_fragment(entry.summary_id)}-"
            f"{_css_safe_fragment(entry.queue_state)}"
        )

    def _permission_queue_row_text(self, entry: LivePermissionQueueEntry) -> str:
        parts = [
            "Pending" if entry.queue_state == "pending" else "Recent",
            _permission_tool_name(entry.summary),
        ]
        scope = _permission_scope(entry.summary)
        if scope:
            parts.append(f"scope={scope}")
        input_summary = _safe_permission_input_summary(entry.summary)
        if input_summary:
            parts.append(f"input {input_summary}")
        if entry.decision != "pending":
            parts.append(f"decision={entry.decision}")
        return " | ".join(parts)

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
        self.query_one("#control-command-palette-status", Static).update(
            "Jumped to live output."
        )
        self._update_live_pulse()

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
                "Events | Agent Loop | Goals | Permissions | Tools | Artifacts"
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

    def _update_live_pulse(self, *, status: object = _STATUS_UNSET) -> None:
        if status is not _STATUS_UNSET:
            self._live_status = str(status) if status else None
        pulse = self.query_one("#control-live-pulse", Static)
        live_position = self.query_one("#control-live-position", Static)
        detail = self._selected_detail
        session = detail.spine.session if detail is not None else None
        provider_model = session.provider_model if session is not None else ""
        attention = _live_attention_state(
            status=self._live_status,
            permission_count=len(self._live_pending_permissions),
            at_live_bottom=self._state.at_live_bottom,
        )
        pulse.update(
            _live_pulse_text(
                preferred_provider=self._state.preferred_provider,
                repo=self._state.selected_repo,
                session_id=self._state.selected_session_id,
                provider_model=provider_model,
                status=self._live_status,
                permission_count=len(self._live_pending_permissions),
                attention=attention,
            )
        )
        live_position.update(attention.live_position)
        _set_attention_class(pulse, attention.kind)
        _set_attention_class(live_position, attention.kind)


def _set_attention_class(widget: Static, kind: str) -> None:
    for class_name in _ATTENTION_CLASSES:
        widget.remove_class(class_name)
    widget.add_class(f"control-attention-{_css_safe_fragment(kind)}")


def _preferred_permission_ref(
    candidates: tuple[object, ...],
    entry: LivePermissionQueueEntry,
) -> ControlObjectRef | None:
    if not candidates:
        return None
    if entry.queue_state == "pending":
        for permission in candidates:
            if getattr(permission, "decision", None) == "pending":
                return getattr(permission, "ref")
    else:
        for permission in reversed(candidates):
            if getattr(permission, "decision", None) != "pending":
                return getattr(permission, "ref")
    return getattr(candidates[-1], "ref")


def _permission_tool_name(summary: object) -> str:
    tool_name = getattr(summary, "tool_name", None)
    return str(tool_name) if tool_name else "tool"


def _permission_scope(summary: object) -> str:
    scope = getattr(summary, "affected_scope", None)
    return str(scope) if scope else ""


def _permission_state_label(decision: str) -> str:
    if decision == "allow":
        return "allowed"
    if decision == "deny":
        return "denied"
    return decision or "pending"


def _safe_permission_input_summary(summary: object) -> str:
    tool_input = getattr(summary, "tool_input", None)
    if not isinstance(tool_input, Mapping):
        return ""
    safe_keys = (
        "path",
        "file_path",
        "filepath",
        "cwd",
        "name",
    )
    for key in safe_keys:
        value = tool_input.get(key)
        if value is not None:
            return f"{key}={_short_permission_value(value)}"
    visible_keys = [
        str(key)
        for key in sorted(tool_input.keys(), key=str)
        if str(key).lower()
        not in {
            "body",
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


def _short_permission_value(value: object) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, int | float | bool):
        text = str(value)
    else:
        text = type(value).__name__
    text = " ".join(text.split())
    return text if len(text) <= 72 else f"{text[:69]}..."


def _select_value(select: Select, *, default: str) -> str:
    value = select.value
    return value if isinstance(value, str) else default
