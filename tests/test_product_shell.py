from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from textual.widgets import Button, Footer, Header, Static, TextArea

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.domain import SessionSummary
from raygent_tui.product import (
    AbortTurnCommand,
    ApprovalRequestEvent,
    AssistantResultEvent,
    ArtifactCatalogRow,
    ArtifactRow,
    ArtifactAvailableEvent,
    AssistantDeltaEvent,
    CatalogGroupRow,
    CommandPaletteRow,
    DecisionPanel,
    DecisionPanelChoice,
    GatewayLogEvent,
    GatewayReadyEvent,
    GoalActionCommand,
    GoalRow,
    GoalRuntimeEvent,
    GoalStatusEvent,
    InspectorSummary,
    KernelEventObservedEvent,
    ModelProviderProfileRow,
    NavigationRow,
    DecisionChoice,
    ErrorEvent,
    PermissionDecisionCommand,
    PermissionRequestEvent,
    PermissionResultEvent,
    ProductShellState,
    RAYGENT_DARK_THEME,
    RefreshLiveCommand,
    RuntimeObjectEvent,
    SessionContinuityRow,
    SessionInfoEvent,
    StatusNoticeEvent,
    SubmitPromptCommand,
    TaskOutputInspectCommand,
    TaskRow,
    ToolFinishedEvent,
    ToolStartedEvent,
    TranscriptSearchCommand,
    TurnTrailRow,
    UserMessageEvent,
    WorkerRow,
    artifact_catalog_rows,
    build_shell_state,
    catalog_group_rows,
    command_palette_rows,
    decision_panel_for_context,
    default_fake_events,
    model_decision_panel,
    model_provider_profile_rows,
    object_detail_for_id,
    object_navigation_rows,
    raygent_product_css,
    search_shell_state,
    select_shell_object,
    staged_slash_decision_panel,
    replay_workspace_to_events,
    session_continuity_rows,
    session_discovery_to_events,
    turn_trail_rows,
)
from raygent_tui.product.shell import (
    ProductShellCommandRunner,
    RenewedProductApp,
    SelectableRow,
)
from raygent_tui.tui import run_control, run_live_sdk


class FakeAttachedSDKSession:
    session_id = "sdk-live"
    model = "demo-model"
    cwd = "/repo"
    output_dir = "/tmp/raygent-tasks"
    transcript_path = "/tmp/raygent-transcript.jsonl"
    is_closed = False
    tool_profile = "none"
    context_profile = "none"
    factory_mode = "raygent_factory"

    def runtime_metadata_value(self, name: str) -> object | None:
        values = {
            "provider_profile": "custom",
            "provider_import": "provider_module:build_provider",
            "model": "demo-model",
            "permissions": "default",
            "persistence": "default",
            "memory": "default",
            "coordinator": "disabled",
            "observability": "default",
            "goal_runtime": "disabled",
        }
        return values.get(name)


class ProductShellTests(unittest.TestCase):
    def test_shell_state_maps_fake_gateway_into_chat_and_activity(self) -> None:
        state = build_shell_state(default_fake_events())

        self.assertEqual(state.session_id, "demo-session")
        self.assertEqual(state.title, "Renewed Raygent session")
        self.assertEqual(state.provider_model, "demo:demo-model")
        self.assertEqual(state.status, "complete")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("demo-session",))
        self.assertEqual(tuple(row.role for row in state.transcript), ("user", "assistant", "assistant"))
        self.assertEqual(
            tuple(row.status for row in state.transcript),
            ("sent", "streaming", "complete"),
        )
        self.assertIn("Review this project", state.transcript[0].text)
        self.assertTrue(state.transcript[1].streaming)
        self.assertFalse(state.transcript[2].streaming)
        self.assertEqual(
            tuple(row.turn_id for row in state.transcript),
            ("turn-001", "turn-001", "turn-001"),
        )
        self.assertIn("permission: edit_file", tuple(row.label for row in state.activity))
        self.assertIn("artifact: summary", tuple(row.label for row in state.activity))

    def test_turn_trails_group_safe_activity_by_supplied_turn_id(self) -> None:
        state = build_shell_state(
            (
                UserMessageEvent(
                    event_id="user",
                    seq=1,
                    message_id="user-message",
                    text="ship the shell",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                AssistantResultEvent(
                    event_id="assistant",
                    seq=2,
                    message_id="assistant-message",
                    text="done",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                ToolStartedEvent(
                    event_id="tool-start",
                    seq=3,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    input_summary="README.md",
                ),
                ToolFinishedEvent(
                    event_id="tool-finish",
                    seq=4,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    output_summary="read 20 lines",
                    duration_ms=12,
                ),
                PermissionRequestEvent(
                    event_id="permission",
                    seq=5,
                    request_id="permission-1",
                    tool_name="write_file",
                    reason="needs write",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-attached",
                    seq=6,
                    artifact_id="artifact-1",
                    kind="task_output",
                    session_id="session-1",
                    summary="bounded output",
                    metadata=(("turn_id", "turn-1"),),
                ),
                KernelEventObservedEvent(
                    event_id="kernel",
                    seq=7,
                    kernel_event_id="kernel-1",
                    session_id="session-1",
                    event_type="tool.started",
                    source="kernel",
                    summary="tool started",
                    turn_id="turn-1",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-unattached",
                    seq=8,
                    artifact_id="artifact-2",
                    kind="summary",
                    session_id="session-1",
                    summary="no turn id",
                ),
            )
        )

        [trail] = state.turn_trails

        self.assertIsInstance(trail, TurnTrailRow)
        self.assertEqual(turn_trail_rows(state), state.turn_trails)
        self.assertEqual(trail.turn_id, "turn-1")
        self.assertEqual(trail.session_id, "session-1")
        self.assertEqual(trail.item_count, 5)
        self.assertEqual(
            tuple(row.turn_id for row in state.activity if row.object_id == "tool-1"),
            ("turn-1", "turn-1"),
        )
        self.assertEqual(
            trail.message_object_keys,
            (
                state.transcript[0].object_key,
                state.transcript[1].object_key,
            ),
        )
        self.assertEqual(
            tuple(item.source for item in trail.items),
            ("tool", "tool", "permission", "artifact", "kernel_event"),
        )
        self.assertIn("tool: read_file", trail.summary)
        self.assertNotIn("artifact-2", tuple(item.object_id for item in trail.items))

        detail = object_detail_for_id(state, trail.object_key)
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.kind, "turn")
        self.assertEqual(detail.object_key, trail.object_key)
        rendered_detail = "\n".join(detail.lines)
        self.assertIn("session: session-1", rendered_detail)
        self.assertIn("turn: turn-1", rendered_detail)
        self.assertIn("items: 5", rendered_detail)
        self.assertIn("messages: 2", rendered_detail)
        self.assertIn("tool: tool: read_file | README.md", rendered_detail)
        self.assertIn("permission: permission: write_file", rendered_detail)
        self.assertNotIn("artifact-2", rendered_detail)

    def test_select_shell_object_can_select_turn_trail_details(self) -> None:
        state = build_shell_state(
            (
                UserMessageEvent(
                    event_id="user",
                    seq=1,
                    message_id="user-message",
                    text="ship the shell",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                AssistantResultEvent(
                    event_id="assistant",
                    seq=2,
                    message_id="assistant-message",
                    text="done",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                ToolStartedEvent(
                    event_id="tool-start",
                    seq=3,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    input_summary="README.md",
                ),
            )
        )
        [trail] = state.turn_trails

        selected = select_shell_object(state, trail.object_key)

        self.assertEqual(selected.selected_object_id, trail.object_key)
        self.assertEqual(selected.inspector_title, "Turn Trail: turn-1")
        self.assertIn("tool: tool: read_file | README.md", selected.inspector_lines)

    def test_diagnostic_logs_do_not_enter_transcript(self) -> None:
        events = (
            UserMessageEvent(
                event_id="evt-user",
                seq=1,
                message_id="msg-user",
                text="hello",
                session_id="session-1",
            ),
            GatewayLogEvent(
                event_id="evt-log",
                seq=2,
                message="rpc heartbeat",
                source="gateway.rpc",
            ),
        )

        state = build_shell_state(events)

        self.assertEqual(tuple(row.text for row in state.transcript), ("hello",))
        self.assertEqual(state.diagnostic_count, 1)
        self.assertEqual(state.inspector_title, "Diagnostics")
        self.assertEqual(state.inspector_lines, ("gateway.rpc: rpc heartbeat",))

    def test_assistant_result_statuses_flow_to_transcript_rows(self) -> None:
        state = build_shell_state(
            (
                AssistantResultEvent(
                    event_id="assistant-complete",
                    seq=1,
                    message_id="message-complete",
                    text="done",
                    session_id="session-1",
                    status="complete",
                ),
                AssistantResultEvent(
                    event_id="assistant-failed",
                    seq=2,
                    message_id="message-failed",
                    text="failed safely",
                    session_id="session-1",
                    status="failed",
                ),
                AssistantResultEvent(
                    event_id="assistant-cancelled",
                    seq=3,
                    message_id="message-cancelled",
                    text="cancelled safely",
                    session_id="session-1",
                    status="cancelled",
                ),
            )
        )

        self.assertEqual(
            tuple(row.status for row in state.transcript),
            ("complete", "failed", "cancelled"),
        )
        self.assertTrue(all(row.role == "assistant" for row in state.transcript))

    def test_goal_events_render_in_activity_and_inspector(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GoalStatusEvent(
                        event_id="goal-status",
                        seq=1,
                        goal_id="goal-1",
                        session_id="session-1",
                        status="active",
                        objective="ship RTUIR-004",
                        turn_count=1,
                        tokens_used=42,
                        metadata=(
                            ("phase", "implementation"),
                            ("access_token", "hidden-access-token"),
                        ),
                    ),
                    GoalStatusEvent(
                        event_id="goal-status-2",
                        seq=2,
                        goal_id="goal-1",
                        session_id="session-1",
                        status="paused",
                        detail="paused for review",
                        blocked_turn_count=1,
                    ),
                    GoalRuntimeEvent(
                        event_id="goal-event",
                        seq=3,
                        goal_id="goal-1",
                        session_id="session-1",
                        event_type="goal_created",
                        status="active",
                    ),
                )
            ),
            "goal-1",
        )

        self.assertEqual(state.transcript, ())
        self.assertIn("goal: active", tuple(row.label for row in state.activity))
        self.assertIn("goal: paused", tuple(row.label for row in state.activity))
        self.assertIn(
            "goal event: goal_created",
            tuple(row.label for row in state.activity),
        )
        self.assertEqual(len(state.goals), 1)
        goal = state.goals[0]
        self.assertIsInstance(goal, GoalRow)
        self.assertEqual(goal.goal_id, "goal-1")
        self.assertEqual(goal.status, "paused")
        self.assertEqual(goal.objective, "ship RTUIR-004")
        self.assertEqual(goal.detail, "paused for review")
        self.assertEqual(goal.turn_count, 1)
        self.assertEqual(goal.tokens_used, 42)
        self.assertEqual(goal.blocked_turn_count, 1)
        self.assertEqual(goal.metadata, (("phase", "implementation"),))
        self.assertEqual(state.inspector_title, "Goal: goal-1")
        rendered = "\n".join(state.inspector_lines)
        self.assertIn("objective: ship RTUIR-004", rendered)
        self.assertIn("tokens used: 42", rendered)
        self.assertIn("blocked turns: 1", rendered)
        self.assertIn("phase: implementation", rendered)
        self.assertNotIn("hidden-access-token", rendered)

    def test_goal_rows_participate_in_safe_search(self) -> None:
        state = build_shell_state(
            (
                GoalStatusEvent(
                    event_id="goal-status",
                    seq=1,
                    goal_id="goal-1",
                    session_id="session-1",
                    status="active",
                    objective="ship RTUIR-008",
                    metadata=(
                        ("project", "raygent-tui"),
                        ("access_token", "hidden-access-token"),
                    ),
                ),
            )
        )

        safe_result = search_shell_state(state, "raygent-tui")
        unsafe_result = search_shell_state(state, "hidden-access-token")

        self.assertEqual(tuple(row.goal_id for row in safe_result.state.goals), ("goal-1",))
        self.assertIn(
            ("goal", "goal-1"),
            tuple((match.kind, match.object_id) for match in safe_result.matches),
        )
        self.assertEqual(unsafe_result.match_count, 0)
        self.assertEqual(unsafe_result.state.goals, ())

    def test_runtime_object_events_render_task_and_worker_rows(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    RuntimeObjectEvent(
                        event_id="runtime-task",
                        seq=1,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="pending",
                        label="Collect evidence",
                        detail="waiting on Raygent task notification",
                        owner_id="goal-1",
                        source_id="goal-1",
                        metadata=(
                            ("kind", "local_agent"),
                            ("access_token", "hidden-access-token"),
                        ),
                    ),
                    RuntimeObjectEvent(
                        event_id="runtime-worker",
                        seq=2,
                        object_kind="worker",
                        object_id="worker-1",
                        session_id="session-1",
                        state="running",
                        label="Research worker",
                        detail="reading task output",
                        source_id="task-1",
                    ),
                )
            ),
            "task-1",
        )

        self.assertEqual(len(state.tasks), 1)
        self.assertEqual(len(state.workers), 1)
        self.assertIsInstance(state.tasks[0], TaskRow)
        self.assertIsInstance(state.workers[0], WorkerRow)
        self.assertEqual(state.tasks[0].task_id, "task-1")
        self.assertEqual(state.tasks[0].owner_id, "goal-1")
        self.assertEqual(state.tasks[0].metadata, (("kind", "local_agent"),))
        self.assertEqual(state.inspector_title, "Task: task-1")
        rendered = "\n".join(state.inspector_lines)
        self.assertIn("state: pending", rendered)
        self.assertIn("owner: goal-1", rendered)
        self.assertNotIn("hidden-access-token", rendered)

    def test_same_task_display_id_across_sessions_stays_distinct(self) -> None:
        state = build_shell_state(
            (
                RuntimeObjectEvent(
                    event_id="runtime-task-one",
                    seq=1,
                    object_kind="task",
                    object_id="task-1",
                    session_id="session-one",
                    state="running",
                    label="Collect evidence",
                    detail="first session task",
                ),
                RuntimeObjectEvent(
                    event_id="runtime-task-two",
                    seq=2,
                    object_kind="task",
                    object_id="task-1",
                    session_id="session-two",
                    state="pending",
                    label="Review evidence",
                    detail="second session task",
                ),
            )
        )

        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in state.tasks),
            ("session-one", "session-two"),
        )
        self.assertNotEqual(state.tasks[0].object_key, state.tasks[1].object_key)
        self.assertIsNone(object_detail_for_id(state, "task-1"))

        first = select_shell_object(state, state.tasks[0].object_key)
        second = select_shell_object(state, state.tasks[1].object_key)

        self.assertEqual(first.inspector_title, "Task: task-1")
        self.assertIn("session: session-one", first.inspector_lines)
        self.assertEqual(second.inspector_title, "Task: task-1")
        self.assertIn("session: session-two", second.inspector_lines)

    def test_same_display_id_across_object_kinds_stays_distinct(self) -> None:
        state = build_shell_state(
            (
                UserMessageEvent(
                    event_id="message-shared",
                    seq=1,
                    message_id="shared",
                    text="shared message",
                    session_id="session-one",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-shared",
                    seq=2,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session-one",
                    summary="shared artifact",
                ),
                RuntimeObjectEvent(
                    event_id="task-shared",
                    seq=3,
                    object_kind="task",
                    object_id="shared",
                    session_id="session-one",
                    state="running",
                    label="shared task",
                ),
            )
        )

        message_key = state.transcript[0].object_key
        artifact_key = state.artifacts[0].object_key
        task_key = state.tasks[0].object_key

        self.assertEqual(len({message_key, artifact_key, task_key}), 3)
        self.assertIsNone(object_detail_for_id(state, "shared"))
        self.assertEqual(
            select_shell_object(state, message_key).inspector_title,
            "Message: user",
        )
        self.assertEqual(
            select_shell_object(state, artifact_key).inspector_title,
            "Artifact: summary",
        )
        self.assertEqual(
            select_shell_object(state, task_key).inspector_title,
            "Task: shared",
        )

    def test_runtime_object_rows_participate_in_safe_search(self) -> None:
        state = build_shell_state(
            (
                RuntimeObjectEvent(
                    event_id="runtime-task",
                    seq=1,
                    object_kind="task",
                    object_id="task-1",
                    session_id="session-1",
                    state="running",
                    label="raygent task",
                    metadata=(
                        ("project", "raygent-tui"),
                        ("access_token", "hidden-access-token"),
                    ),
                ),
            )
        )

        safe_result = search_shell_state(state, "raygent-tui")
        unsafe_result = search_shell_state(state, "hidden-access-token")

        self.assertEqual(tuple(row.task_id for row in safe_result.state.tasks), ("task-1",))
        self.assertIn(
            ("task", "task-1"),
            tuple((match.kind, match.object_id) for match in safe_result.matches),
        )
        self.assertEqual(unsafe_result.match_count, 0)
        self.assertEqual(unsafe_result.state.tasks, ())

    def test_search_uses_product_keys_for_same_display_id(self) -> None:
        state = build_shell_state(
            (
                UserMessageEvent(
                    event_id="message-shared",
                    seq=1,
                    message_id="shared",
                    text="gamma message",
                    session_id="session-one",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-shared",
                    seq=2,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session-one",
                    summary="beta artifact",
                ),
                RuntimeObjectEvent(
                    event_id="task-shared",
                    seq=3,
                    object_kind="task",
                    object_id="shared",
                    session_id="session-one",
                    state="running",
                    label="alpha task",
                ),
            )
        )

        result = search_shell_state(state, "alpha")
        task_key = state.tasks[0].object_key

        self.assertEqual(tuple(row.task_id for row in result.state.tasks), ("shared",))
        self.assertEqual(result.state.artifacts, ())
        self.assertEqual(result.state.transcript, ())
        self.assertIn(
            ("task", "shared", task_key),
            tuple(
                (match.kind, match.object_id, match.object_key)
                for match in result.matches
            ),
        )
        self.assertEqual(
            select_shell_object(result.state, task_key).inspector_title,
            "Task: shared",
        )

    def test_task_output_artifacts_create_safe_task_rows(self) -> None:
        state = build_shell_state(
            (
                ArtifactAvailableEvent(
                    event_id="artifact-task-output",
                    seq=1,
                    artifact_id="artifact-1",
                    kind="task_output",
                    session_id="session-1",
                    owner_id="goal-1",
                    status="available",
                    summary="task output summary",
                    metadata=(
                        ("task_id", "task-1"),
                        ("line_count", 5),
                        ("raw_output", "hidden raw output"),
                    ),
                ),
            )
        )

        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1",))
        task = state.tasks[0]
        self.assertEqual(task.state, "available")
        self.assertEqual(task.source_id, "artifact-1")
        self.assertEqual(task.owner_id, "goal-1")
        self.assertEqual(task.metadata, (("task_id", "task-1"), ("line_count", 5)))

    def test_artifact_catalog_rows_extract_descriptor_facets(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    ArtifactAvailableEvent(
                        event_id="artifact-task-output",
                        seq=1,
                        artifact_id="output-1",
                        kind="task_output",
                        session_id="session-1",
                        status="unknown",
                        summary="runtime identity task output",
                        metadata=(
                            ("runtime_descriptor_type", "task_output"),
                            ("runtime_ref_kind", "task_output"),
                            ("runtime_ref_id", "output-1"),
                            ("runtime_native_status", "unknown"),
                            ("runtime_lifecycle_category", "unknown"),
                            ("runtime_provenance_task_id", "task-1"),
                            ("store_kind", "bounded_read"),
                            ("path_present", True),
                            ("uri_present", False),
                            ("bytes_total", 100),
                            ("start_offset", 10),
                            ("bytes_read", 20),
                            ("next_offset", 30),
                            ("truncated_after", True),
                            ("access_token", "hidden-access-token"),
                        ),
                    ),
                )
            ),
            "output-1",
        )

        [catalog] = state.artifact_catalog
        rendered = "\n".join(state.inspector_lines)
        result = search_shell_state(state, "range:10-30")
        artifact_match = next(
            match for match in result.matches if match.kind == "artifact"
        )
        artifact_navigation = next(
            row for row in state.object_navigation if row.kind == "artifact"
        )

        self.assertIsInstance(catalog, ArtifactCatalogRow)
        self.assertEqual(artifact_catalog_rows(state), state.artifact_catalog)
        self.assertEqual(catalog.artifact_id, "output-1")
        self.assertEqual(catalog.owner_id, "task-1")
        self.assertEqual(catalog.descriptor_type, "task_output")
        self.assertEqual(catalog.runtime_ref, "task_output:output-1")
        self.assertEqual(catalog.path_present, True)
        self.assertEqual(catalog.uri_present, False)
        self.assertEqual(catalog.store_kind, "bounded_read")
        self.assertEqual(catalog.bytes_total, 100)
        self.assertEqual(catalog.start_offset, 10)
        self.assertEqual(catalog.bytes_read, 20)
        self.assertEqual(catalog.next_offset, 30)
        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1",))
        self.assertNotIn(
            ("runtime_descriptor_type", "task_output"),
            state.tasks[0].metadata,
        )
        self.assertIn("descriptor:task_output", catalog.facets)
        self.assertIn("owner:task-1", catalog.facets)
        self.assertIn("path:present", catalog.facets)
        self.assertIn("uri:missing", catalog.facets)
        self.assertIn("range:10-30", catalog.facets)
        self.assertIn("truncated:after", catalog.facets)
        self.assertIn(
            "catalog: task_output artifact, owner=task-1, "
            "descriptor=task_output, lifecycle=unknown",
            rendered,
        )
        self.assertIn(
            "task output bounds: read=20, total=100, range=10..30, "
            "truncated_after",
            rendered,
        )
        self.assertNotIn("runtime_descriptor_type:", rendered)
        self.assertNotIn("store_kind:", rendered)
        self.assertNotIn("hidden-access-token", rendered)
        self.assertEqual(
            tuple(row.artifact_id for row in result.state.artifacts),
            ("output-1",),
        )
        self.assertEqual(artifact_match.title, "Artifact: task_output descriptor")
        self.assertIn("owner=task-1", artifact_match.excerpt)
        self.assertIn("range=10..30", artifact_match.excerpt)
        self.assertIn("task_output artifact", artifact_navigation.summary)
        self.assertIn("range=10..30", artifact_navigation.summary)
        self.assertIn(
            ("artifact", "output-1"),
            tuple((match.kind, match.object_id) for match in result.matches),
        )

    def test_artifact_catalog_marks_fallback_and_groups_current_state(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway",
                        seq=1,
                        session_id="session-1",
                        capabilities=("prompt.submit",),
                    ),
                    SessionInfoEvent(
                        event_id="session",
                        seq=2,
                        session_id="session-1",
                        title="Live session",
                    ),
                    RuntimeObjectEvent(
                        event_id="task",
                        seq=3,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="running",
                        label="Collect evidence",
                    ),
                    ArtifactAvailableEvent(
                        event_id="artifact-fallback",
                        seq=4,
                        artifact_id="artifact-1",
                        kind="summary",
                        session_id="session-1",
                        status="available",
                        summary="legacy replay artifact",
                        metadata=(("access_token", "hidden-access-token"),),
                    ),
                    ArtifactAvailableEvent(
                        event_id="artifact-descriptor",
                        seq=5,
                        artifact_id="artifact-2",
                        kind="artifact",
                        session_id="session-1",
                        status="available",
                        summary="descriptor artifact",
                        metadata=(("runtime_descriptor_type", "artifact"),),
                    ),
                )
            ),
            "artifact-1",
        )

        catalog_by_id = {row.artifact_id: row for row in state.artifact_catalog}
        groups = {row.group_id: row for row in state.catalog_groups}
        fallback_result = search_shell_state(state, "source:fallback")
        fallback_match = next(
            match for match in fallback_result.matches if match.kind == "artifact"
        )
        fallback_navigation = next(
            row
            for row in state.object_navigation
            if row.kind == "artifact" and row.object_id == "artifact-1"
        )
        rendered = "\n".join(state.inspector_lines)

        self.assertTrue(
            all(isinstance(row, CatalogGroupRow) for row in groups.values())
        )
        self.assertEqual(catalog_group_rows(state), state.catalog_groups)
        self.assertFalse(catalog_by_id["artifact-1"].descriptor_backed)
        self.assertEqual(catalog_by_id["artifact-1"].source_label, "fallback")
        self.assertIn("source:fallback", catalog_by_id["artifact-1"].facets)
        self.assertIn(
            "descriptor:unavailable",
            catalog_by_id["artifact-1"].facets,
        )
        self.assertTrue(catalog_by_id["artifact-2"].descriptor_backed)
        self.assertEqual(catalog_by_id["artifact-2"].source_label, "runtime_identity")
        self.assertEqual(fallback_match.title, "Artifact: summary fallback")
        self.assertIn("source=fallback", fallback_match.excerpt)
        self.assertIn("catalog source: product fallback", rendered)
        self.assertIn("product fallback", fallback_navigation.summary)
        self.assertEqual(groups["sessions"].count, 1)
        self.assertIn("live=1", groups["sessions"].summary)
        self.assertEqual(groups["tasks"].count, 1)
        self.assertIn("running=1", groups["tasks"].summary)
        self.assertEqual(groups["artifacts"].count, 2)
        self.assertIn("descriptor=1", groups["artifacts"].summary)
        self.assertIn("fallback=1", groups["artifacts"].summary)
        self.assertIn("artifact_source:fallback=1", groups["artifacts"].facets)
        self.assertNotIn("hidden-access-token", rendered)

    def test_selected_live_goal_exposes_visible_goal_actions(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="ready",
                        seq=1,
                        session_id="session-1",
                        capabilities=("prompt.submit", "goal.action"),
                    ),
                    SessionInfoEvent(
                        event_id="session-info",
                        seq=2,
                        session_id="session-1",
                        title="Live session",
                    ),
                    GoalStatusEvent(
                        event_id="goal-status",
                        seq=3,
                        goal_id="goal-1",
                        session_id="session-1",
                        status="active",
                        objective="ship RTUIR-008",
                    ),
                )
            ),
            "goal-1",
        )

        actions = {row.action_id: row for row in state.actions}

        self.assertEqual(actions["action.goal.status"].command, "/goal status")
        self.assertEqual(actions["action.goal.resume"].command, "/goal resume goal-1")
        self.assertEqual(actions["action.goal.pause"].command, "/goal pause")
        self.assertIn("active goal runtime", actions["action.goal.pause"].detail)
        self.assertIn("goal-1", actions["action.goal.pause"].detail)
        self.assertEqual(actions["action.goal.cancel"].command, "/goal cancel goal-1")
        self.assertEqual(actions["action.goal.run_once"].command, "/goal run --max 1")

    def test_selected_goal_actions_require_active_live_session(self) -> None:
        base = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="ready",
                    seq=1,
                    session_id="session-1",
                    capabilities=("prompt.submit", "goal.action"),
                ),
                SessionInfoEvent(
                    event_id="session-info",
                    seq=2,
                    session_id="session-1",
                    title="Live session",
                ),
                GoalStatusEvent(
                    event_id="goal-active",
                    seq=3,
                    goal_id="goal-1",
                    session_id="session-1",
                    status="active",
                    objective="ship active",
                ),
                GoalStatusEvent(
                    event_id="goal-other",
                    seq=4,
                    goal_id="goal-1",
                    session_id="session-2",
                    status="active",
                    objective="ship other",
                ),
            )
        )
        inactive_goal = next(row for row in base.goals if row.session_id == "session-2")
        active_goal = next(row for row in base.goals if row.session_id == "session-1")

        inactive_state = select_shell_object(base, inactive_goal.object_key)
        active_state = select_shell_object(base, active_goal.object_key)

        self.assertNotIn(
            "action.goal.resume",
            tuple(row.action_id for row in inactive_state.actions),
        )
        self.assertIn(
            "action.goal.resume",
            tuple(row.action_id for row in active_state.actions),
        )

    def test_selected_task_exposes_disabled_action_affordance(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="ready",
                        seq=1,
                        session_id="session-1",
                        capabilities=("prompt.submit", "goal.action"),
                    ),
                    SessionInfoEvent(
                        event_id="session-info",
                        seq=2,
                        session_id="session-1",
                        title="Live session",
                    ),
                    RuntimeObjectEvent(
                        event_id="runtime-task",
                        seq=3,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="running",
                        label="Collect evidence",
                    ),
                )
            ),
            "task-1",
        )

        task_action = next(
            row for row in state.actions if row.action_id == "action.task.unavailable"
        )

        self.assertFalse(task_action.enabled)
        self.assertEqual(task_action.command, "")
        self.assertIn("not exposed", task_action.detail)

    def test_replay_goal_selection_does_not_gain_live_goal_actions(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GoalStatusEvent(
                        event_id="goal-status",
                        seq=1,
                        goal_id="goal-1",
                        session_id="session-1",
                        status="active",
                        objective="ship RTUIR-008",
                    ),
                )
            ),
            "goal-1",
        )

        self.assertNotIn(
            "action.goal.resume",
            tuple(row.action_id for row in state.actions),
        )

    def test_shell_state_has_stable_object_ids_for_selection(self) -> None:
        state = build_shell_state(default_fake_events())

        transcript_ids = tuple(row.object_id for row in state.transcript)
        activity_ids = tuple(row.object_id for row in state.activity)

        self.assertIn("msg-user-001", transcript_ids)
        self.assertIn("msg-assistant-001", transcript_ids)
        self.assertIn("tool-001", activity_ids)
        self.assertIn("perm-001", activity_ids)
        self.assertIn("artifact-001", activity_ids)

    def test_empty_shell_state_uses_safe_placeholders(self) -> None:
        state = build_shell_state(())

        self.assertIsInstance(state, ProductShellState)
        self.assertEqual(state.session_id, "renewed")
        self.assertEqual(state.title, "Renewed Raygent Session")
        self.assertEqual(state.workspace_label, "Demo workspace")
        self.assertEqual(state.sessions, ())
        self.assertEqual(state.actions, ())
        self.assertEqual(state.artifacts, ())
        self.assertEqual(state.object_details, ())
        self.assertEqual(state.object_navigation, ())
        self.assertEqual(state.transcript, ())
        self.assertEqual(state.activity, ())
        self.assertIsNone(state.inspector_summary)
        self.assertEqual(state.inspector_lines, ("Select a workspace, action, activity, or transcript row for details.",))

    def test_selected_inspector_summary_is_compact_keyed_and_safe(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    RuntimeObjectEvent(
                        event_id="runtime-task",
                        seq=1,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="running",
                        label="Collect evidence",
                        detail="reading safe output",
                        owner_id="goal-1",
                        source_id="artifact-1",
                        metadata=(
                            ("project", "raygent-tui"),
                            ("access_token", "hidden-access-token"),
                        ),
                    ),
                )
            ),
            "task-1",
        )

        summary = state.inspector_summary
        rendered = "\n".join((*summary.facts, summary.summary)) if summary else ""

        self.assertIsInstance(summary, InspectorSummary)
        self.assertEqual(summary.kind, "task")
        self.assertEqual(summary.object_id, "task-1")
        self.assertEqual(summary.object_key, state.tasks[0].object_key)
        self.assertEqual(summary.summary, "reading safe output")
        self.assertIn(f"key: {state.tasks[0].object_key}", summary.facts)
        self.assertIn("session: session-1", summary.facts)
        self.assertIn("state: running", summary.facts)
        self.assertIn("owner: goal-1", summary.facts)
        self.assertNotIn("hidden-access-token", rendered)

    def test_selected_action_summary_stays_visible_when_action_is_selected(self) -> None:
        task_state = select_shell_object(
            build_shell_state(
                (
                    RuntimeObjectEvent(
                        event_id="runtime-task",
                        seq=1,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="running",
                        label="Collect evidence",
                    ),
                )
            ),
            "task-1",
        )
        unavailable_action = next(
            row
            for row in task_state.actions
            if row.action_id == "action.task.unavailable"
        )

        action_state = select_shell_object(task_state, unavailable_action.object_key)
        summary = action_state.inspector_summary

        self.assertEqual(action_state.selected_object_id, unavailable_action.object_key)
        self.assertEqual(action_state.inspector_title, "Action: Task Actions Unavailable")
        self.assertIsInstance(summary, InspectorSummary)
        self.assertEqual(summary.kind, "action")
        self.assertIn(f"key: {unavailable_action.object_key}", summary.facts)
        self.assertIn("state: disabled", summary.facts)
        self.assertIn("command: not available", summary.facts)
        self.assertIn(
            "detail: Raygent has not exposed a runtime-owned task action seam for task-1.",
            action_state.inspector_lines,
        )

    def test_object_navigation_rows_cover_safe_workspace_objects(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway-live",
                        seq=1,
                        session_id="session-1",
                        capabilities=("prompt.submit", "goal.action"),
                    ),
                    SessionInfoEvent(
                        event_id="session-live",
                        seq=2,
                        session_id="session-1",
                        title="Live session",
                    ),
                    UserMessageEvent(
                        event_id="message-user",
                        seq=3,
                        message_id="message-1",
                        text="inspect objects",
                        session_id="session-1",
                    ),
                    ToolStartedEvent(
                        event_id="tool-start",
                        seq=4,
                        tool_call_id="tool-1",
                        name="read_file",
                        session_id="session-1",
                    ),
                    ArtifactAvailableEvent(
                        event_id="artifact",
                        seq=5,
                        artifact_id="artifact-1",
                        kind="summary",
                        session_id="session-1",
                        summary="safe summary",
                    ),
                    GoalStatusEvent(
                        event_id="goal",
                        seq=6,
                        goal_id="goal-1",
                        session_id="session-1",
                        status="active",
                        objective="ship navigation",
                    ),
                    RuntimeObjectEvent(
                        event_id="task",
                        seq=7,
                        object_kind="task",
                        object_id="task-1",
                        session_id="session-1",
                        state="running",
                        label="collect evidence",
                    ),
                    RuntimeObjectEvent(
                        event_id="worker",
                        seq=8,
                        object_kind="worker",
                        object_id="worker-1",
                        session_id="session-1",
                        state="running",
                        label="review worker",
                    ),
                    GatewayLogEvent(
                        event_id="diagnostic",
                        seq=9,
                        message="gateway heartbeat",
                        source="gateway",
                    ),
                )
            ),
            "task-1",
        )

        rows = state.object_navigation
        kinds = {row.kind for row in rows}
        selected = next(row for row in rows if row.object_id == "task-1")
        task_action = next(
            row
            for row in rows
            if row.kind == "action" and row.object_id == "action.task.unavailable"
        )

        self.assertTrue(all(isinstance(row, NavigationRow) for row in rows))
        self.assertTrue(
            {
                "session",
                "action",
                "message",
                "tool",
                "artifact",
                "goal",
                "task",
                "worker",
                "diagnostic",
            }.issubset(kinds)
        )
        self.assertEqual(selected.kind, "task")
        self.assertTrue(selected.selected)
        self.assertIn("disabled", task_action.summary)
        self.assertEqual(tuple(row.object_key for row in rows), tuple(dict.fromkeys(row.object_key for row in rows)))
        self.assertEqual(object_navigation_rows(state), rows)

    def test_shell_state_maps_discovered_sessions_to_workspace_rows(self) -> None:
        events = session_discovery_to_events(
            SessionDiscovery(
                base_dir=Path("/repo/.raygent/transcripts"),
                sessions=(
                    DiscoveredSession(
                        summary=SessionSummary(
                            id="sess-1",
                            source="replay",
                            label="Replay session",
                            cwd="/repo",
                            mode="debug",
                        ),
                        transcript_path=Path("/repo/.raygent/transcripts/session.jsonl"),
                    ),
                ),
            )
        )

        state = build_shell_state(events)

        self.assertEqual(state.session_id, "session-index")
        self.assertEqual(state.title, "Session Discovery")
        self.assertEqual(state.workspace_label, "Replay discovery workspace")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("sess-1",))
        self.assertEqual(state.sessions[0].title, "Replay session")
        self.assertEqual(state.sessions[0].repo, "/repo")
        self.assertEqual(state.sessions[0].provider_model, "debug")
        self.assertEqual(state.sessions[0].kind, "discovery")
        self.assertEqual(state.sessions[0].status, "discovered")
        self.assertIn(("index_source", "replay.discovery"), state.sessions[0].metadata)
        self.assertIn(
            ("transcript_path", "/repo/.raygent/transcripts/session.jsonl"),
            state.sessions[0].metadata,
        )
        self.assertEqual(state.actions, ())
        self.assertEqual(state.transcript, ())
        rendered = "\n".join(object_detail_for_id(state, "sess-1").lines)
        self.assertIn("index_source: replay.discovery", rendered)
        self.assertIn(
            "transcript_path: /repo/.raygent/transcripts/session.jsonl",
            rendered,
        )

        result = search_shell_state(state, "transcript_path")

        self.assertEqual(tuple(row.session_id for row in result.state.sessions), ("sess-1",))

    def test_session_continuity_rows_summarize_recovery_and_handoffs(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway",
                        seq=1,
                        session_id="sess-1",
                        repo="/repo",
                        capabilities=("session.open", "session.replay"),
                    ),
                    SessionInfoEvent(
                        event_id="session",
                        seq=2,
                        session_id="sess-1",
                        title="Recoverable session",
                        repo="/repo",
                        metadata=(
                            ("index_source", "replay.discovery"),
                            (
                                "transcript_path",
                                "/repo/.raygent/transcripts/session.jsonl",
                            ),
                            ("runtime_identity", True),
                            ("runtime_identity_descriptor_count", 5),
                            ("runtime_descriptor_type", "recovery"),
                            ("transcript_path_present", True),
                            ("warning_count", 2),
                            ("sidechain_agent_count", 1),
                            ("restored_route_count", 3),
                            ("task_output_status_count", 4),
                            ("improvement_chain_status", "complete"),
                        ),
                    ),
                )
            ),
            "sess-1",
        )

        [continuity] = state.session_continuity
        rendered = "\n".join(state.inspector_lines)
        result = search_shell_state(state, "recovery:present")
        match = next(match for match in result.matches if match.kind == "session")

        self.assertIsInstance(continuity, SessionContinuityRow)
        self.assertEqual(session_continuity_rows(state), state.session_continuity)
        self.assertEqual(continuity.session_id, "sess-1")
        self.assertEqual(continuity.object_key, state.sessions[0].object_key)
        self.assertEqual(continuity.continuity_status, "recoverable")
        self.assertEqual(continuity.source_label, "replay.discovery")
        self.assertTrue(continuity.replay_openable)
        self.assertTrue(continuity.transcript_path_present)
        self.assertTrue(continuity.runtime_identity)
        self.assertTrue(continuity.recovery_present)
        self.assertEqual(continuity.warning_count, 2)
        self.assertEqual(continuity.sidechain_agent_count, 1)
        self.assertEqual(continuity.restored_route_count, 3)
        self.assertEqual(continuity.task_output_status_count, 4)
        self.assertEqual(continuity.improvement_chain_status, "complete")
        self.assertIn("status:recoverable", continuity.facets)
        self.assertIn("source:replay.discovery", continuity.facets)
        self.assertIn("handoff:replay_open", continuity.facets)
        self.assertIn("transcript:present", continuity.facets)
        self.assertIn("runtime_identity:present", continuity.facets)
        self.assertIn("recovery:present", continuity.facets)
        self.assertIn("sidechains:1", continuity.facets)
        self.assertIn("restored_routes:3", continuity.facets)
        self.assertIn("task_outputs:4", continuity.facets)
        self.assertIn("continuity: recoverable, source=replay.discovery", rendered)
        self.assertIn("handoff: replay open available", rendered)
        self.assertIn(
            "recovery: warnings=2, routes=3, task_outputs=4, improvement=complete",
            rendered,
        )
        self.assertEqual(tuple(row.session_id for row in result.state.sessions), ("sess-1",))
        self.assertIn("recovery=present", match.excerpt)
        self.assertEqual(
            tuple(row.action_id for row in state.actions),
            ("action.open_replay", "action.resume_session"),
        )

    def test_recovery_session_update_preserves_existing_session_fields(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway",
                        seq=1,
                        session_id="sess-1",
                        repo="/repo",
                        provider_profile="deepseek",
                        model="chat",
                        capabilities=("prompt.submit", "turn.abort"),
                    ),
                    SessionInfoEvent(
                        event_id="session",
                        seq=2,
                        session_id="sess-1",
                        title="Live session",
                        repo="/repo",
                        cwd="/repo",
                        provider_profile="deepseek",
                        model="chat",
                        metadata=(("index_source", "live"),),
                    ),
                    SessionInfoEvent(
                        event_id="recovery",
                        seq=3,
                        session_id="sess-1",
                        title="Runtime Recovery: sess-1",
                        metadata=(
                            ("runtime_descriptor_type", "recovery"),
                            ("runtime_ref_kind", "recovery"),
                            ("runtime_ref_id", "sess-1:runtime-recovery"),
                            ("runtime_lifecycle_category", "recoverable"),
                            ("runtime_native_status", "adopted"),
                            ("transcript_path_present", True),
                            ("warning_count", 2),
                            ("restored_route_count", 3),
                            ("task_output_status_count", 4),
                            ("improvement_chain_status", "complete"),
                        ),
                    ),
                )
            ),
            "sess-1",
        )

        [session] = state.sessions
        [continuity] = state.session_continuity
        rendered = "\n".join(state.inspector_lines)
        result = search_shell_state(state, "restored_routes:3")

        self.assertEqual(session.title, "Live session")
        self.assertEqual(session.repo, "/repo")
        self.assertEqual(session.cwd, "/repo")
        self.assertEqual(session.provider_model, "deepseek:chat")
        self.assertEqual(session.kind, "live")
        self.assertEqual(session.status, "live")
        self.assertTrue(continuity.recovery_present)
        self.assertEqual(continuity.continuity_status, "recoverable")
        self.assertIn(
            "runtime descriptor: recovery (recovery:sess-1:runtime-recovery)",
            rendered,
        )
        self.assertIn(
            "runtime recovery: transcript=present, warnings=2, routes=3, "
            "task_outputs=4, improvement=complete",
            rendered,
        )
        self.assertNotIn("warning_count:", rendered)
        self.assertEqual(
            tuple(row.session_id for row in result.state.sessions),
            ("sess-1",),
        )

    def test_resume_handoff_is_visible_and_non_executing(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    SessionInfoEvent(
                        event_id="session",
                        seq=1,
                        session_id="sess-recover",
                        title="Recoverable session",
                        metadata=(
                            ("runtime_descriptor_type", "recovery"),
                            ("runtime_ref_kind", "recovery"),
                            ("runtime_ref_id", "sess-recover:runtime-recovery"),
                            ("transcript_path_present", True),
                            ("warning_count", 2),
                            ("restored_route_count", 3),
                            ("task_output_status_count", 4),
                            ("improvement_chain_status", "complete"),
                        ),
                    ),
                )
            ),
            "sess-recover",
        )
        app = RenewedProductApp(state=state)

        [action] = app.state.actions
        result = app.execute_replay_command("/resume selected")
        missing = app.execute_replay_command("/resume missing")

        self.assertEqual(action.action_id, "action.resume_session")
        self.assertEqual(action.command, "/resume selected")
        self.assertIn("Raygent resume is not attached", action.detail)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "resume")
        self.assertIn("resume handoff only: sess-recover", result.detail)
        self.assertIn("Raygent resume is not attached", result.detail)
        self.assertIn("routes=3", result.detail)
        self.assertIn("task_outputs=4", result.detail)
        self.assertEqual(missing.status, "error")
        self.assertEqual(missing.detail, "unknown session: missing")

    def test_replay_open_handoff_uses_selected_session_metadata(self) -> None:
        state = select_shell_object(
            build_shell_state(
                session_discovery_to_events(
                    SessionDiscovery(
                        base_dir=Path("/repo/.raygent/transcripts"),
                        sessions=(
                            DiscoveredSession(
                                summary=SessionSummary(
                                    id="sess-1",
                                    source="replay",
                                    label="Replay session",
                                    cwd="/repo",
                                    mode="debug",
                                ),
                                transcript_path=Path(
                                    "/repo/.raygent/transcripts/session.jsonl"
                                ),
                            ),
                        ),
                    )
                )
            ),
            "sess-1",
        )
        app = RenewedProductApp(state=state)

        rendered = "\n".join(app.state.inspector_lines)
        result = app.execute_replay_command("/open selected")

        self.assertIn(
            "open replay: raygent-tui control --base-dir "
            "/repo/.raygent/transcripts --session-id sess-1",
            rendered,
        )
        self.assertEqual(tuple(row.action_id for row in app.state.actions), ("action.open_replay",))
        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.detail,
            "raygent-tui control --base-dir "
            "/repo/.raygent/transcripts --session-id sess-1",
        )
        self.assertIs(result.state, app.state)

    def test_opened_replay_session_preserves_open_handoff_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-open",
                            "label": "Replay open",
                        },
                        {
                            "type": "message",
                            "entry_id": "user",
                            "session_id": "sess-open",
                            "message": {
                                "role": "user",
                                "content": "open selected replay",
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )
            state = select_shell_object(
                build_shell_state(
                    replay_workspace_to_events(
                        SessionDiscovery(
                            base_dir=Path(tmpdir),
                            sessions=(
                                DiscoveredSession(
                                    summary=SessionSummary(
                                        id="sess-open",
                                        source="replay",
                                        label="Replay open",
                                    ),
                                    transcript_path=transcript_path,
                                ),
                            ),
                        ),
                        selected_session_id="sess-open",
                    )
                ),
                "sess-open",
            )
        app = RenewedProductApp(state=state)

        self.assertEqual(app.state.sessions[0].kind, "replay")
        self.assertIn(("transcript_path", str(transcript_path)), app.state.sessions[0].metadata)
        self.assertEqual(tuple(row.action_id for row in app.state.actions), ("action.open_replay",))
        self.assertEqual(app.execute_replay_command("/open sess-open").status, "ok")

    def test_shell_state_maps_live_session_to_workspace_row(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway-live",
                        seq=1,
                        session_id="sdk-live",
                        repo="/repo",
                        provider_profile="deepseek",
                        model="deepseek-v4-flash",
                        capabilities=("prompt.submit", "turn.abort", "permission.decide"),
                    ),
                    SessionInfoEvent(
                        event_id="session-live",
                        seq=2,
                        session_id="sdk-live",
                        title="Raygent SDK Live",
                        repo="/repo",
                        cwd="/repo",
                        provider_profile="deepseek",
                        model="deepseek-v4-flash",
                        metadata=(
                            ("index_source", "live.sdk"),
                            ("factory_mode", "raygent_factory"),
                            ("api_key", "hidden-secret"),
                            ("access_token", "hidden-access-token"),
                        ),
                    ),
                    StatusNoticeEvent(
                        event_id="status-running",
                        seq=3,
                        title="running",
                        detail="running",
                    ),
                )
            ),
            "sdk-live",
        )

        self.assertEqual(state.session_id, "sdk-live")
        self.assertEqual(state.workspace_label, "Live SDK workspace")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("sdk-live",))
        row = state.sessions[0]
        self.assertEqual(row.kind, "live")
        self.assertEqual(row.status, "running")
        self.assertEqual(row.repo, "/repo")
        self.assertEqual(row.cwd, "/repo")
        self.assertEqual(row.provider_model, "deepseek:deepseek-v4-flash")
        self.assertNotIn(("api_key", "hidden-secret"), row.metadata)
        self.assertNotIn(("access_token", "hidden-access-token"), row.metadata)
        self.assertIn("prompt.submit", row.capabilities)
        self.assertIn(
            ("/refresh", "/search ", "/reset", "/abort"),
            (tuple(action.command for action in state.actions[:4]),),
        )
        abort = next(action for action in state.actions if action.action_id == "action.abort")
        self.assertTrue(abort.enabled)
        self.assertEqual(abort.tone, "danger")
        search = next(action for action in state.actions if action.action_id == "action.search")
        self.assertFalse(search.enabled)
        self.assertEqual(state.transcript, ())
        self.assertEqual(state.inspector_title, "Session: Raygent SDK Live")
        rendered = "\n".join(state.inspector_lines)
        self.assertIn("workspace: live", rendered)
        self.assertIn("status: live", rendered)
        self.assertIn("provider: deepseek:deepseek-v4-flash", rendered)
        self.assertIn("index_source: live.sdk", rendered)
        self.assertIn("factory_mode: raygent_factory", rendered)
        self.assertNotIn("secret", rendered.lower())

    def test_selected_pending_permission_enables_visible_decision_actions(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    GatewayReadyEvent(
                        event_id="gateway-live",
                        seq=1,
                        session_id="sdk-live",
                        capabilities=("prompt.submit", "permission.decide"),
                    ),
                    SessionInfoEvent(
                        event_id="session-live",
                        seq=2,
                        session_id="sdk-live",
                        title="Raygent SDK Live",
                    ),
                    PermissionRequestEvent(
                        event_id="permission-live",
                        seq=3,
                        request_id="permission:write-1",
                        tool_name="Write",
                        reason="README.md edit",
                        session_id="sdk-live",
                    ),
                )
            ),
            "permission:write-1",
        )

        allow = next(
            action
            for action in state.actions
            if action.action_id == "action.permission.allow"
        )
        deny = next(
            action
            for action in state.actions
            if action.action_id == "action.permission.deny"
        )

        self.assertTrue(allow.enabled)
        self.assertEqual(allow.command, "/allow selected")
        self.assertTrue(deny.enabled)
        self.assertEqual(deny.command, "/deny selected")
        self.assertIn("permission:write-1", allow.detail)

    def test_selected_permission_actions_require_active_live_session(self) -> None:
        base = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-active",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="Write",
                    reason="active edit",
                    session_id="sdk-live",
                ),
                PermissionRequestEvent(
                    event_id="permission-other",
                    seq=4,
                    request_id="permission:write-1",
                    tool_name="Write",
                    reason="other edit",
                    session_id="other-live",
                ),
            )
        )
        inactive_permission = next(
            detail
            for detail in base.object_details
            if detail.kind == "permission" and detail.session_id == "other-live"
        )
        active_permission = next(
            detail
            for detail in base.object_details
            if detail.kind == "permission" and detail.session_id == "sdk-live"
        )

        inactive_state = select_shell_object(base, inactive_permission.object_key)
        active_state = select_shell_object(base, active_permission.object_key)
        inactive_allow = next(
            action
            for action in inactive_state.actions
            if action.action_id == "action.permission.allow"
        )
        active_allow = next(
            action
            for action in active_state.actions
            if action.action_id == "action.permission.allow"
        )

        self.assertFalse(inactive_allow.enabled)
        self.assertTrue(active_allow.enabled)
        self.assertIn("permission:write-1", active_allow.detail)

    def test_select_shell_object_shows_safe_artifact_details(self) -> None:
        state = select_shell_object(
            build_shell_state(default_fake_events()),
            "artifact-001",
        )

        detail = object_detail_for_id(state, "artifact-001")
        self.assertIsNotNone(detail)
        self.assertEqual(state.selected_object_id, detail.object_key)
        self.assertEqual(state.inspector_title, "Artifact: summary")
        rendered = "\n".join(state.inspector_lines)
        self.assertIn("summary: inspection summary", rendered)
        self.assertIn("path: artifacts/summary.json", rendered)
        self.assertIn("line_count: 42", rendered)
        self.assertNotIn("raw", rendered.lower())

    def test_shell_state_exposes_safe_artifact_rows(self) -> None:
        state = build_shell_state(default_fake_events())

        self.assertEqual(len(state.artifacts), 1)
        row = state.artifacts[0]
        self.assertIsInstance(row, ArtifactRow)
        self.assertEqual(row.artifact_id, "artifact-001")
        self.assertEqual(row.kind, "summary")
        self.assertEqual(row.status, "available")
        self.assertEqual(row.summary, "inspection summary")
        self.assertEqual(row.owner_id, "turn-001")
        self.assertEqual(row.path, "artifacts/summary.json")
        self.assertEqual(row.metadata, (("safe", True), ("line_count", 42)))

    def test_selected_artifact_detail_filters_unsafe_scalar_metadata(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    ArtifactAvailableEvent(
                        event_id="artifact-event",
                        seq=1,
                        artifact_id="artifact-secret",
                        kind="summary",
                        session_id="session",
                        summary="safe summary",
                        metadata=(
                            ("line_count", 10),
                            ("api_key", "hidden"),
                            ("access_token", "hidden-access-token"),
                            ("authorization_header", "Bearer hidden"),
                            ("token", "hidden-token"),
                            ("output", "raw output"),
                        ),
                    ),
                )
            ),
            "artifact-secret",
        )

        rendered = "\n".join(state.inspector_lines)
        self.assertEqual(state.artifacts[0].metadata, (("line_count", 10),))
        self.assertIn("line_count: 10", rendered)
        self.assertNotIn("api_key", rendered)
        self.assertNotIn("hidden-access-token", rendered)
        self.assertNotIn("authorization_header", rendered)
        self.assertNotIn("hidden-token", rendered)
        self.assertNotIn("raw output", rendered)

    def test_select_shell_object_can_show_message_and_permission_details(self) -> None:
        state = build_shell_state(default_fake_events())

        message_state = select_shell_object(state, "msg-user-001")
        permission_state = select_shell_object(state, "perm-001")

        self.assertEqual(message_state.inspector_title, "Message: user")
        self.assertIn("Review this project", message_state.inspector_lines)
        self.assertEqual(permission_state.inspector_title, "Permission Result")
        self.assertIn("state: resolved", permission_state.inspector_lines)
        self.assertIn("decision: allow", permission_state.inspector_lines)

    def test_diagnostic_detail_stays_out_of_transcript(self) -> None:
        state = select_shell_object(
            build_shell_state(default_fake_events()),
            "evt-011",
        )

        self.assertEqual(state.inspector_title, "Diagnostic: gateway.rpc")
        self.assertIn("received provider heartbeat", state.inspector_lines)
        self.assertNotIn(
            "received provider heartbeat",
            tuple(row.text for row in state.transcript),
        )

    def test_live_activity_status_and_permission_details_are_operator_readable(self) -> None:
        events = (
            GatewayReadyEvent(
                event_id="gateway-live",
                seq=1,
                session_id="sdk-live",
                capabilities=("prompt.submit", "permission.decide"),
            ),
            SessionInfoEvent(
                event_id="session-live",
                seq=2,
                session_id="sdk-live",
                title="Raygent SDK Live",
            ),
            StatusNoticeEvent(
                event_id="status-running",
                seq=3,
                title="Raygent SDK Live running - 0 events",
                detail="running",
            ),
            ToolStartedEvent(
                event_id="tool-started",
                seq=4,
                tool_call_id="tool-read",
                name="read_file",
                session_id="sdk-live",
                input_summary="README.md",
            ),
            PermissionRequestEvent(
                event_id="permission-request",
                seq=5,
                request_id="permission:write-1",
                tool_name="Write",
                reason="README.md edit",
                session_id="sdk-live",
                input_summary="README.md",
                affected_scope="/repo/README.md",
                choices=(
                    DecisionChoice("allow-once", "Allow once", "primary"),
                    DecisionChoice("deny", "Deny", "danger"),
                ),
            ),
        )

        state = select_shell_object(
            build_shell_state(events),
            "permission:write-1",
        )

        self.assertEqual(state.status, "waiting for permission")
        self.assertEqual(state.transcript, ())
        self.assertIn("permission: Write", tuple(row.label for row in state.activity))
        self.assertEqual(state.inspector_title, "Permission: Write")
        rendered = "\n".join(state.inspector_lines)
        self.assertIn("request: permission:write-1", rendered)
        self.assertIn("state: pending", rendered)
        self.assertIn("affected scope: /repo/README.md", rendered)
        self.assertIn("/allow permission:write-1", rendered)
        self.assertIn("Allow once [allow-once]", rendered)
        self.assertIn("Allow Selected", rendered)

    def test_status_error_and_diagnostic_details_are_selectable(self) -> None:
        state = build_shell_state(
            (
                StatusNoticeEvent(
                    event_id="status-running",
                    seq=1,
                    title="Raygent SDK Live running - 0 events",
                    detail="running",
                ),
                ErrorEvent(
                    event_id="error-live",
                    seq=2,
                    title="Live command failed",
                    detail="permission.decide: resolver unavailable",
                    code="permission_error",
                    recoverable=True,
                ),
                GatewayLogEvent(
                    event_id="diagnostic-live",
                    seq=3,
                    message="provider heartbeat",
                    source="live.inspector",
                ),
            )
        )

        status_state = select_shell_object(state, "status-running")
        error_state = select_shell_object(state, "error-live")
        diagnostic_state = select_shell_object(state, "diagnostic-live")

        self.assertEqual(state.status, "failed")
        self.assertEqual(status_state.inspector_title, "Status: Raygent SDK Live running - 0 events")
        self.assertIn("title: Raygent SDK Live running", "\n".join(status_state.inspector_lines))
        self.assertEqual(error_state.inspector_title, "Error: Live command failed")
        self.assertIn("recoverable: True", error_state.inspector_lines)
        self.assertEqual(diagnostic_state.inspector_title, "Diagnostic: live.inspector")
        self.assertEqual(tuple(row.text for row in diagnostic_state.transcript), ())

    def test_unknown_selection_clears_selected_detail(self) -> None:
        state = select_shell_object(
            build_shell_state(default_fake_events()),
            "missing",
        )

        self.assertIsNone(state.selected_object_id)
        self.assertIsNone(object_detail_for_id(state, "missing"))

    def test_search_shell_state_filters_visible_rows_and_details(self) -> None:
        result = search_shell_state(build_shell_state(default_fake_events()), "artifact")

        self.assertTrue(result.active)
        self.assertGreaterEqual(result.match_count, 1)
        self.assertEqual(tuple(row.label for row in result.state.activity), ("artifact: summary",))
        self.assertEqual(
            tuple(row.artifact_id for row in result.state.artifacts),
            ("artifact-001",),
        )
        self.assertEqual(result.state.transcript, ())
        self.assertEqual(result.state.diagnostics, ())
        self.assertIn(
            ("artifact", "artifact-001"),
            tuple((match.kind, match.object_id) for match in result.matches),
        )

    def test_search_shell_state_preserves_diagnostic_isolation(self) -> None:
        result = search_shell_state(build_shell_state(default_fake_events()), "heartbeat")

        self.assertEqual(result.state.transcript, ())
        self.assertEqual(tuple(row.object_id for row in result.state.diagnostics), ("evt-011",))
        self.assertEqual(result.state.inspector_title, "Diagnostics")

    def test_search_shell_state_uses_safe_detail_lines_only(self) -> None:
        state = build_shell_state(
            (
                ArtifactAvailableEvent(
                    event_id="artifact-event",
                    seq=1,
                    artifact_id="artifact-secret",
                    kind="summary",
                    session_id="session",
                    summary="safe summary",
                    metadata=(
                        ("line_count", 10),
                        ("api_key", "hidden-token"),
                        ("access_token", "hidden-access-token"),
                    ),
                ),
            )
        )

        safe_result = search_shell_state(state, "line_count")
        unsafe_result = search_shell_state(state, "hidden-token")
        compound_unsafe_result = search_shell_state(state, "hidden-access-token")

        self.assertEqual(tuple(row.object_id for row in safe_result.state.activity), ("artifact-secret",))
        self.assertEqual(
            tuple(row.artifact_id for row in safe_result.state.artifacts),
            ("artifact-secret",),
        )
        self.assertGreaterEqual(safe_result.match_count, 1)
        self.assertEqual(unsafe_result.match_count, 0)
        self.assertEqual(unsafe_result.state.activity, ())
        self.assertEqual(unsafe_result.state.artifacts, ())
        self.assertEqual(compound_unsafe_result.match_count, 0)
        self.assertEqual(compound_unsafe_result.state.activity, ())
        self.assertEqual(compound_unsafe_result.state.artifacts, ())

    def test_renewed_app_accepts_explicit_events_and_mode_label(self) -> None:
        events = (
            UserMessageEvent(
                event_id="evt-custom",
                seq=1,
                message_id="msg-custom",
                text="custom event stream",
                session_id="session-custom",
            ),
        )

        app = RenewedProductApp(events=events, mode_label="replay")

        self.assertEqual(app.mode_label, "replay")
        self.assertEqual(tuple(row.text for row in app.state.transcript), ("custom event stream",))

    def test_renewed_app_accepts_prebuilt_state(self) -> None:
        state = build_shell_state(())

        app = RenewedProductApp(state=state, mode_label="state")

        self.assertIs(app.state, state)
        self.assertEqual(app.mode_label, "state")

    def test_renewed_app_preserves_explicit_empty_events(self) -> None:
        app = RenewedProductApp(events=(), mode_label="empty")

        self.assertEqual(app.state.transcript, ())
        self.assertEqual(app.state.activity, ())
        self.assertEqual(app.mode_label, "empty")

    def test_renewed_app_accepts_initial_search_query(self) -> None:
        app = RenewedProductApp(search_query="artifact")

        self.assertTrue(app.search_result.active)
        self.assertEqual(tuple(row.label for row in app.state.activity), ("artifact: summary",))
        self.assertEqual(app.state.transcript, ())

    def test_status_text_names_demo_and_live_workspace_modes(self) -> None:
        demo = RenewedProductApp(events=(), mode_label="fake gateway")
        live = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit",),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            mode_label="live sdk",
        )

        demo_status = demo._status_text()
        live_status = live._status_text()

        self.assertNotIn("\n", demo_status)
        self.assertNotIn("\n", live_status)
        self.assertIn("Demo workspace", demo_status)
        self.assertIn("Live SDK workspace", live_status)
        self.assertIn("demo", demo_status)
        self.assertIn("live", live_status)

    def test_live_status_strip_surfaces_session_context(self) -> None:
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    repo="/Users/example/raygent_TUI",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    capabilities=(
                        "prompt.submit",
                        "turn.abort",
                        "permission.decide",
                        "transcript.search",
                    ),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                    repo="/Users/example/raygent_TUI",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    metadata=(("context_profile", "large"),),
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                ),
                GoalStatusEvent(
                    event_id="goal-status",
                    seq=4,
                    goal_id="goal-1",
                    session_id="sdk-live",
                    status="active",
                    tokens_used=42,
                    token_budget=100,
                ),
            ),
            mode_label="live sdk",
            preferred_provider_profile="openai",
        )

        status = app._status_text()

        self.assertNotIn("\n", status)
        self.assertIn("Raygent", status)
        self.assertIn("live", status)
        self.assertIn("Live SDK workspace", status)
        self.assertIn("session sdk-live", status)
        self.assertIn("repo raygent_TUI", status)
        self.assertIn("model deepseek:deepseek-chat", status)
        self.assertIn("permission 1", status)
        self.assertIn("usage 42/100", status)
        self.assertNotIn("/Users/example", status)

        async def run_mounted_assertions() -> None:
            async with app.run_test():
                rendered = str(app.query_one("#status-rule", Static).render())

                self.assertNotIn("\n", rendered)
                self.assertIn("repo raygent_TUI", rendered)

        asyncio.run(run_mounted_assertions())

    def test_replay_commands_list_search_and_reset(self) -> None:
        app = RenewedProductApp()

        sessions = app.execute_replay_command("/sessions")
        objects = app.execute_replay_command("/objects")
        search = app.execute_replay_command("/search artifact")
        matches = app.execute_replay_command("/matches")
        reset = app.execute_replay_command("/reset")

        self.assertEqual(sessions.status, "ok")
        self.assertIn("1 session(s)", sessions.detail)
        self.assertEqual(objects.status, "ok")
        self.assertIn("object(s)", objects.detail)
        self.assertIn("artifact-001", objects.detail)
        self.assertIn("pok:", objects.detail)
        self.assertEqual(search.status, "ok")
        self.assertEqual(tuple(row.label for row in search.state.activity), ("artifact: summary",))
        self.assertEqual(search.state.transcript, ())
        self.assertGreaterEqual(len(search.matches), 1)
        self.assertEqual(matches.status, "ok")
        self.assertEqual(matches.command, "matches")
        self.assertIn("match(es) for artifact", matches.detail)
        self.assertIn("pok:", matches.detail)
        self.assertEqual(reset.status, "ok")
        self.assertEqual(app.search_query, "")
        self.assertGreater(len(reset.state.transcript), 0)

    def test_replay_matches_command_reports_no_active_and_no_matches(self) -> None:
        app = RenewedProductApp()

        inactive = app.execute_replay_command("/matches")
        search = app.execute_replay_command("/search definitely-not-rendered")
        empty = app.execute_replay_command("/matches")

        self.assertEqual(inactive.detail, "no active search")
        self.assertEqual(search.status, "ok")
        self.assertEqual(search.matches, ())
        self.assertEqual(empty.detail, "0 match(es) for definitely-not-rendered")

    def test_replay_select_command_accepts_stable_product_key(self) -> None:
        app = RenewedProductApp()
        artifact_key = app.base_state.artifacts[0].object_key

        result = app.execute_replay_command(f"/select {artifact_key}")

        self.assertEqual(result.status, "ok")
        self.assertEqual(app.state.selected_object_id, artifact_key)
        self.assertEqual(app.state.inspector_title, "Artifact: summary")

    def test_replay_select_command_accepts_unique_display_id(self) -> None:
        app = RenewedProductApp()

        result = app.execute_replay_command("/select artifact-001")

        self.assertEqual(result.status, "ok")
        self.assertEqual(app.state.inspector_title, "Artifact: summary")

    def test_replay_select_command_rejects_ambiguous_display_id(self) -> None:
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="message",
                    seq=1,
                    message_id="shared",
                    text="shared message",
                    session_id="session-1",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact",
                    seq=2,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session-1",
                    summary="shared artifact",
                ),
            )
        )

        result = app.execute_replay_command("/select shared")

        self.assertEqual(result.status, "error")
        self.assertIn("ambiguous object id", result.detail)
        self.assertIsNone(app.state.selected_object_id)

    def test_live_app_keeps_objects_matches_and_select_commands_local(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit",),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        session_key = app.base_state.sessions[0].object_key

        objects = asyncio.run(app.execute_composer_command("/objects"))
        matches = asyncio.run(app.execute_composer_command("/matches"))
        selected = asyncio.run(app.execute_composer_command(f"/select {session_key}"))

        self.assertEqual(objects.status, "ok")
        self.assertEqual(matches.status, "ok")
        self.assertEqual(matches.detail, "no active search")
        self.assertEqual(selected.status, "ok")
        self.assertEqual(app.state.selected_object_id, session_key)
        self.assertEqual(gateway.commands, [])

    def test_replay_command_rejects_live_prompt_submit(self) -> None:
        app = RenewedProductApp()

        result = app.execute_replay_command("run this live prompt")

        self.assertEqual(result.status, "error")
        self.assertIn("/matches", result.detail)
        self.assertIn("/select", result.detail)
        self.assertIn("live prompt submit remains staged", result.detail)

    def test_replay_export_command_requires_selection(self) -> None:
        app = RenewedProductApp()

        result = app.execute_replay_command("/export")

        self.assertEqual(result.status, "error")
        self.assertIsNone(result.export_payload)

    def test_replay_artifacts_command_lists_safe_artifact_rows(self) -> None:
        app = RenewedProductApp()

        result = app.execute_replay_command("/artifacts")

        self.assertEqual(result.command, "artifacts")
        self.assertEqual(result.status, "ok")
        self.assertIn("1 artifact(s)", result.detail)
        self.assertIn("artifact-001 [summary/available]", result.detail)

    def test_replay_export_command_uses_safe_selected_detail(self) -> None:
        state = select_shell_object(
            build_shell_state(
                (
                    ArtifactAvailableEvent(
                        event_id="artifact-event",
                        seq=1,
                        artifact_id="artifact-secret",
                        kind="summary",
                        session_id="session",
                        summary="safe summary",
                        metadata=(
                            ("line_count", 10),
                            ("api_key", "hidden-token"),
                        ),
                    ),
                )
            ),
            "artifact-secret",
        )
        app = RenewedProductApp(state=state)

        result = app.execute_replay_command("/export")

        self.assertEqual(result.status, "ok")
        self.assertIsNotNone(result.export_payload)
        rendered = json.dumps(result.export_payload, sort_keys=True)
        self.assertIn("line_count: 10", rendered)
        self.assertNotIn("hidden-token", rendered)
        self.assertNotIn("api_key", rendered)

    def test_replay_export_artifact_command_uses_safe_artifact_detail(self) -> None:
        app = RenewedProductApp(
            events=(
                ArtifactAvailableEvent(
                    event_id="artifact-event",
                    seq=1,
                    artifact_id="artifact-secret",
                    kind="summary",
                    session_id="session",
                    summary="safe summary",
                    metadata=(
                        ("line_count", 10),
                        ("api_key", "hidden-token"),
                        ("access_token", "hidden-access-token"),
                        ("output", "raw output"),
                    ),
                ),
            )
        )

        explicit = app.execute_replay_command("/export artifact artifact-secret")
        shorthand = app.execute_replay_command("/export artifact-secret")
        missing = app.execute_replay_command("/export artifact missing")

        self.assertEqual(explicit.status, "ok")
        self.assertEqual(explicit.detail, "exported artifact: artifact-secret")
        self.assertIsNotNone(explicit.export_payload)
        self.assertEqual(shorthand.status, "ok")
        self.assertEqual(missing.status, "error")
        rendered = json.dumps(explicit.export_payload, sort_keys=True)
        self.assertIn("line_count: 10", rendered)
        self.assertNotIn("hidden-token", rendered)
        self.assertNotIn("hidden-access-token", rendered)
        self.assertNotIn("raw output", rendered)
        self.assertNotIn("api_key", rendered)

    def test_replay_export_artifact_id_resolves_artifact_kind(self) -> None:
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="message-shared",
                    seq=1,
                    message_id="shared",
                    text="message with shared id",
                    session_id="session",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-shared",
                    seq=2,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session",
                    summary="artifact with shared id",
                ),
            )
        )

        result = app.execute_replay_command("/export artifact shared")

        self.assertEqual(result.status, "ok")
        self.assertIsNotNone(result.export_payload)
        rendered = json.dumps(result.export_payload, sort_keys=True)
        self.assertIn("artifact with shared id", rendered)
        self.assertNotIn("message with shared id", rendered)

    def test_replay_export_artifact_id_reports_ambiguous_display_id(self) -> None:
        app = RenewedProductApp(
            events=(
                ArtifactAvailableEvent(
                    event_id="artifact-one",
                    seq=1,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session-one",
                    summary="first artifact",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-two",
                    seq=2,
                    artifact_id="shared",
                    kind="summary",
                    session_id="session-two",
                    summary="second artifact",
                ),
            )
        )
        second_key = app.base_state.artifacts[1].object_key

        ambiguous = app.execute_replay_command("/export artifact shared")
        self.assertTrue(app.select_object(second_key))
        selected = app.execute_replay_command("/export selected")

        self.assertEqual(ambiguous.status, "error")
        self.assertIn("ambiguous artifact id", ambiguous.detail)
        self.assertEqual(selected.status, "ok")
        rendered = json.dumps(selected.export_payload, sort_keys=True)
        self.assertIn("second artifact", rendered)
        self.assertNotIn("first artifact", rendered)

    def test_renewed_app_rejects_state_and_events_together(self) -> None:
        state = build_shell_state(())

        with self.assertRaises(ValueError):
            RenewedProductApp(state=state, events=default_fake_events())

    def test_run_control_feeds_discovery_events_to_shell(self) -> None:
        with patch("raygent_tui.tui.run_renewed_product_shell", return_value=0) as run_shell:
            code = run_control("/missing/transcripts")

        self.assertEqual(code, 0)
        kwargs = run_shell.call_args.kwargs
        self.assertEqual(kwargs["mode_label"], "control replay discovery")
        state = build_shell_state(kwargs["events"])
        self.assertEqual(state.session_id, "session-index")
        self.assertEqual(state.title, "Session Discovery")
        self.assertEqual(state.sessions, ())

    def test_run_control_can_open_selected_replay_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            transcript_path = Path(tmpdir) / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-open",
                            "label": "Replay open",
                        },
                        {
                            "type": "message",
                            "entry_id": "user",
                            "session_id": "sess-open",
                            "message": {
                                "role": "user",
                                "content": "open selected replay",
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )
            with patch("raygent_tui.tui.run_renewed_product_shell", return_value=0) as run_shell:
                code = run_control(tmpdir, session_id="sess-open")

        self.assertEqual(code, 0)
        kwargs = run_shell.call_args.kwargs
        self.assertEqual(kwargs["mode_label"], "control replay session")
        state = build_shell_state(kwargs["events"])
        self.assertEqual(state.session_id, "sess-open")
        self.assertEqual(state.workspace_label, "Replay session workspace")
        self.assertEqual(tuple(row.text for row in state.transcript), ("open selected replay",))

    def test_run_live_sdk_feeds_initial_snapshot_to_shell(self) -> None:
        with patch("raygent_tui.tui.run_renewed_product_shell", return_value=0) as run_shell:
            code = run_live_sdk(
                FakeAttachedSDKSession(),
                "hello",
                label="Raygent SDK: demo-model",
                session_id="sdk-live",
            )

        self.assertEqual(code, 0)
        kwargs = run_shell.call_args.kwargs
        self.assertEqual(kwargs["mode_label"], "live sdk")
        state = build_shell_state(kwargs["events"])
        self.assertEqual(state.session_id, "sdk-live")
        self.assertEqual(state.title, "Raygent SDK: demo-model")
        self.assertEqual(state.repo, "/repo")
        self.assertEqual(state.provider_model, "custom:demo-model")
        self.assertEqual(state.workspace_label, "Live SDK workspace")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("sdk-live",))
        self.assertEqual(state.sessions[0].kind, "live")
        self.assertEqual(state.sessions[0].status, "ready")
        self.assertIn("/refresh", tuple(action.command for action in state.actions))
        self.assertEqual(state.transcript, ())


class FakeCommandGateway:
    def __init__(self) -> None:
        self.commands: list[object] = []

    async def handle_command(
        self,
        command: object,
        *,
        seq_start: int,
    ) -> tuple[object, ...]:
        self.commands.append(command)
        if isinstance(command, SubmitPromptCommand):
            return (
                UserMessageEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    message_id=f"user-{seq_start:03d}",
                    text=command.prompt,
                    session_id=command.session_id or "session",
                ),
                AssistantResultEvent(
                    event_id=f"fake-{seq_start + 1:03d}",
                    seq=seq_start + 1,
                    message_id=f"assistant-{seq_start + 1:03d}",
                    text="fake response",
                    session_id=command.session_id or "session",
                ),
            )
        if isinstance(command, AbortTurnCommand):
            return (
                StatusNoticeEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    title="aborted",
                    detail=command.reason,
                ),
            )
        if isinstance(command, RefreshLiveCommand):
            return (
                StatusNoticeEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    title="refreshed",
                    detail=command.session_id or "session",
                ),
            )
        if isinstance(command, TranscriptSearchCommand):
            return (
                StatusNoticeEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    title="transcript search complete",
                    detail=command.query,
                ),
            )
        if isinstance(command, TaskOutputInspectCommand):
            return (
                ArtifactAvailableEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    artifact_id=f"task-output-{command.task_id}",
                    kind="task_output",
                    session_id=command.session_id or "session",
                    owner_id=command.task_id,
                    status="available",
                    summary=f"task output: {command.task_id}",
                    metadata=(("task_id", command.task_id), ("bytes_total", 12)),
                ),
            )
        if isinstance(command, PermissionDecisionCommand):
            return (
                PermissionResultEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    request_id=command.request_id,
                    decision=command.decision,
                    session_id="session",
                    reason=command.reason,
                    choice_id=command.choice_id,
                ),
            )
        if isinstance(command, GoalActionCommand):
            return (
                GoalStatusEvent(
                    event_id=f"fake-{seq_start:03d}",
                    seq=seq_start,
                    goal_id=command.goal_id or "goal-1",
                    session_id=command.session_id or "session",
                    status="active",
                    objective=command.objective or "",
                    detail=command.action,
                    turn_count=1,
                ),
            )
        return ()


class ProductShellCommandRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_prompt_appends_gateway_events_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(gateway=gateway)

        events = await runner.submit_prompt("hello")

        self.assertIsInstance(gateway.commands[0], SubmitPromptCommand)
        self.assertEqual(len(events), 2)
        self.assertEqual(
            tuple(row.text for row in runner.state.transcript),
            ("hello", "fake response"),
        )

    async def test_abort_appends_gateway_status_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(gateway=gateway, events=default_fake_events())

        events = await runner.abort_turn(reason="stop")

        self.assertIsInstance(gateway.commands[0], AbortTurnCommand)
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(runner.state.status, "aborted")
        self.assertIn("stop", runner.state.activity[-1].detail)

    async def test_refresh_appends_gateway_status_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(gateway=gateway)

        events = await runner.refresh_live()

        self.assertIsInstance(gateway.commands[0], RefreshLiveCommand)
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(runner.state.status, "refreshed")

    async def test_transcript_search_appends_gateway_status_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(
            gateway=gateway,
            events=(
                GatewayReadyEvent(
                    event_id="ready",
                    seq=1,
                    session_id="session-1",
                    capabilities=("prompt.submit",),
                ),
            ),
        )

        events = await runner.search_transcript("needle", max_results=3)

        command = gateway.commands[0]
        self.assertIsInstance(command, TranscriptSearchCommand)
        self.assertEqual(command.query, "needle")
        self.assertEqual(command.session_id, "session-1")
        self.assertEqual(command.max_results, 3)
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(runner.state.status, "transcript search complete")

    async def test_task_output_inspect_appends_safe_artifact_to_state(self) -> None:
        gateway = FakeCommandGateway()
        runner = ProductShellCommandRunner(
            gateway=gateway,
            events=(
                GatewayReadyEvent(
                    event_id="ready",
                    seq=1,
                    session_id="session-1",
                    capabilities=("prompt.submit",),
                ),
            ),
        )

        events = await runner.inspect_task_output("task-1", max_bytes=128)

        command = gateway.commands[0]
        self.assertIsInstance(command, TaskOutputInspectCommand)
        self.assertEqual(command.task_id, "task-1")
        self.assertEqual(command.session_id, "session-1")
        self.assertEqual(command.max_bytes, 128)
        self.assertEqual(events[0].type, "artifact.available")
        self.assertEqual(tuple(row.task_id for row in runner.state.tasks), ("task-1",))

    async def test_runner_requires_gateway_command_handler(self) -> None:
        runner = ProductShellCommandRunner(gateway=object())

        with self.assertRaises(TypeError):
            await runner.submit_prompt("hello")

    async def test_live_app_composer_submits_prompt_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("hello")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "prompt")
        self.assertIsInstance(gateway.commands[0], SubmitPromptCommand)
        self.assertEqual(
            tuple(row.text for row in app.state.transcript),
            ("hello", "fake response"),
        )

    async def test_live_app_help_and_unknown_slash_commands_stay_local(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        help_result = await app.execute_composer_command("/help")
        unknown_result = await app.execute_composer_command("/nonsense")
        staged_result = await app.execute_composer_command("/tools")

        self.assertEqual(help_result.status, "ok")
        self.assertEqual(help_result.command, "help")
        self.assertIn("/task-output inspect", help_result.detail)
        self.assertEqual(unknown_result.status, "error")
        self.assertEqual(unknown_result.command, "unknown")
        self.assertIn("unknown command: /nonsense", unknown_result.detail)
        self.assertIn("/help", unknown_result.detail)
        self.assertEqual(staged_result.status, "error")
        self.assertEqual(staged_result.command, "tools")
        self.assertIn("Raygent owns tool execution", staged_result.detail)
        self.assertEqual(gateway.commands, [])

    async def test_replay_app_live_only_registry_command_reports_boundary(self) -> None:
        app = RenewedProductApp()

        result = await app.execute_composer_command("/refresh")

        self.assertEqual(result.status, "error")
        self.assertEqual(result.command, "refresh")
        self.assertIn("requires an attached live Raygent session", result.detail)

    async def test_live_app_composer_aborts_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/abort")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "abort")
        self.assertIsInstance(gateway.commands[0], AbortTurnCommand)
        self.assertEqual(app.state.status, "aborted")

    async def test_live_app_composer_refreshes_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/refresh")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "refresh")
        self.assertIsInstance(gateway.commands[0], RefreshLiveCommand)
        self.assertEqual(app.state.status, "refreshed")

    async def test_live_app_composer_runs_runtime_transcript_search(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/transcript search needle")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "transcript.search")
        command = gateway.commands[0]
        self.assertIsInstance(command, TranscriptSearchCommand)
        self.assertEqual(command.query, "needle")
        self.assertEqual(app.state.status, "transcript search complete")

    async def test_live_app_composer_inspects_selected_task_output(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="ready",
                    seq=1,
                    session_id="session-1",
                    capabilities=("prompt.submit",),
                ),
                ArtifactAvailableEvent(
                    event_id="task-output",
                    seq=2,
                    artifact_id="artifact-1",
                    kind="task_output",
                    session_id="session-1",
                    owner_id="task-1",
                    status="available",
                    summary="task output: task-1",
                    metadata=(("task_id", "task-1"),),
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        self.assertTrue(app.select_object(app.state.artifacts[0].object_key))

        result = await app.execute_composer_command("/task-output inspect selected")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "task-output.inspect")
        command = gateway.commands[0]
        self.assertIsInstance(command, TaskOutputInspectCommand)
        self.assertEqual(command.task_id, "task-1")

    async def test_live_app_reset_preserves_workspace_identity(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "turn.abort"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            gateway=gateway,
            mode_label="live sdk",
            search_query="refresh",
        )

        result = await app.execute_composer_command("/reset")

        self.assertEqual(result.status, "ok")
        self.assertEqual(app.state.session_id, "sdk-live")
        self.assertEqual(app.state.workspace_label, "Live SDK workspace")
        self.assertEqual(app.search_query, "")

    async def test_live_app_visible_action_refreshes_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "turn.abort", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )

        result = await app.activate_action("action.refresh")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "refresh")
        self.assertIsInstance(gateway.commands[0], RefreshLiveCommand)

    async def test_live_app_disabled_action_does_not_call_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "turn.abort"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )

        result = await app.activate_action("action.abort")

        self.assertEqual(result.status, "error")
        self.assertIn("unavailable", result.detail)
        self.assertEqual(gateway.commands, [])

    async def test_live_app_composer_allows_permission_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/allow permission:write-1 scoped")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "allow")
        command = gateway.commands[0]
        self.assertIsInstance(command, PermissionDecisionCommand)
        self.assertEqual(command.request_id, "permission:write-1")
        self.assertEqual(command.decision, "allow")
        self.assertEqual(command.reason, "scoped")
        self.assertEqual(app.state.activity[-1].label, "permission result")
        self.assertEqual(app.state.activity[-1].detail, "allow")

    async def test_live_app_composer_denies_permission_through_gateway(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/deny permission:write-1 no")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "deny")
        command = gateway.commands[0]
        self.assertIsInstance(command, PermissionDecisionCommand)
        self.assertEqual(command.request_id, "permission:write-1")
        self.assertEqual(command.decision, "deny")
        self.assertEqual(command.reason, "no")
        self.assertEqual(app.state.activity[-1].label, "permission result")
        self.assertEqual(app.state.activity[-1].detail, "deny")

    async def test_live_app_composer_rejects_permission_decision_without_id(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        result = await app.execute_composer_command("/allow ")

        self.assertEqual(result.status, "error")
        self.assertEqual(gateway.commands, [])

    async def test_live_app_composer_searches_and_resets_without_gateway_calls(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=default_fake_events(),
            gateway=gateway,
            mode_label="live",
        )

        search = await app.execute_composer_command("/search artifact")
        matches = await app.execute_composer_command("/matches")
        reset = await app.execute_composer_command("/reset")

        self.assertEqual(search.status, "ok")
        self.assertEqual(search.command, "search")
        self.assertEqual(tuple(row.label for row in search.state.activity), ("artifact: summary",))
        self.assertEqual(matches.command, "matches")
        self.assertIn("match(es) for artifact", matches.detail)
        self.assertEqual(reset.status, "ok")
        self.assertEqual(reset.command, "reset")
        self.assertEqual(app.search_query, "")
        self.assertGreater(len(reset.state.transcript), 0)
        self.assertEqual(gateway.commands, [])

    async def test_live_app_resume_handoff_stays_local(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sess-recover",
                    repo="/repo",
                    capabilities=("prompt.submit", "turn.abort"),
                ),
                SessionInfoEvent(
                    event_id="session-recovery",
                    seq=2,
                    session_id="sess-recover",
                    title="Recoverable live session",
                    metadata=(
                        ("runtime_descriptor_type", "recovery"),
                        ("runtime_ref_kind", "recovery"),
                        ("restored_route_count", 2),
                    ),
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        app.select_object("sess-recover")

        result = await app.execute_composer_command("/resume selected")

        self.assertEqual(result.status, "ok")
        self.assertIn("resume handoff only: sess-recover", result.detail)
        self.assertEqual(gateway.commands, [])

    async def test_live_app_composer_keeps_safe_artifact_commands_local(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=default_fake_events(),
            gateway=gateway,
            mode_label="live",
        )

        artifacts = await app.execute_composer_command("/artifacts")
        export = await app.execute_composer_command("/export artifact artifact-001")
        sessions = await app.execute_composer_command("/sessions")

        self.assertEqual(artifacts.status, "ok")
        self.assertEqual(artifacts.command, "artifacts")
        self.assertIn("artifact-001 [summary/available]", artifacts.detail)
        self.assertEqual(export.status, "ok")
        self.assertEqual(export.command, "export")
        self.assertIsNotNone(export.export_payload)
        self.assertEqual(sessions.status, "ok")
        self.assertEqual(gateway.commands, [])

    async def test_live_app_model_command_sets_local_preference_only(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                    capabilities=("prompt.submit",),
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )

        result = await app.execute_composer_command("/model anthropic")
        status = await app.execute_composer_command("/model")
        missing = await app.execute_composer_command("/model missing")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "model")
        self.assertEqual(app.preferred_provider_profile, "anthropic")
        self.assertIn("local metadata only", result.detail)
        self.assertEqual(status.status, "ok")
        self.assertIn("current=deepseek", status.detail)
        self.assertIn("preferred=anthropic", status.detail)
        self.assertEqual(missing.status, "error")
        self.assertEqual(app.preferred_provider_profile, "anthropic")
        self.assertEqual(gateway.commands, [])

    async def test_live_app_composer_can_decide_selected_permission(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="Write",
                    reason="README.md edit",
                    session_id="sdk-live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        app.select_object("permission:write-1")

        result = await app.execute_composer_command("/allow selected scoped")

        self.assertEqual(result.status, "ok")
        command = gateway.commands[0]
        self.assertIsInstance(command, PermissionDecisionCommand)
        self.assertEqual(command.request_id, "permission:write-1")
        self.assertEqual(command.reason, "scoped")

    async def test_live_app_composer_rejects_inactive_selected_permission(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-active",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="Write",
                    reason="active edit",
                    session_id="sdk-live",
                ),
                PermissionRequestEvent(
                    event_id="permission-other",
                    seq=4,
                    request_id="permission:write-1",
                    tool_name="Write",
                    reason="other edit",
                    session_id="other-live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        inactive_permission = next(
            detail
            for detail in app.base_state.object_details
            if detail.kind == "permission" and detail.session_id == "other-live"
        )
        self.assertTrue(app.select_object(inactive_permission.object_key))

        result = await app.execute_composer_command("/allow selected scoped")

        self.assertEqual(result.status, "error")
        self.assertEqual(gateway.commands, [])

    async def test_live_app_composer_routes_goal_commands(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        status = await app.execute_composer_command("/goal status")
        start = await app.execute_composer_command("/goal start ship RTUIR-005")
        resume = await app.execute_composer_command("/goal resume goal-1 continue")
        pause = await app.execute_composer_command("/goal pause checkpoint")
        cancel = await app.execute_composer_command("/goal cancel goal-1 stop")
        run = await app.execute_composer_command("/goal run --max 2")

        commands = tuple(
            command
            for command in gateway.commands
            if isinstance(command, GoalActionCommand)
        )
        self.assertEqual(status.command, "goal")
        self.assertEqual(start.status, "ok")
        self.assertEqual(resume.status, "ok")
        self.assertEqual(pause.status, "ok")
        self.assertEqual(cancel.status, "ok")
        self.assertEqual(run.status, "ok")
        self.assertEqual(len(commands), len(gateway.commands))
        self.assertEqual(len(commands), 6)
        self.assertEqual(commands[0].action, "status")
        self.assertEqual(commands[1].action, "start")
        self.assertEqual(commands[1].objective, "ship RTUIR-005")
        self.assertEqual(commands[2].action, "resume")
        self.assertEqual(commands[2].goal_id, "goal-1")
        self.assertEqual(commands[2].reason, "continue")
        self.assertEqual(commands[3].action, "pause")
        self.assertEqual(commands[3].reason, "checkpoint")
        self.assertEqual(commands[4].action, "cancel")
        self.assertEqual(commands[4].goal_id, "goal-1")
        self.assertEqual(commands[5].action, "run_until_idle")
        self.assertEqual(commands[5].max_continuations, 2)
        self.assertEqual(app.state.transcript, ())
        self.assertIn("goal: active", tuple(row.label for row in app.state.activity))

    async def test_live_app_composer_rejects_incomplete_goal_commands(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        no_objective = await app.execute_composer_command("/goal start")
        no_goal_id = await app.execute_composer_command("/goal resume")
        unbounded_run = await app.execute_composer_command("/goal run")
        bad_run_limit = await app.execute_composer_command("/goal run --max nope")

        self.assertEqual(no_objective.status, "error")
        self.assertEqual(no_goal_id.status, "error")
        self.assertEqual(unbounded_run.status, "error")
        self.assertEqual(bad_run_limit.status, "error")
        self.assertEqual(gateway.commands, [])

    async def test_live_app_requires_events_when_gateway_is_present(self) -> None:
        with self.assertRaises(ValueError):
            RenewedProductApp(state=build_shell_state(()), gateway=FakeCommandGateway())


VisualScenario = tuple[
    str,
    Callable[[], RenewedProductApp],
    tuple[str, ...],
    bool,
]


def _visual_shell_scenarios() -> tuple[VisualScenario, ...]:
    return (
        (
            "fake-default",
            RenewedProductApp,
            ("Demo workspace", "Raygent - streaming"),
            False,
        ),
        (
            "replay-search",
            _replay_search_visual_app,
            ("Search: replay", "Artifact:", "safe replay artifact"),
            True,
        ),
        (
            "replay-selected-artifact",
            _selected_replay_artifact_visual_app,
            ("Artifact: task_output", "safe replay artifact", "key:"),
            True,
        ),
        (
            "live-permission-palette",
            _live_permission_palette_visual_app,
            (
                "Live Raygent",
                "Permission: write_file",
                "/allow selected",
            ),
            True,
        ),
    )


def _replay_visual_events() -> tuple[object, ...]:
    long_repo = "/workspace/" + ("nested/" * 8)
    return (
        GatewayReadyEvent(
            event_id="visual-replay-gateway",
            seq=1,
            session_id="replay-visual",
            repo=long_repo,
            provider_profile="replay",
            model="transcript",
        ),
        SessionInfoEvent(
            event_id="visual-replay-session",
            seq=2,
            session_id="replay-visual",
            title="Opened replay visual fixture",
            repo=long_repo,
        ),
        UserMessageEvent(
            event_id="visual-replay-user",
            seq=3,
            message_id="visual-replay-user",
            text="Inspect this replay session for visual QA.",
            session_id="replay-visual",
            turn_id="turn-replay",
        ),
        AssistantResultEvent(
            event_id="visual-replay-assistant",
            seq=4,
            message_id="visual-replay-assistant",
            text="Replay answer with safe content.",
            session_id="replay-visual",
            turn_id="turn-replay",
        ),
        ToolFinishedEvent(
            event_id="visual-replay-tool",
            seq=5,
            tool_call_id="tool-replay-visual",
            name="read_file",
            output_summary="read safe replay artifact",
            session_id="replay-visual",
            turn_id="turn-replay",
            duration_ms=18,
        ),
        ArtifactAvailableEvent(
            event_id="visual-replay-artifact",
            seq=6,
            artifact_id="artifact-visual",
            kind="task_output",
            session_id="replay-visual",
            status="available",
            summary="safe replay artifact",
            metadata=(("turn_id", "turn-replay"), ("path_present", True)),
        ),
    )


def _live_visual_events() -> tuple[object, ...]:
    return (
        GatewayReadyEvent(
            event_id="visual-live-gateway",
            seq=1,
            session_id="sdk-live",
            repo="/workspace/live-raygent",
            provider_profile="deepseek",
            model="deepseek-v4-flash",
            capabilities=("prompt.submit", "permission.decide"),
        ),
        SessionInfoEvent(
            event_id="visual-live-session",
            seq=2,
            session_id="sdk-live",
            title="Raygent SDK Live Visual QA",
            repo="/workspace/live-raygent",
        ),
        UserMessageEvent(
            event_id="visual-live-user",
            seq=3,
            message_id="visual-live-user",
            text="Please inspect the permission flow.",
            session_id="sdk-live",
            turn_id="turn-live",
        ),
        AssistantDeltaEvent(
            event_id="visual-live-stream",
            seq=4,
            message_id="visual-live-stream",
            text="Checking write permissions",
            session_id="sdk-live",
            turn_id="turn-live",
        ),
        ToolStartedEvent(
            event_id="visual-live-tool",
            seq=5,
            tool_call_id="tool-live-write",
            name="write_file",
            input_summary="write README.md",
            session_id="sdk-live",
            turn_id="turn-live",
        ),
        PermissionRequestEvent(
            event_id="visual-live-permission",
            seq=6,
            request_id="permission:write-1",
            tool_name="write_file",
            reason="needs write permission",
            input_summary="write README.md",
            session_id="sdk-live",
            turn_id="turn-live",
        ),
    )


def _long_streaming_visual_events() -> tuple[object, ...]:
    events: list[object] = [
        GatewayReadyEvent(
            event_id="long-gateway",
            seq=1,
            session_id="long-live",
            repo="/workspace/long-raygent",
            provider_profile="deepseek",
            model="deepseek-v4-flash",
        ),
        SessionInfoEvent(
            event_id="long-session",
            seq=2,
            session_id="long-live",
            title="Long streaming Raygent session",
            repo="/workspace/long-raygent",
        ),
    ]
    seq = 3
    for index in range(18):
        turn_id = f"turn-long-{index:02d}"
        events.append(
            UserMessageEvent(
                event_id=f"long-user-{index:02d}",
                seq=seq,
                message_id=f"long-user-{index:02d}",
                text=(
                    f"Long user request {index:02d}: "
                    + ("safe visible question content " * 4)
                ),
                session_id="long-live",
                turn_id=turn_id,
            )
        )
        seq += 1
        assistant_event = (
            AssistantDeltaEvent(
                event_id=f"long-assistant-stream-{index:02d}",
                seq=seq,
                message_id=f"long-assistant-stream-{index:02d}",
                text=(
                    f"Streaming answer {index:02d}: "
                    + ("safe streamed reasoning summary " * 4)
                ),
                session_id="long-live",
                turn_id=turn_id,
            )
            if index == 17
            else AssistantResultEvent(
                event_id=f"long-assistant-{index:02d}",
                seq=seq,
                message_id=f"long-assistant-{index:02d}",
                text=(
                    f"Completed answer {index:02d}: "
                    + ("safe visible answer content " * 4)
                ),
                session_id="long-live",
                turn_id=turn_id,
            )
        )
        events.append(assistant_event)
        seq += 1
    events.append(
        ToolStartedEvent(
            event_id="long-tool-streaming",
            seq=seq,
            tool_call_id="long-tool-streaming",
            name="inspect_context",
            input_summary="bounded long transcript context",
            session_id="long-live",
            turn_id="turn-long-17",
        )
    )
    return tuple(events)


def _replay_search_visual_app() -> RenewedProductApp:
    return RenewedProductApp(
        events=_replay_visual_events(),
        mode_label="control replay session",
        search_query="replay",
    )


def _selected_replay_artifact_visual_app() -> RenewedProductApp:
    app = RenewedProductApp(
        events=_replay_visual_events(),
        mode_label="control replay session",
    )
    artifact = next(
        row for row in app.base_state.artifacts
        if row.artifact_id == "artifact-visual"
    )
    if not app.select_object(artifact.object_key):
        raise AssertionError("visual replay artifact fixture must be selectable")
    return app


def _live_permission_palette_visual_app() -> RenewedProductApp:
    app = RenewedProductApp(
        events=_live_visual_events(),
        gateway=FakeCommandGateway(),
        mode_label="live",
        preferred_provider_profile="deepseek",
    )
    if not app.select_object("permission:write-1"):
        raise AssertionError("visual live permission fixture must be selectable")
    if not app.select_overlay_group("permissions"):
        raise AssertionError("visual live permission overlay must be selectable")
    return app


def _rendered_static_text(app: RenewedProductApp) -> str:
    return "\n".join(str(widget.render()) for widget in app.query(Static))


class ProductShellTextualTests(unittest.IsolatedAsyncioTestCase):
    async def test_visual_fixture_matrix_mounts_core_frame_across_viewports(self) -> None:
        for name, app_factory, expected_text, prompt_panel_active in (
            _visual_shell_scenarios()
        ):
            for size in ((120, 36), (64, 18)):
                with self.subTest(name=name, size=size):
                    app = app_factory()

                    async with app.run_test(size=size):
                        rendered = _rendered_static_text(app)
                        terminal_frame = app.query_one("#terminal-frame")
                        prompt_panels = tuple(app.query("#prompt-panel"))
                        hooks = tuple(app.query(".overlay-hook"))
                        conversation_rows = tuple(
                            row
                            for row in app.query(SelectableRow)
                            if row.has_class("conversation-message")
                        )

                        self.assertEqual(app.query_one("#status-rule").id, "status-rule")
                        self.assertEqual(app.query_one("#conversation").id, "conversation")
                        self.assertEqual(app.query_one("#composer-dock").id, "composer-dock")
                        self.assertEqual(app.query_one("#overlay-hooks").id, "overlay-hooks")
                        self.assertEqual(app.query_one("#composer").id, "composer")
                        self.assertTrue(terminal_frame.has_class("terminal-shell"))
                        compact_expected = size[0] <= app.COMPACT_WIDTH
                        self.assertEqual(
                            terminal_frame.has_class("terminal-compact"),
                            compact_expected,
                        )
                        self.assertEqual(
                            terminal_frame.has_class("terminal-roomy"),
                            not compact_expected,
                        )
                        self.assertEqual(len(hooks), 6)
                        self.assertTrue(all(str(hook.render()).isascii() for hook in hooks))
                        self.assertTrue(conversation_rows)
                        self.assertEqual(
                            len(prompt_panels),
                            1 if prompt_panel_active else 0,
                        )
                        if prompt_panel_active:
                            self.assertTrue(
                                prompt_panels[0].has_class("prompt-panel-surface")
                            )
                        self.assertEqual(tuple(app.query("#workspace")), ())
                        self.assertEqual(tuple(app.query("#secondary-shelf")), ())
                        self.assertEqual(tuple(app.query("#sessions")), ())
                        self.assertEqual(tuple(app.query("#activity")), ())
                        self.assertEqual(tuple(app.query("#inspector")), ())
                        for forbidden in (
                            "Controls",
                            "Runtime Objects",
                            "Live Activity",
                            "Objects",
                            "Inspector",
                        ):
                            self.assertNotIn(forbidden, rendered)
                        for text in expected_text:
                            self.assertIn(text, rendered)

    async def test_long_streaming_conversation_follows_latest_across_viewports(self) -> None:
        for size in ((120, 36), (64, 18)):
            with self.subTest(size=size):
                app = RenewedProductApp(
                    events=_long_streaming_visual_events(),
                    mode_label="live",
                )

                async with app.run_test(size=size) as pilot:
                    await pilot.pause()
                    conversation = app.query_one("#conversation")
                    rows = tuple(
                        row
                        for row in app.query(SelectableRow)
                        if row.has_class("conversation-message")
                    )
                    streaming_rows = tuple(
                        row for row in rows if row.has_class("message-streaming")
                    )
                    rendered = _rendered_static_text(app)

                    self.assertTrue(app.follow_live)
                    self.assertTrue(conversation.has_class("conversation-following"))
                    self.assertFalse(conversation.has_class("conversation-paused"))
                    self.assertEqual(tuple(app.query(".conversation-jump-live")), ())
                    self.assertGreaterEqual(len(rows), 36)
                    self.assertEqual(len(streaming_rows), 1)
                    self.assertIn("Streaming answer 17", str(streaming_rows[0].render()))
                    self.assertIn("Completed answer 00", str(rows[1].render()))
                    self.assertIn("Streaming answer 17", rendered)
                    self.assertIn("Agent loop | 1 step", rendered)
                    self.assertIn("Tool progress | tool: inspect_context", rendered)
                    self.assertEqual(tuple(app.query("#activity")), ())
                    self.assertEqual(tuple(app.query("#sessions")), ())
                    self.assertEqual(tuple(app.query("#inspector")), ())
                    max_scroll_y = getattr(conversation, "max_scroll_y", 0)
                    if max_scroll_y:
                        self.assertEqual(conversation.scroll_y, max_scroll_y)

    async def test_turn_flow_renders_permission_wait_under_assistant_answer(self) -> None:
        app = RenewedProductApp(events=_live_visual_events(), mode_label="live")

        async with app.run_test(size=(120, 36)):
            rendered = _rendered_static_text(app)
            [trail] = tuple(app.query(".turn-flow"))

            self.assertIsInstance(trail, SelectableRow)
            self.assertTrue(trail.has_class("turn-trail"))
            self.assertTrue(trail.has_class("turn-flow-waiting"))
            self.assertIn("Permission waiting", str(trail.render()))
            self.assertIn("Permission waiting | 2 steps", rendered)
            self.assertIn("Tool progress | tool: write_file", rendered)
            self.assertIn("Permission decision | permission: write_file", rendered)
            self.assertEqual(tuple(app.query("#activity")), ())
            self.assertEqual(tuple(app.query("#inspector")), ())

    async def test_paused_follow_live_shows_jump_affordance_and_resumes(self) -> None:
        app = RenewedProductApp(
            events=_long_streaming_visual_events(),
            mode_label="live",
        )

        async with app.run_test(size=(64, 18)) as pilot:
            self.assertTrue(app.pause_live_follow())
            await pilot.pause()

            conversation = app.query_one("#conversation")
            jump = app.query_one(".conversation-jump-live", SelectableRow)

            self.assertFalse(app.follow_live)
            self.assertTrue(conversation.has_class("conversation-paused"))
            self.assertFalse(conversation.has_class("conversation-following"))
            self.assertEqual(jump.action_command, "/jump-live")
            self.assertIn("Jump to live", str(jump.render()))

            clicked = await pilot.click(jump)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertTrue(app.follow_live)
            self.assertEqual(tuple(app.query(".conversation-jump-live")), ())
            self.assertTrue(
                app.query_one("#conversation").has_class("conversation-following")
            )

    async def test_live_jump_to_live_command_is_local_ui_state(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=_long_streaming_visual_events(),
            gateway=gateway,
            mode_label="live",
            search_query="Streaming",
        )
        app.pause_live_follow()

        result = await app.execute_composer_command("/jump-live")

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.command, "jump-live")
        self.assertTrue(app.follow_live)
        self.assertEqual(app.search_query, "Streaming")
        self.assertEqual(gateway.commands, [])

    async def test_renewed_product_app_mounts_headlessly(self) -> None:
        app = RenewedProductApp()

        async with app.run_test():
            self.assertEqual(RenewedProductApp.CSS, raygent_product_css())
            self.assertEqual(app.query_one("#status-rule").id, "status-rule")
            self.assertEqual(app.query_one("#terminal-frame").id, "terminal-frame")
            self.assertEqual(app.query_one("#conversation").id, "conversation")
            self.assertEqual(app.query_one("#composer").id, "composer")
            self.assertEqual(tuple(app.query("#workspace")), ())
            self.assertEqual(tuple(app.query("#secondary-shelf")), ())
            self.assertEqual(tuple(app.query("#prompt-panel")), ())
            self.assertEqual(tuple(app.query("#sessions")), ())
            self.assertEqual(tuple(app.query("#activity")), ())
            self.assertEqual(tuple(app.query("#inspector")), ())
            rendered = "\n".join(str(widget.render()) for widget in app.query(Static))
            self.assertNotIn("Controls", rendered)
            self.assertNotIn("Runtime Objects", rendered)
            self.assertNotIn("Live Activity", rendered)
            self.assertNotIn("Objects", rendered)

    async def test_product_shell_has_no_header_footer_or_app_hotkey_bindings(self) -> None:
        app = RenewedProductApp()

        async with app.run_test():
            self.assertNotIn("BINDINGS", RenewedProductApp.__dict__)
            self.assertEqual(tuple(app.query(Header)), ())
            self.assertEqual(tuple(app.query(Footer)), ())

    async def test_composer_focused_letter_keys_stay_text_not_app_actions(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=_live_visual_events(),
            gateway=gateway,
            mode_label="live",
        )
        selected_key = app.base_state.transcript[0].object_key
        self.assertTrue(app.select_object(selected_key))

        async with app.run_test() as pilot:
            composer = app.query_one("#composer", TextArea)
            composer.focus()
            selected_before = app.state.selected_object_id

            await pilot.press("q")
            await pilot.press("x")
            await pilot.press("enter")
            await pilot.press("y")
            await pilot.pause()

            self.assertTrue(app.is_running)
            self.assertEqual(composer.text, "qx\ny")
            self.assertEqual(gateway.commands, [])
            self.assertEqual(app.active_overlay_group, None)
            self.assertEqual(app.state.selected_object_id, selected_before)

    async def test_multiline_composer_buttons_submit_and_clear_prompt_locally(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=_live_visual_events(),
            gateway=gateway,
            mode_label="live",
        )

        async with app.run_test() as pilot:
            composer = app.query_one("#composer", TextArea)
            submit = app.query_one("#composer-submit", Button)
            clear = app.query_one("#composer-clear", Button)

            composer.load_text("ship this\nwith details")
            await pilot.click(submit)
            await pilot.pause()

            self.assertEqual(composer.text, "")
            self.assertEqual(len(gateway.commands), 1)
            self.assertIsInstance(gateway.commands[0], SubmitPromptCommand)
            self.assertEqual(
                gateway.commands[0].prompt,
                "ship this\nwith details",
            )

            composer = app.query_one("#composer", TextArea)
            clear = app.query_one("#composer-clear", Button)
            composer.load_text("/search artifact\nnot submitted yet")
            await pilot.click(clear)
            await pilot.pause()

            self.assertEqual(composer.text, "")
            self.assertEqual(len(gateway.commands), 1)

    async def test_command_completion_rows_seed_composer_without_execution(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=_live_visual_events(),
            gateway=gateway,
            mode_label="live",
        )

        async with app.run_test() as pilot:
            composer = app.query_one("#composer", TextArea)

            composer.load_text("ordinary prose")
            await pilot.pause()
            self.assertTrue(
                app.query_one("#command-completions").has_class(
                    "command-completions-hidden"
                )
            )
            self.assertEqual(tuple(app.query(".command-completion")), ())

            composer.load_text("/mo")
            await pilot.pause()

            completion_panel = app.query_one("#command-completions")
            completion_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("command-completion")
            )
            model_row = next(row for row in completion_rows if "/model" in str(row.render()))

            clicked = await pilot.click(model_row)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(completion_panel.id, "command-completions")
            self.assertFalse(
                app.query_one("#command-completions").has_class(
                    "command-completions-hidden"
                )
            )
            self.assertEqual(app.query_one("#composer", TextArea).text, "/model ")
            self.assertEqual(gateway.commands, [])

    async def test_terminal_shell_uses_fallback_layout_classes(self) -> None:
        app = RenewedProductApp()

        async with app.run_test(size=(120, 36)):
            terminal_frame = app.query_one("#terminal-frame")
            hooks = tuple(app.query(".overlay-hook"))
            hook_text = tuple(str(hook.render()) for hook in hooks)

            self.assertTrue(terminal_frame.has_class("terminal-shell"))
            self.assertTrue(terminal_frame.has_class("terminal-roomy"))
            self.assertEqual(tuple(app.query("#workspace")), ())
            self.assertEqual(tuple(app.query("#secondary-shelf")), ())
            self.assertEqual(app.FALLBACKS, RAYGENT_DARK_THEME.fallbacks)
            self.assertTrue(all(text.isascii() for text in hook_text))
            self.assertTrue(
                all(
                    len(text) <= app.FALLBACKS.overlay_label_max
                    for text in hook_text
                )
            )

    async def test_compact_terminal_keeps_overlay_rows_focusable_and_bounded(self) -> None:
        app = RenewedProductApp()
        self.assertTrue(app.select_overlay_group("model"))

        async with app.run_test(size=(64, 18)):
            terminal_frame = app.query_one("#terminal-frame")
            prompt_panel = app.query_one("#prompt-panel")
            hooks = tuple(app.query(".overlay-hook"))
            decision_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            rendered = _rendered_static_text(app)

            self.assertTrue(terminal_frame.has_class("terminal-compact"))
            self.assertFalse(terminal_frame.has_class("terminal-roomy"))
            self.assertTrue(prompt_panel.has_class("prompt-panel-surface"))
            self.assertEqual(tuple(app.query("#workspace")), ())
            self.assertEqual(tuple(app.query("#secondary-shelf")), ())
            self.assertEqual(len(hooks), 6)
            self.assertTrue(all(isinstance(hook, SelectableRow) for hook in hooks))
            self.assertTrue(all(hook.can_focus for hook in hooks))
            self.assertTrue(decision_rows)
            self.assertTrue(all(row.can_focus for row in decision_rows))
            self.assertTrue(
                all(
                    str(row.action_command or "").startswith("/model ")
                    for row in decision_rows
                )
            )
            self.assertEqual(tuple(app.query("#sessions")), ())
            self.assertEqual(tuple(app.query("#activity")), ())
            self.assertEqual(tuple(app.query("#inspector")), ())
            for forbidden in (
                "Controls",
                "Runtime Objects",
                "Live Activity",
                "Objects",
                "Inspector",
            ):
                self.assertNotIn(forbidden, rendered)

    async def test_resize_updates_terminal_density_without_recompose(self) -> None:
        app = RenewedProductApp()

        async with app.run_test(size=(120, 36)) as pilot:
            terminal_frame = app.query_one("#terminal-frame")
            composer = app.query_one("#composer", TextArea)
            composer.load_text("draft prompt")

            self.assertTrue(terminal_frame.has_class("terminal-roomy"))
            self.assertFalse(terminal_frame.has_class("terminal-compact"))

            await pilot.resize_terminal(64, 18)
            await pilot.pause()

            self.assertIs(app.query_one("#composer", TextArea), composer)
            self.assertEqual(composer.text, "draft prompt")
            self.assertTrue(terminal_frame.has_class("terminal-compact"))
            self.assertFalse(terminal_frame.has_class("terminal-roomy"))

            await pilot.resize_terminal(120, 36)
            await pilot.pause()

            self.assertIs(app.query_one("#composer", TextArea), composer)
            self.assertEqual(composer.text, "draft prompt")
            self.assertTrue(terminal_frame.has_class("terminal-roomy"))
            self.assertFalse(terminal_frame.has_class("terminal-compact"))

    async def test_conversation_role_rhythm_uses_selectable_status_rows(self) -> None:
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="user",
                    seq=1,
                    message_id="user-message",
                    text="ship the shell",
                    session_id="session-1",
                ),
                AssistantDeltaEvent(
                    event_id="assistant-delta",
                    seq=2,
                    message_id="assistant-streaming",
                    text="checking the workspace",
                    session_id="session-1",
                ),
                AssistantResultEvent(
                    event_id="assistant-complete",
                    seq=3,
                    message_id="assistant-complete",
                    text="done",
                    session_id="session-1",
                    status="complete",
                ),
                AssistantResultEvent(
                    event_id="assistant-failed",
                    seq=4,
                    message_id="assistant-failed",
                    text="failed safely",
                    session_id="session-1",
                    status="failed",
                ),
                AssistantResultEvent(
                    event_id="assistant-cancelled",
                    seq=5,
                    message_id="assistant-cancelled",
                    text="cancelled safely",
                    session_id="session-1",
                    status="cancelled",
                ),
            )
        )

        async with app.run_test():
            rows = tuple(
                row
                for row in app.query(SelectableRow)
                if row.has_class("conversation-message")
            )
            rendered = "\n".join(str(row.render()) for row in rows)

            self.assertEqual(len(rows), 5)
            self.assertTrue(rows[0].has_class("message-user"))
            self.assertTrue(rows[0].has_class("message-user-preview"))
            self.assertTrue(rows[1].has_class("message-streaming"))
            self.assertTrue(rows[1].has_class("message-response-box"))
            self.assertTrue(rows[2].has_class("message-complete"))
            self.assertTrue(rows[3].has_class("message-failed"))
            self.assertTrue(rows[3].has_class("message-interrupted"))
            self.assertTrue(rows[4].has_class("message-cancelled"))
            self.assertTrue(rows[4].has_class("message-interrupted"))
            self.assertIn("You", rendered)
            self.assertIn("Raygent - streaming", rendered)
            self.assertIn("Raygent - failed", rendered)
            self.assertIn("Raygent - cancelled", rendered)

    async def test_streaming_transcript_renders_rich_turn_flow(self) -> None:
        prompt = "\n".join(
            (
                "Investigate the runtime output.",
                "Focus on the transcript.",
                "Keep the tool output bounded.",
                "Avoid raw artifacts.",
                "Keep details public.",
                "Prefer safe summaries.",
                "Do not leak paths.",
                "Report a concise result.",
            )
        )
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="user-preview",
                    seq=1,
                    message_id="user-preview",
                    text=prompt,
                    session_id="session-1",
                    turn_id="turn-rich",
                ),
                AssistantDeltaEvent(
                    event_id="assistant-stream",
                    seq=2,
                    message_id="assistant-stream",
                    text="checking the transcript table",
                    session_id="session-1",
                    turn_id="turn-rich",
                ),
                KernelEventObservedEvent(
                    event_id="kernel-reasoning",
                    seq=3,
                    kernel_event_id="kernel-reasoning",
                    session_id="session-1",
                    event_type="agent.iteration",
                    source="observability",
                    summary="planned safe transcript inspection",
                    turn_id="turn-rich",
                ),
                ToolStartedEvent(
                    event_id="tool-start",
                    seq=4,
                    tool_call_id="tool-rich",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-rich",
                    input_summary="README.md " + ("very long input summary " * 10),
                ),
                ToolFinishedEvent(
                    event_id="tool-finish",
                    seq=5,
                    tool_call_id="tool-rich",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-rich",
                    output_summary="read 20 safe summary lines",
                    duration_ms=240,
                ),
                AssistantResultEvent(
                    event_id="assistant-done",
                    seq=6,
                    message_id="assistant-done",
                    text="done",
                    session_id="session-1",
                    turn_id="turn-rich",
                ),
            )
        )

        async with app.run_test(size=(100, 32)):
            user_row = next(
                row for row in app.query(SelectableRow)
                if row.has_class("message-user-preview")
            )
            response_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("message-response-box")
            )
            trail = app.query_one(".turn-flow", SelectableRow)
            rendered = "\n".join(
                str(row.render()) for row in (*response_rows, trail)
            )

            self.assertIn("You - prompt preview", str(user_row.render()))
            self.assertIn("... (+5 more lines)", str(user_row.render()))
            self.assertTrue(response_rows)
            self.assertTrue(
                all(row.has_class("message-response-box") for row in response_rows)
            )
            self.assertTrue(trail.has_class("turn-flow-tool"))
            self.assertTrue(trail.has_class("turn-flow-reasoning"))
            self.assertIn("Reasoning preview", rendered)
            self.assertIn("planned safe transcript inspection", rendered)
            self.assertIn("Tool progress | tool: read_file | README.md", rendered)
            self.assertIn("chars clipped", rendered)
            self.assertIn("read 20 safe summary lines in 240ms", rendered)
            self.assertIn("Turn boundary | complete", rendered)

    async def test_cancelled_response_renders_interrupted_turn_marker(self) -> None:
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="user-cancel",
                    seq=1,
                    message_id="user-cancel",
                    text="stop the current turn",
                    session_id="session-1",
                    turn_id="turn-cancel",
                ),
                ToolFinishedEvent(
                    event_id="tool-cancel",
                    seq=2,
                    tool_call_id="tool-cancel",
                    name="write_file",
                    session_id="session-1",
                    turn_id="turn-cancel",
                    status="cancelled",
                    output_summary="cancelled before writing",
                ),
                AssistantResultEvent(
                    event_id="assistant-cancel",
                    seq=3,
                    message_id="assistant-cancel",
                    text="cancelled safely",
                    session_id="session-1",
                    turn_id="turn-cancel",
                    status="cancelled",
                ),
            )
        )

        async with app.run_test(size=(100, 28)):
            response = next(
                row for row in app.query(SelectableRow)
                if row.has_class("message-response-box")
            )
            trail = app.query_one(".turn-flow", SelectableRow)
            rendered = f"{response.render()}\n{trail.render()}"

            self.assertTrue(response.has_class("message-interrupted"))
            self.assertTrue(trail.has_class("turn-flow-interrupted"))
            self.assertIn("Turn boundary | interrupted", rendered)
            self.assertIn("Tool progress | tool: write_file", rendered)

    async def test_assistant_messages_render_collapsed_turn_trails(self) -> None:
        app = RenewedProductApp(
            events=(
                UserMessageEvent(
                    event_id="user",
                    seq=1,
                    message_id="user-message",
                    text="ship the shell",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                AssistantDeltaEvent(
                    event_id="assistant-stream",
                    seq=2,
                    message_id="assistant-stream",
                    text="checking",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                ToolStartedEvent(
                    event_id="tool-start",
                    seq=3,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    input_summary="README.md",
                ),
                ToolFinishedEvent(
                    event_id="tool-finish",
                    seq=4,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    output_summary="read 20 lines",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-unscoped",
                    seq=5,
                    artifact_id="artifact-1",
                    kind="summary",
                    session_id="session-1",
                    summary="unscoped artifact",
                ),
                AssistantResultEvent(
                    event_id="assistant-done",
                    seq=6,
                    message_id="assistant-done",
                    text="done",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
            )
        )

        async with app.run_test() as pilot:
            trails = tuple(app.query(".turn-trail"))
            selectable_trails = tuple(
                row for row in app.query(SelectableRow) if row.has_class("turn-trail")
            )
            rendered = "\n".join(str(row.render()) for row in trails)

            self.assertEqual(len(trails), 1)
            self.assertEqual(len(selectable_trails), 1)
            self.assertEqual(
                selectable_trails[0].selection_object_id,
                app.state.turn_trails[0].object_key,
            )
            self.assertIn("2 steps", rendered)
            self.assertIn("tool: read_file", rendered)
            self.assertNotIn("unscoped artifact", rendered)
            self.assertEqual(tuple(app.query("#activity")), ())

            selected = app.select_object(selectable_trails[0].selection_object_id)
            await pilot.pause()

            self.assertTrue(selected)
            self.assertEqual(
                app.state.selected_object_id,
                app.state.turn_trails[0].object_key,
            )
            self.assertEqual(app.state.inspector_title, "Turn Trail: turn-1")
            self.assertTrue(
                next(
                    row
                    for row in app.query(SelectableRow)
                    if row.has_class("turn-trail")
                ).has_class("selected")
            )

    async def test_empty_conversation_states_use_specific_copy_and_classes(self) -> None:
        app = RenewedProductApp(events=(), mode_label="empty")

        async with app.run_test() as pilot:
            ready = app.query_one(".conversation-empty", Static)
            self.assertTrue(ready.has_class("empty-ready"))
            self.assertIn("Start from the composer", str(ready.render()))

            app.set_search_query("missing")
            await pilot.pause()

            search_empty = app.query_one(".conversation-empty", Static)
            self.assertTrue(search_empty.has_class("empty-search"))
            self.assertIn("No conversation messages match", str(search_empty.render()))

    async def test_composer_dock_keeps_input_and_overlay_hooks(self) -> None:
        app = RenewedProductApp()

        async with app.run_test():
            self.assertEqual(app.query_one("#composer-dock").id, "composer-dock")
            self.assertEqual(app.query_one("#composer-context").id, "composer-context")
            self.assertEqual(app.query_one("#overlay-hooks").id, "overlay-hooks")
            composer = app.query_one("#composer", TextArea)
            actions = tuple(app.query("#composer-actions Button"))
            hooks = tuple(app.query(".overlay-hook"))
            hook_classes = {
                class_name
                for hook in hooks
                for class_name in hook.classes
            }

            self.assertEqual(
                composer.placeholder,
                "raygent> Replay command or /search <query>",
            )
            self.assertEqual(
                tuple(button.id for button in actions),
                ("composer-submit", "composer-clear"),
            )
            self.assertIn("Replay", str(app.query_one("#composer-context").render()))
            self.assertEqual(len(hooks), 6)
            self.assertTrue(all(isinstance(hook, SelectableRow) for hook in hooks))
            self.assertEqual(
                tuple(hook.overlay_group for hook in hooks),
                (
                    "model",
                    "session",
                    "search",
                    "artifacts",
                    "permissions",
                    "selected",
                ),
            )
            self.assertTrue(
                {
                    "overlay-model",
                    "overlay-session",
                    "overlay-search",
                    "overlay-artifacts",
                    "overlay-permissions",
                    "overlay-selected",
                }.issubset(hook_classes)
            )

    async def test_long_terminal_labels_are_compacted_without_hiding_messages(self) -> None:
        long_model = "model-" + ("deepseek-" * 16)
        long_repo = "/workspace/" + ("deep/path/" * 12)
        long_message_id = "message-" + ("selected-" * 12)
        long_body = "body-" + ("safe visible content " * 10)
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-long",
                    seq=1,
                    session_id="session-long",
                    repo=long_repo,
                    provider_profile="deepseek",
                    model=long_model,
                ),
                SessionInfoEvent(
                    event_id="session-long",
                    seq=2,
                    session_id="session-long",
                    title="Raygent session " + ("with long title " * 8),
                    repo=long_repo,
                    provider_profile="deepseek",
                    model=long_model,
                ),
                UserMessageEvent(
                    event_id="user-long",
                    seq=3,
                    message_id=long_message_id,
                    text=long_body,
                    session_id="session-long",
                    turn_id="turn-long",
                ),
                ToolStartedEvent(
                    event_id="tool-long",
                    seq=4,
                    tool_call_id="tool-long",
                    name="read_file_" + ("longtool_" * 15),
                    session_id="session-long",
                    turn_id="turn-long",
                    input_summary="input " + ("summary " * 20),
                ),
                AssistantResultEvent(
                    event_id="assistant-long",
                    seq=5,
                    message_id="assistant-long",
                    text="answer",
                    session_id="session-long",
                    turn_id="turn-long",
                ),
            ),
            preferred_provider_profile="anthropic",
        )
        message_key = app.base_state.transcript[0].object_key
        self.assertTrue(app.select_object(message_key))
        self.assertTrue(app.select_overlay_group("model"))

        async with app.run_test():
            status = str(app.query_one("#status-rule").render())
            context = str(app.query_one("#composer-context").render())
            conversation_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("conversation-message")
            )
            decision_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            trail = app.query_one(".turn-trail", SelectableRow)

            self.assertIn("...", status)
            self.assertIn("...", context)
            self.assertNotIn(long_model, status)
            self.assertNotIn(long_message_id, context)
            self.assertIn(long_body, str(conversation_rows[0].render()))
            self.assertIn("...", str(trail.render()))
            self.assertTrue(any("..." in str(row.render()) for row in decision_rows))
            self.assertTrue(
                all(
                    row.has_class("decision-choice")
                    for row in decision_rows
                )
            )

    async def test_overlay_hooks_open_palette_without_clearing_context(self) -> None:
        app = RenewedProductApp(search_query="artifact")
        artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
        self.assertIsNotNone(artifact_detail)
        self.assertTrue(app.select_object("artifact-001"))

        async with app.run_test() as pilot:
            hook = next(
                row for row in app.query(".overlay-hook")
                if row.has_class("overlay-artifacts")
            )
            clicked = await pilot.click(hook)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(app.active_overlay_group, "artifacts")
            self.assertEqual(app.search_query, "artifact")
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)
            active_hook = next(
                row for row in app.query(".overlay-hook")
                if row.has_class("overlay-artifacts")
            )
            self.assertTrue(active_hook.has_class("overlay-hook-selected"))
            rendered = "\n".join(str(widget.render()) for widget in app.query(Static))
            self.assertIn("Artifacts panel", rendered)
            self.assertIn("/artifacts", rendered)
            self.assertIn("/export selected", rendered)
            palette_rows = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("palette-command")
            )
            self.assertTrue(palette_rows)
            self.assertTrue(
                any(
                    isinstance(row, SelectableRow)
                    and row.action_command == "/export selected"
                    for row in palette_rows
                )
            )

            clicked_again = await pilot.click(
                next(
                    row for row in app.query(".overlay-hook")
                    if row.has_class("overlay-artifacts")
                )
            )
            await pilot.pause()

            self.assertTrue(clicked_again)
            self.assertIsNone(app.active_overlay_group)
            self.assertEqual(app.search_query, "artifact")
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)

    async def test_prompt_panel_has_context_identity_and_close_row(self) -> None:
        app = RenewedProductApp(search_query="artifact")
        artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
        self.assertIsNotNone(artifact_detail)
        self.assertTrue(app.select_object("artifact-001"))
        self.assertTrue(app.select_overlay_group("artifacts"))

        async with app.run_test() as pilot:
            panel = app.query_one("#prompt-panel")
            title = app.query_one(".prompt-panel-title", Static)
            close = app.query_one(".prompt-panel-close", SelectableRow)

            self.assertTrue(panel.has_class("prompt-panel-transient"))
            self.assertTrue(panel.has_class("prompt-panel-overlay"))
            self.assertTrue(panel.has_class("prompt-panel-artifacts"))
            self.assertIn("Artifacts panel", str(title.render()))
            self.assertEqual(close.action_command, "/panel close")

            clicked = await pilot.click(close)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertIsNone(app.active_overlay_group)
            self.assertEqual(app.search_query, "")
            self.assertIsNone(app.state.selected_object_id)
            self.assertEqual(tuple(app.query("#prompt-panel")), ())

    async def test_prompt_panel_search_and_permission_contexts_are_distinct(self) -> None:
        search_app = RenewedProductApp(search_query="artifact")

        async with search_app.run_test():
            search_panel = search_app.query_one("#prompt-panel")
            search_title = search_app.query_one(".prompt-panel-title", Static)

            self.assertTrue(search_panel.has_class("prompt-panel-search"))
            self.assertIn("Search panel: artifact", str(search_title.render()))

        permission_app = RenewedProductApp(
            events=_live_visual_events(),
            gateway=FakeCommandGateway(),
            mode_label="live",
        )
        self.assertTrue(permission_app.select_object("permission:write-1"))

        async with permission_app.run_test():
            permission_panel = permission_app.query_one("#prompt-panel")
            permission_title = permission_app.query_one(".prompt-panel-title", Static)
            decision_rows = tuple(
                row
                for row in permission_app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            rendered_choices = "\n".join(str(row.render()) for row in decision_rows)

            self.assertTrue(permission_panel.has_class("prompt-panel-permission"))
            self.assertTrue(permission_panel.has_class("prompt-panel-detail"))
            self.assertTrue(permission_panel.has_class("decision-panel-permission"))
            self.assertIn("Permission: write_file", str(permission_title.render()))
            self.assertIn("/allow selected", rendered_choices)
            self.assertIn("/deny selected", rendered_choices)

    async def test_prompt_panel_permission_actions_are_inert_without_live_runner(self) -> None:
        app = RenewedProductApp(events=_live_visual_events())
        self.assertTrue(app.select_object("permission:write-1"))

        async with app.run_test():
            action_rows = tuple(
                row
                for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            rendered_actions = "\n".join(str(row.render()) for row in action_rows)

            self.assertIn("attached live session", _rendered_static_text(app))
            self.assertNotIn("/allow selected", rendered_actions)
            self.assertNotIn("/deny selected", rendered_actions)
            self.assertIn("Allow Selected", rendered_actions)
            self.assertTrue(
                all(
                    row.action_command is None
                    for row in action_rows
                )
            )
            self.assertTrue(
                all(
                    row.has_class("disabled")
                    for row in action_rows
                )
            )

    async def test_panel_close_command_is_local_in_live_shell(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=_live_visual_events(),
            gateway=gateway,
            mode_label="live",
            search_query="write",
        )
        self.assertTrue(app.select_object("permission:write-1"))
        self.assertTrue(app.select_overlay_group("permissions"))

        async with app.run_test() as pilot:
            result = await app.execute_composer_command("/panel close")
            await pilot.pause()

            self.assertEqual(result.command, "panel.close")
            self.assertEqual(result.status, "ok")
            self.assertEqual(result.detail, "prompt panel closed")
            self.assertIsNone(app.active_overlay_group)
            self.assertEqual(app.search_query, "")
            self.assertIsNone(app.state.selected_object_id)
            self.assertEqual(gateway.commands, [])
            self.assertEqual(tuple(app.query("#prompt-panel")), ())

    def test_command_palette_rows_group_safe_commands(self) -> None:
        state = select_shell_object(build_shell_state(default_fake_events()), "artifact-001")

        artifact_rows = command_palette_rows(state, "artifacts")
        search_rows = command_palette_rows(state, "search", search_query="artifact")

        self.assertTrue(all(isinstance(row, CommandPaletteRow) for row in artifact_rows))
        self.assertIn(
            ("Artifacts", "/artifacts", True),
            tuple((row.label, row.command, row.enabled) for row in artifact_rows),
        )
        self.assertIn(
            ("Export Selected Artifact", "/export selected", True),
            tuple((row.label, row.command, row.enabled) for row in artifact_rows),
        )
        self.assertIn(
            ("Show Matches", "/matches", True),
            tuple((row.label, row.command, row.enabled) for row in search_rows),
        )
        self.assertEqual(command_palette_rows(state, "missing"), ())

    def test_model_overlay_palette_lists_provider_metadata(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                ),
            )
        )

        rows = command_palette_rows(
            state,
            "model",
            preferred_provider_profile="openai",
        )
        profile_rows = model_provider_profile_rows(
            state,
            preferred_provider_profile="openai",
        )

        self.assertTrue(all(isinstance(row, CommandPaletteRow) for row in rows))
        self.assertTrue(
            all(isinstance(row, ModelProviderProfileRow) for row in profile_rows)
        )
        self.assertEqual(
            tuple(row.label for row in rows),
            (
                "Current Model",
                "Custom provider",
                "DeepSeek",
                "OpenAI",
                "Anthropic",
            ),
        )
        self.assertEqual(rows[0].command, "")
        self.assertFalse(rows[0].enabled)
        openai = next(row for row in rows if row.label == "OpenAI")
        deepseek = next(row for row in rows if row.label == "DeepSeek")
        self.assertEqual(openai.command, "/model openai")
        self.assertTrue(openai.selected)
        self.assertIn("local preference", openai.detail)
        self.assertIn("current session profile", deepseek.detail)
        self.assertIn("DEEPSEEK_API_KEY", deepseek.detail)

    def test_overlay_palettes_expose_bounded_direct_operation_rows(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                ArtifactAvailableEvent(
                    event_id="artifact-live",
                    seq=3,
                    artifact_id="artifact-1",
                    kind="summary",
                    session_id="sdk-live",
                    status="available",
                    summary="safe artifact summary",
                ),
                PermissionRequestEvent(
                    event_id="permission-live",
                    seq=4,
                    request_id="permission:write-1",
                    tool_name="write_file",
                    reason="needs write",
                    session_id="sdk-live",
                ),
            )
        )

        session_rows = command_palette_rows(state, "session")
        artifact_rows = command_palette_rows(state, "artifacts")
        inert_permission_rows = command_palette_rows(state, "permissions")
        permission_rows = command_palette_rows(
            state,
            "permissions",
            allow_live_permission_commands=True,
        )
        artifact = state.artifacts[0]
        live_session = state.sessions[0]

        self.assertIn(
            (
                f"Select {live_session.title}",
                f"/select {live_session.object_key}",
                True,
            ),
            tuple((row.label, row.command, row.selected) for row in session_rows),
        )
        self.assertIn(
            (
                f"Select {artifact.kind}: {artifact.artifact_id}",
                f"/select {artifact.object_key}",
            ),
            tuple((row.label, row.command) for row in artifact_rows),
        )
        self.assertIn(
            ("Allow permission:write-1", "/allow permission:write-1"),
            tuple((row.label, row.command) for row in permission_rows),
        )
        self.assertIn(
            ("Deny permission:write-1", "/deny permission:write-1"),
            tuple((row.label, row.command) for row in permission_rows),
        )
        self.assertNotIn(
            "/allow permission:write-1",
            tuple(row.command for row in inert_permission_rows),
        )

    def test_search_overlay_palette_exposes_current_safe_matches(self) -> None:
        result = search_shell_state(build_shell_state(default_fake_events()), "artifact")

        rows = command_palette_rows(
            result.state,
            "search",
            search_query=result.query,
            search_matches=result.matches,
        )
        artifact_match = next(
            match for match in result.matches if match.kind == "artifact"
        )

        self.assertIn(
            (artifact_match.title, f"/select {artifact_match.object_key}"),
            tuple((row.label, row.command) for row in rows),
        )
        self.assertTrue(all(row.command != "" for row in rows if row.enabled))

    async def test_disabled_palette_rows_are_inert(self) -> None:
        app = RenewedProductApp(search_query="artifact")
        artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
        self.assertIsNotNone(artifact_detail)
        self.assertTrue(app.select_object("artifact-001"))
        self.assertTrue(app.select_overlay_group("permissions"))

        async with app.run_test() as pilot:
            disabled = next(
                row for row in app.query(SelectableRow)
                if row.has_class("palette-command")
            )
            self.assertIsNone(disabled.action_command)
            self.assertEqual(disabled.selection_object_id, "")

            clicked = await pilot.click(disabled)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(app.active_overlay_group, "permissions")
            self.assertEqual(app.search_query, "artifact")
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)

    async def test_model_overlay_palette_sets_local_preference_only(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                    capabilities=("prompt.submit",),
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        self.assertTrue(app.select_overlay_group("model"))

        async with app.run_test() as pilot:
            openai = next(
                row
                for row in app.query(SelectableRow)
                if (
                    row.has_class("decision-choice")
                    and row.action_command == "/model openai"
                )
            )
            self.assertIsNotNone(openai.action_command)
            result = await app.execute_composer_command(openai.action_command or "")
            await pilot.pause()

            self.assertEqual(result.status, "ok")
            self.assertEqual(app.preferred_provider_profile, "openai")
            self.assertEqual(gateway.commands, [])
            context = app.query_one("#composer-context", Static)
            self.assertIn("preferred provider: OpenAI", str(context.render()))

    async def test_model_overlay_renders_decision_panel_surface(self) -> None:
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                ),
            ),
            preferred_provider_profile="openai",
        )
        self.assertTrue(app.select_overlay_group("model"))
        panel_model = model_decision_panel(
            app.state,
            preferred_provider_profile="openai",
        )

        async with app.run_test():
            prompt_panel = app.query_one("#prompt-panel")
            title = app.query_one(".prompt-panel-title", Static)
            choices = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )

            self.assertIsInstance(panel_model, DecisionPanel)
            self.assertTrue(prompt_panel.has_class("decision-panel-surface"))
            self.assertTrue(prompt_panel.has_class("decision-panel-model"))
            self.assertTrue(prompt_panel.has_class("decision-panel-setup"))
            self.assertIn("Model picker", str(title.render()))
            self.assertTrue(
                all(
                    isinstance(choice, DecisionPanelChoice)
                    for choice in panel_model.choices
                )
            )
            self.assertIn("/model openai", tuple(row.action_command for row in choices))
            self.assertIn("local TUI preference", _rendered_static_text(app))

    async def test_selected_approval_renders_inert_decision_panel(self) -> None:
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                ),
                ApprovalRequestEvent(
                    event_id="approval-request",
                    seq=2,
                    request_id="approval:continue",
                    title="Continue run?",
                    reason="expensive model warning",
                    session_id="sdk-live",
                    choices=(
                        DecisionChoice("approve", "Approve", "primary"),
                        DecisionChoice("reject", "Reject", "danger"),
                    ),
                ),
            )
        )
        self.assertTrue(app.select_object("approval:continue"))
        panel = decision_panel_for_context(app.state)

        async with app.run_test() as pilot:
            prompt_panel = app.query_one("#prompt-panel")
            choices = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            clicked = await pilot.click(choices[0])
            await pilot.pause()

            self.assertIsInstance(panel, DecisionPanel)
            self.assertFalse(clicked)
            self.assertTrue(prompt_panel.has_class("decision-panel-approval"))
            self.assertTrue(prompt_panel.has_class("decision-panel-clarify"))
            self.assertTrue(choices)
            self.assertTrue(all(row.action_command is None for row in choices))
            self.assertIn("unavailable", str(choices[0].render()))
            self.assertIn("Decision execution is staged", _rendered_static_text(app))

    async def test_staged_slash_command_renders_non_executing_decision_panel(self) -> None:
        app = RenewedProductApp()
        app.composer_text = "/new"
        panel = staged_slash_decision_panel(app.composer_text)

        async with app.run_test():
            prompt_panel = app.query_one("#prompt-panel")
            choices = tuple(
                row for row in app.query(SelectableRow)
                if row.has_class("decision-choice")
            )
            composer = app.query_one("#composer", TextArea)

            self.assertIsInstance(panel, DecisionPanel)
            self.assertTrue(prompt_panel.has_class("decision-panel-slash-confirm"))
            self.assertTrue(prompt_panel.has_class("decision-panel-clarify"))
            self.assertEqual(composer.text, "/new")
            self.assertIn("/commands", tuple(row.action_command for row in choices))
            self.assertIn("unavailable", str(choices[-1].render()))

    async def test_search_overlay_palette_selects_current_match(self) -> None:
        app = RenewedProductApp(search_query="artifact")
        self.assertTrue(app.select_overlay_group("search"))

        async with app.run_test() as pilot:
            artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
            self.assertIsNotNone(artifact_detail)
            assert artifact_detail is not None
            row = next(
                item
                for item in app.query(SelectableRow)
                if (
                    item.has_class("palette-command")
                    and item.action_command == f"/select {artifact_detail.object_key}"
                )
            )

            result = await app.execute_composer_command(row.action_command or "")
            await pilot.pause()

            self.assertEqual(result.status, "ok")
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)
            self.assertEqual(app.search_query, "artifact")

    async def test_live_composer_context_tracks_search_selection_and_permission(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                    input_summary="write README.md",
                ),
            ),
            gateway=gateway,
            mode_label="live",
            search_query="write",
        )
        self.assertTrue(app.select_object("permission:write-1"))

        async with app.run_test():
            context = app.query_one("#composer-context", Static)
            context_text = str(context.render())
            composer = app.query_one("#composer", TextArea)
            active_hooks = tuple(
                hook
                for hook in app.query(".overlay-hook")
                if hook.has_class("overlay-hook-active")
            )
            active_classes = {
                class_name
                for hook in active_hooks
                for class_name in hook.classes
            }

            self.assertEqual(
                composer.placeholder,
                "raygent> Message Raygent or type / for commands",
            )
            self.assertTrue(context.has_class("composer-live"))
            self.assertTrue(context.has_class("composer-permission-waiting"))
            self.assertTrue(context.has_class("composer-search-active"))
            self.assertTrue(context.has_class("composer-selected"))
            self.assertIn("Live Raygent", context_text)
            self.assertIn("1 permission waiting", context_text)
            self.assertIn("search: write", context_text)
            self.assertIn("selected permission: permission:write-1", context_text)
            self.assertIn("overlay-search", active_classes)
            self.assertIn("overlay-permissions", active_classes)
            self.assertIn("overlay-selected", active_classes)

    async def test_permission_overlay_palette_executes_existing_command_path(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                    input_summary="write README.md",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        self.assertTrue(app.select_object("permission:write-1"))
        self.assertTrue(app.select_overlay_group("permissions"))

        async with app.run_test() as pilot:
            allow = next(
                row for row in app.query(SelectableRow)
                if (
                    row.has_class("decision-choice")
                    and row.action_command == "/allow selected"
                )
            )
            result = await app.execute_composer_command(allow.action_command or "")
            await pilot.pause()

            self.assertEqual(result.status, "ok")
            self.assertIsInstance(gateway.commands[0], PermissionDecisionCommand)
            self.assertEqual(gateway.commands[0].request_id, "permission:write-1")
            self.assertEqual(gateway.commands[0].decision, "allow")

    async def test_permission_overlay_palette_exposes_direct_live_decision_rows(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write-1",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                    input_summary="write README.md",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )
        self.assertTrue(app.select_overlay_group("permissions"))

        async with app.run_test() as pilot:
            allow = next(
                row
                for row in app.query(SelectableRow)
                if (
                    row.has_class("palette-command")
                    and row.action_command == "/allow permission:write-1"
                )
            )
            result = await app.execute_composer_command(allow.action_command or "")
            await pilot.pause()

            self.assertEqual(result.status, "ok")
            self.assertIsInstance(gateway.commands[0], PermissionDecisionCommand)
            self.assertEqual(gateway.commands[0].request_id, "permission:write-1")
            self.assertEqual(gateway.commands[0].decision, "allow")

    async def test_renewed_product_app_selects_object_and_refreshes_inspector(self) -> None:
        app = RenewedProductApp()

        async with app.run_test() as pilot:
            self.assertTrue(app.select_object("demo-session"))
            await pilot.pause()
            self.assertEqual(app.state.inspector_title, "Session: Renewed Raygent session")

            selected = app.select_object("artifact-001")
            await pilot.pause()

            artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
            self.assertIsNotNone(artifact_detail)
            self.assertTrue(selected)
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)
            self.assertEqual(app.state.inspector_title, "Artifact: summary")
            summary_widgets = tuple(app.query(".inspector-summary"))
            summary_text = "\n".join(
                str(widget.render()) for widget in summary_widgets
            )
            self.assertIn(f"key: {artifact_detail.object_key}", summary_text)
            rows = tuple(app.query(SelectableRow))
            selected_rows = tuple(row for row in rows if row.has_class("selected"))
            self.assertTrue(
                any(
                    row.selection_object_id == artifact_detail.object_key
                    for row in selected_rows
                )
            )

    async def test_renewed_product_app_clicks_selectable_rows(self) -> None:
        app = RenewedProductApp()

        async with app.run_test() as pilot:
            message_detail = object_detail_for_id(app.base_state, "msg-user-001")
            self.assertIsNotNone(message_detail)
            rows = tuple(app.query(SelectableRow))
            target = next(
                row
                for row in rows
                if row.selection_object_id == message_detail.object_key
            )
            clicked = await pilot.click(target)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(app.state.selected_object_id, message_detail.object_key)
            self.assertEqual(app.state.inspector_title, "Message: user")
            self.assertIn("Review this project", app.state.inspector_lines)

    async def test_renewed_product_app_selects_runtime_objects_from_search(self) -> None:
        app = RenewedProductApp(
            events=(
                RuntimeObjectEvent(
                    event_id="runtime-task",
                    seq=1,
                    object_kind="task",
                    object_id="task-1",
                    session_id="session-1",
                    state="running",
                    label="Collect evidence",
                    detail="working",
                ),
            )
        )

        async with app.run_test() as pilot:
            task_detail = object_detail_for_id(app.base_state, "task-1")
            self.assertIsNotNone(task_detail)
            result = app.set_search_query("Collect evidence")
            await pilot.pause()

            self.assertEqual(result.query, "Collect evidence")
            rows = tuple(
                row for row in app.query(SelectableRow) if row.has_class("search-match")
            )
            target = next(
                row
                for row in rows
                if row.selection_object_id == task_detail.object_key
            )
            clicked = await pilot.click(target)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(app.state.selected_object_id, task_detail.object_key)
            self.assertEqual(app.state.inspector_title, "Task: task-1")
            rendered = "\n".join(str(widget.render()) for widget in app.query(Static))
            self.assertIn("Task: task-1", rendered)
            self.assertEqual(
                tuple(row for row in app.query(SelectableRow) if row.has_class("search-match")),
                (),
            )

    async def test_renewed_product_app_updates_search_filter(self) -> None:
        app = RenewedProductApp()

        async with app.run_test() as pilot:
            artifact_detail = object_detail_for_id(app.base_state, "artifact-001")
            self.assertIsNotNone(artifact_detail)
            result = app.set_search_query("artifact")
            await pilot.pause()

            self.assertEqual(result.query, "artifact")
            self.assertEqual(tuple(row.label for row in app.state.activity), ("artifact: summary",))
            self.assertEqual(app.state.transcript, ())
            match_rows = tuple(
                row for row in app.query(SelectableRow) if row.has_class("search-match")
            )
            target = next(
                row
                for row in match_rows
                if row.selection_object_id == artifact_detail.object_key
            )
            clicked = await pilot.click(target)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertEqual(app.state.selected_object_id, artifact_detail.object_key)

            app.set_search_query("")
            await pilot.pause()

            self.assertEqual(
                tuple(row for row in app.query(SelectableRow) if row.has_class("search-match")),
                (),
            )
            self.assertGreater(len(app.state.transcript), 0)

    async def test_live_product_app_refreshes_headlessly(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(events=(), gateway=gateway, mode_label="live")

        async with app.run_test() as pilot:
            result = await app.execute_composer_command("/refresh")
            await pilot.pause()

            self.assertEqual(result.status, "ok")
            self.assertIsInstance(gateway.commands[0], RefreshLiveCommand)
            self.assertEqual(app.state.status, "refreshed")

    async def test_selected_prompt_panel_actions_remain_clickable(self) -> None:
        gateway = FakeCommandGateway()
        app = RenewedProductApp(
            events=(
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    capabilities=("prompt.submit", "turn.abort"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
            ),
            gateway=gateway,
            mode_label="live",
        )

        async with app.run_test() as pilot:
            self.assertTrue(app.select_object(app.base_state.sessions[0].object_key))
            await pilot.pause()

            action_rows = tuple(
                row
                for row in app.query(SelectableRow)
                if row.has_class("context-action")
            )
            refresh = next(row for row in action_rows if row.action_command == "/refresh")
            clicked = await pilot.click(refresh)
            await pilot.pause()

            self.assertTrue(clicked)
            self.assertIsInstance(gateway.commands[0], RefreshLiveCommand)


if __name__ == "__main__":
    unittest.main()
