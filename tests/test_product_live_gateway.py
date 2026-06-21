from __future__ import annotations

import asyncio
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TaskOrWorkerSummary,
    TimelineEvent,
)
from raygent_tui.adapters.sdk import (
    RuntimeIdentityDescriptorRecord,
    RuntimeHandleSnapshot,
    RuntimeIdentitySnapshotSummary,
)
from raygent_tui.product import (
    AbortTurnCommand,
    ApprovalDecisionCommand,
    GoalActionCommand,
    PermissionDecisionCommand,
    ProductLiveGateway,
    RefreshLiveCommand,
    SubmitPromptCommand,
    TaskOutputInspectCommand,
    TranscriptSearchCommand,
    build_shell_state,
    event_to_dict,
    kernel_event_to_product_event,
    live_snapshot_to_events,
    object_detail_for_id,
    runtime_identity_snapshot_to_events,
    transcript_events,
)


@dataclass(frozen=True)
class FakeSnapshot:
    session_id: str = "sdk-session"
    label: str = "Raygent SDK: demo-model"
    state: str = "ready"
    status: str = "ready - 2 events"
    repo: str = "/repo"
    provider_profile: str = "deepseek"
    model: str = "deepseek-v4-flash"
    session: OperatorSession = OperatorSession(
        summary=SessionSummary(
            id="sdk-session",
            source="live",
            label="Raygent SDK",
            cwd="/repo",
        ),
        timeline=(
            TimelineEvent(
                id="msg-user",
                kind="message.user",
                title="User",
                detail="Inspect this project",
            ),
            TimelineEvent(
                id="msg-assistant",
                kind="message.assistant",
                title="Assistant",
                detail="I inspected the project.",
            ),
            TimelineEvent(
                id="runtime-1",
                kind="runtime_event",
                title="SDK",
                detail="provider heartbeat",
            ),
        ),
        decisions=(
            DecisionSummary(
                id="perm-1",
                prompt="Allow Write?",
                state="pending",
                kind="permission",
                reason="Write requires approval",
                tool_name="Write",
                affected_scope="README.md",
            ),
        ),
    )
    inspector: str = "Provider: deepseek | Model: deepseek-v4-flash"
    runtime_snapshot: RuntimeHandleSnapshot | None = None
    runtime_identity_snapshot: RuntimeIdentitySnapshotSummary | None = None


class FakeLiveController:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.aborted = False
        self.snapshot_states: list[str] = []
        self.kernel_events: list[object] = []

    def snapshot(self, *, state: str) -> FakeSnapshot:
        self.snapshot_states.append(state)
        return FakeSnapshot(state=state, status=f"{state} - fake status")

    async def run_turn(self, prompt: str) -> FakeSnapshot:
        self.prompts.append(prompt)
        return FakeSnapshot(state="ready", status="ready after prompt")

    def request_abort(self) -> None:
        self.aborted = True

    def drain_kernel_events(self) -> tuple[object, ...]:
        events = tuple(self.kernel_events)
        self.kernel_events.clear()
        return events


class EmptyRunningSnapshotController(FakeLiveController):
    def snapshot(self, *, state: str) -> FakeSnapshot:
        self.snapshot_states.append(state)
        return FakeSnapshot(
            state=state,
            status=f"{state} - fake status",
            session=OperatorSession(
                summary=SessionSummary(
                    id="sdk-session",
                    source="live",
                    label="Raygent SDK",
                    cwd="/repo",
                ),
                timeline=(),
            ),
        )


class FailingLiveController(FakeLiveController):
    async def run_turn(self, prompt: str) -> FakeSnapshot:
        raise RuntimeError(f"failed prompt: {prompt}")


class SlowLiveController(FakeLiveController):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def run_turn(self, prompt: str) -> FakeSnapshot:
        self.prompts.append(prompt)
        self.started.set()
        await self.release.wait()
        return FakeSnapshot(state="ready", status="ready after slow prompt")


@dataclass
class FakePermissionAsk:
    summary: DecisionSummary
    request: object = object()


class PermissionQueueController(FakeLiveController):
    session_id = "sdk-session"

    def __init__(self) -> None:
        super().__init__()
        self.ask = FakePermissionAsk(
            summary=DecisionSummary(
                id="permission:write-1",
                prompt="Allow Write?",
                state="pending",
                kind="permission",
                reason="Write needs approval",
                tool_name="Write",
                affected_scope="README.md",
                choices=("allow", "deny", "allow once"),
            )
        )
        self._returned = False
        self.resolved: list[object] = []

    def next_permission_ask_nowait(self) -> FakePermissionAsk | None:
        if self._returned:
            return None
        self._returned = True
        return self.ask

    def resolve_permission_ask(
        self,
        ask: FakePermissionAsk,
        decision: object,
    ) -> None:
        self.resolved.append(decision)


class RecoveringPermissionQueueController(PermissionQueueController):
    def __init__(self) -> None:
        super().__init__()
        self.fail_next_resolution = True

    def resolve_permission_ask(
        self,
        ask: FakePermissionAsk,
        decision: object,
    ) -> None:
        if self.fail_next_resolution:
            self.fail_next_resolution = False
            raise RuntimeError("resolver unavailable")
        super().resolve_permission_ask(ask, decision)


@dataclass(frozen=True)
class FakeGoalSpec:
    objective: str


@dataclass(frozen=True)
class FakeGoalState:
    goal_id: str
    session_id: str
    status: str
    spec: FakeGoalSpec
    turn_count: int = 0
    tokens_used: int = 0
    token_budget: int | None = None
    blocked_turn_count: int = 0
    time_used_s: float = 0.0
    last_reason: str | None = None
    artifacts: tuple[object, ...] = ()
    pending_task_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FakeGoalEvent:
    goal_id: str
    session_id: str
    type: str = "goal_created"
    status: str = "active"
    sequence: int = 1
    data: dict[str, object] | None = None


class FakeGoalStore:
    def __init__(self) -> None:
        self.states: list[FakeGoalState] = []
        self.events: list[FakeGoalEvent] = []

    def get_active_for_session(self, session_id: str) -> FakeGoalState | None:
        return next(
            (
                state
                for state in self.states
                if state.session_id == session_id and state.status == "active"
            ),
            None,
        )

    def list_for_session(self, session_id: str) -> tuple[FakeGoalState, ...]:
        return tuple(state for state in self.states if state.session_id == session_id)

    def list_events(self, goal_id: str | None = None) -> tuple[FakeGoalEvent, ...]:
        if goal_id is None:
            return tuple(self.events)
        return tuple(event for event in self.events if event.goal_id == goal_id)


class FakeGoalRuntime:
    def __init__(self) -> None:
        self.store = FakeGoalStore()
        self.started: list[str] = []
        self.max_continuations: int | None = None

    def start(self, objective: str, *, goal_id: str | None = None) -> FakeGoalState:
        self.started.append(objective)
        state = FakeGoalState(
            goal_id=goal_id or "goal-1",
            session_id="sdk-session",
            status="active",
            spec=FakeGoalSpec(objective),
            turn_count=1,
            tokens_used=42,
        )
        self.store.states.append(state)
        self.store.events.append(
            FakeGoalEvent(
                goal_id=state.goal_id,
                session_id=state.session_id,
                data={
                    "turn_count": state.turn_count,
                    "tokens_used": state.tokens_used,
                    "prompt": "raw objective must stay out",
                    "access_token": "hidden-access-token",
                },
            )
        )
        return state

    async def run_until_idle(
        self,
        *,
        max_continuations: int | None = None,
    ) -> object:
        self.max_continuations = max_continuations
        state = self.store.get_active_for_session("sdk-session")
        return SimpleNamespace(
            state=state,
            stop_reason="max_continuations_reached",
        )


class FakeGoalController(FakeLiveController):
    session_id = "sdk-session"

    def __init__(self, runtime: FakeGoalRuntime) -> None:
        super().__init__()
        self.goal_runtime = runtime
        self.has_goal_runtime = True


class TranscriptSearchController(FakeLiveController):
    session_id = "sdk-session"

    def __init__(self) -> None:
        super().__init__()
        self.transcript_store = object()
        self.transcript_scope = SimpleNamespace(
            session_id="sdk-session",
            runtime_session_id="runtime-1",
        )
        self.attached = SimpleNamespace(
            handles=SimpleNamespace(
                transcript_store=self.transcript_store,
                transcript_scope=self.transcript_scope,
            )
        )


class FakeTaskOutputStore:
    def __init__(self) -> None:
        self.reads: list[tuple[str, int]] = []

    async def read_tail(self, task_id: str, *, max_bytes: int) -> object:
        self.reads.append((task_id, max_bytes))
        return SimpleNamespace(
            task_id=task_id,
            content=b"bounded task output",
            start_offset=0,
            bytes_read=19,
            bytes_total=19,
            next_offset=19,
            truncated_before=False,
            truncated_after=False,
        )


class TaskOutputController(FakeLiveController):
    session_id = "sdk-session"

    def __init__(self) -> None:
        super().__init__()
        self.task_output_store = FakeTaskOutputStore()
        self.attached = SimpleNamespace(
            handles=SimpleNamespace(task_output_store=self.task_output_store)
        )


class ProductLiveGatewayTests(unittest.IsolatedAsyncioTestCase):
    def test_live_snapshot_maps_runtime_facts_to_product_events(self) -> None:
        events = live_snapshot_to_events(FakeSnapshot(), seq_start=10)
        payloads = tuple(event_to_dict(event) for event in events)

        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertEqual(payloads[0]["seq"], 10)
        self.assertEqual(payloads[0]["provider_profile"], "deepseek")
        self.assertEqual(payloads[1]["type"], "session.info")
        self.assertEqual(payloads[1]["metadata"]["index_source"], "live.sdk")
        self.assertEqual(payloads[1]["metadata"]["status"], "ready - 2 events")
        self.assertEqual(payloads[1]["metadata"]["decision_count"], 1)
        self.assertEqual(payloads[2]["type"], "status.notice")
        self.assertEqual(
            tuple(event.type for event in transcript_events(events)),
            ("message.user", "assistant.result"),
        )
        self.assertIn("permission.request", tuple(payload["type"] for payload in payloads))
        self.assertIn("gateway.log", tuple(payload["type"] for payload in payloads))

    def test_live_task_summaries_keep_same_display_id_per_session(self) -> None:
        first = FakeSnapshot(
            session_id="live-one",
            session=OperatorSession(
                summary=SessionSummary(id="live-one", source="live"),
                tasks=(
                    TaskOrWorkerSummary(
                        id="task-1",
                        label="first task",
                        state="running",
                        kind="task",
                    ),
                ),
            ),
        )
        second = FakeSnapshot(
            session_id="live-two",
            session=OperatorSession(
                summary=SessionSummary(id="live-two", source="live"),
                tasks=(
                    TaskOrWorkerSummary(
                        id="task-1",
                        label="second task",
                        state="pending",
                        kind="task",
                    ),
                ),
            ),
        )

        state = build_shell_state(
            (
                *live_snapshot_to_events(first, seq_start=1),
                *live_snapshot_to_events(second, seq_start=50),
            )
        )

        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in state.tasks),
            ("live-one", "live-two"),
        )
        self.assertNotEqual(state.tasks[0].object_key, state.tasks[1].object_key)
        self.assertIsNone(object_detail_for_id(state, "task-1"))

    def test_live_snapshot_includes_runtime_handle_capabilities_and_metadata(self) -> None:
        events = live_snapshot_to_events(
            FakeSnapshot(
                runtime_snapshot=RuntimeHandleSnapshot(
                    session_id="sdk-session",
                    cwd="/repo",
                    output_dir="/repo/.raygent/tasks",
                    transcript_path="/repo/.raygent/transcripts/sdk-session.jsonl",
                    has_handles=True,
                    has_task_store=True,
                    has_task_output_store=True,
                    has_transcript_store=True,
                    has_transcript_scope=True,
                    has_observability=True,
                    has_abort_event=True,
                    has_goal_runtime=True,
                    task_count=3,
                    is_closed=False,
                    tool_profile="project",
                    context_profile="project",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    factory_mode="RaygentFactory",
                )
            ),
            seq_start=20,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        ready = payloads[0]
        session = payloads[1]

        self.assertIn("runtime.handle", ready["capabilities"])
        self.assertIn("runtime.handle.task_output", ready["capabilities"])
        self.assertIn("runtime.handle.transcript", ready["capabilities"])
        self.assertIn("runtime.handle.goal_runtime", ready["capabilities"])
        self.assertEqual(session["metadata"]["runtime_handles"], True)
        self.assertEqual(session["metadata"]["runtime_task_count"], 3)
        self.assertEqual(
            session["metadata"]["runtime_transcript_path"],
            "/repo/.raygent/transcripts/sdk-session.jsonl",
        )
        rendered = repr(session["metadata"])
        self.assertNotIn("TaskOutputStore", rendered)
        self.assertNotIn("TranscriptStore", rendered)
        self.assertNotIn("KernelEventBus", rendered)

    def test_live_snapshot_includes_runtime_identity_capabilities_and_metadata(
        self,
    ) -> None:
        events = live_snapshot_to_events(
            FakeSnapshot(
                runtime_identity_snapshot=RuntimeIdentitySnapshotSummary(
                    available=True,
                    session_id="sdk-session",
                    descriptor_count=3,
                    descriptor_kinds=("session", "task"),
                    schema_version=7,
                    truncated=True,
                    warning_count=1,
                    warning_keys=("tasks_truncated",),
                    reference_ids=("session:sdk-session", "task:task-1"),
                )
            ),
            seq_start=30,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        ready = payloads[0]
        session = payloads[1]

        self.assertIn("runtime.identity", ready["capabilities"])
        self.assertIn("runtime.identity.snapshot", ready["capabilities"])
        self.assertEqual(session["metadata"]["runtime_identity"], True)
        self.assertEqual(session["metadata"]["runtime_identity_descriptor_count"], 3)
        self.assertEqual(
            session["metadata"]["runtime_identity_descriptor_kinds"],
            "session,task",
        )
        self.assertEqual(
            session["metadata"]["runtime_identity_reference_ids"],
            "session:sdk-session,task:task-1",
        )
        self.assertTrue(session["metadata"]["runtime_identity_truncated"])
        rendered = repr(session["metadata"])
        self.assertNotIn("/tmp", rendered)
        self.assertNotIn("FakeRuntimeDescriptor", rendered)

    def test_runtime_identity_descriptor_records_map_to_existing_product_rows(
        self,
    ) -> None:
        identity = RuntimeIdentitySnapshotSummary(
            available=True,
            session_id="sdk-session",
            descriptor_count=6,
            descriptor_kinds=("artifact", "event", "goal", "session", "task"),
            records=(
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="session",
                    kind="session",
                    object_id="sdk-session",
                    session_id="sdk-session",
                    metadata=(("cwd_path_present", True),),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="task",
                    kind="task",
                    object_id="task-1",
                    session_id="sdk-session",
                    lifecycle_category="running",
                    native_status="pending",
                    agent_id="agent-1",
                    metadata=(
                        ("task_type", "tool"),
                        ("tool_use_id", "tool-1"),
                        ("summary", "raw transcript"),
                    ),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="goal",
                    kind="goal",
                    object_id="goal-1",
                    session_id="sdk-session",
                    native_status="active",
                    metadata=(("turn_count", 2), ("tokens_used", 40)),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="task_output",
                    kind="task_output",
                    object_id="output-1",
                    session_id="sdk-session",
                    lifecycle_category="unknown",
                    metadata=(
                        ("runtime_provenance_task_id", "task-1"),
                        ("task_id", "output-1"),
                        ("store_kind", "bounded_read"),
                    ),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="event",
                    kind="event",
                    object_id="event-1",
                    session_id="sdk-session",
                    metadata=(("event_type", "tool.finished"), ("sequence", 5)),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="transcript_entry",
                    kind="transcript_entry",
                    object_id="entry-1",
                    session_id="sdk-session",
                    metadata=(("entry_type", "message"), ("source_path_present", True)),
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="task",
                    kind="task",
                    object_id="/tmp/raw/path",
                    session_id="sdk-session",
                    metadata=(("task_type", "tool"),),
                ),
            ),
        )
        events = runtime_identity_snapshot_to_events(
            FakeSnapshot(runtime_identity_snapshot=identity),
            seq_start=100,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        state = build_shell_state(events)

        self.assertEqual(
            tuple(payload["type"] for payload in payloads),
            (
                "session.info",
                "runtime.object",
                "goal.status",
                "artifact.available",
                "kernel.event",
                "gateway.log",
            ),
        )
        self.assertIn("task-1", tuple(row.task_id for row in state.tasks))
        task_row = next(row for row in state.tasks if row.task_id == "task-1")
        self.assertIn(("runtime_descriptor_type", "task"), task_row.metadata)
        task_detail = object_detail_for_id(state, task_row.object_key)
        self.assertIsNotNone(task_detail)
        task_rendered = "\n".join(task_detail.lines)
        self.assertIn("runtime descriptor: task (task:task-1)", task_rendered)
        self.assertIn("runtime lifecycle: pending (running)", task_rendered)
        self.assertIn("runtime provenance: tool_use=tool-1", task_rendered)
        self.assertNotIn("runtime_descriptor_type:", task_rendered)
        self.assertEqual(state.goals[0].goal_id, "goal-1")
        self.assertEqual(state.artifacts[0].kind, "task_output")
        self.assertEqual(state.artifacts[0].owner_id, "task-1")
        self.assertIn(
            "kernel: tool.finished",
            tuple(row.label for row in state.activity),
        )
        rendered = repr(payloads)
        self.assertNotIn("/tmp", rendered)
        self.assertNotIn("raw transcript", rendered)

    def test_runtime_identity_recovery_records_map_to_session_info(self) -> None:
        identity = RuntimeIdentitySnapshotSummary(
            available=True,
            records=(
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="recovery",
                    kind="recovery",
                    object_id="sdk-session:runtime-recovery",
                    session_id="sdk-session",
                    lifecycle_category="recoverable",
                    native_status="adopted",
                    metadata=(
                        ("transcript_path_present", True),
                        ("warning_count", 2),
                        ("restored_route_count", 3),
                        ("task_output_status_count", 4),
                        ("improvement_chain_status", "complete"),
                        ("transcript_path", "/tmp/raw/transcript.jsonl"),
                    ),
                ),
            ),
        )

        events = runtime_identity_snapshot_to_events(
            FakeSnapshot(runtime_identity_snapshot=identity),
            seq_start=150,
        )
        [payload] = tuple(event_to_dict(event) for event in events)
        state = build_shell_state(events)
        [continuity] = state.session_continuity
        rendered = "\n".join(object_detail_for_id(state, "sdk-session").lines)

        self.assertEqual(payload["type"], "session.info")
        self.assertEqual(payload["session_id"], "sdk-session")
        self.assertEqual(payload["title"], "Runtime Recovery: sdk-session")
        self.assertIn(("runtime_descriptor_type", "recovery"), events[0].metadata)
        self.assertIn(("runtime_ref_kind", "recovery"), events[0].metadata)
        self.assertIn(("restored_route_count", 3), events[0].metadata)
        self.assertNotIn("/tmp/raw", repr(payload))
        self.assertTrue(continuity.recovery_present)
        self.assertEqual(continuity.restored_route_count, 3)
        self.assertIn(
            "runtime recovery: transcript=present, warnings=2, routes=3, "
            "task_outputs=4, improvement=complete",
            rendered,
        )

    def test_runtime_identity_task_records_keep_product_keys_session_scoped(
        self,
    ) -> None:
        identity = RuntimeIdentitySnapshotSummary(
            available=True,
            records=(
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="task",
                    kind="task",
                    object_id="task-1",
                    session_id="first-session",
                    lifecycle_category="running",
                ),
                RuntimeIdentityDescriptorRecord(
                    descriptor_type="task",
                    kind="task",
                    object_id="task-1",
                    session_id="second-session",
                    lifecycle_category="running",
                ),
            ),
        )

        state = build_shell_state(
            runtime_identity_snapshot_to_events(
                FakeSnapshot(runtime_identity_snapshot=identity),
                seq_start=160,
            )
        )

        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in state.tasks),
            ("first-session", "second-session"),
        )
        self.assertNotEqual(state.tasks[0].object_key, state.tasks[1].object_key)

    def test_kernel_event_maps_to_safe_activity_and_detail(self) -> None:
        event = kernel_event_to_product_event(
            SimpleNamespace(
                id="evt-1",
                type="tool.call.completed",
                sequence=7,
                created_at=10.5,
                source="tool",
                session_id="sdk-session",
                runtime_session_id="runtime-1",
                agent_id="agent-1",
                parent_agent_id="parent-1",
                turn_id="turn-1",
                iteration=2,
                span_id="span-1",
                parent_span_id="root-span",
                content_policy="metadata_only",
                version=1,
                data={
                    "duration_ms": 42,
                    "status": "ok",
                    "message": "raw model content",
                    "tool_input": "raw tool input",
                    "output": "raw tool output",
                    "access_token": "hidden-token",
                    "details": {"nested": "not scalar"},
                },
            ),
            seq=40,
        )
        payload = event_to_dict(event)
        state = build_shell_state((event,))
        rendered = repr(payload)

        self.assertEqual(payload["type"], "kernel.event")
        self.assertEqual(payload["kernel_event_id"], "evt-1")
        self.assertEqual(payload["event_type"], "tool.call.completed")
        self.assertEqual(payload["metadata"]["duration_ms"], 42)
        self.assertEqual(payload["metadata"]["status"], "ok")
        self.assertEqual(payload["metadata"]["parent_agent_id"], "parent-1")
        self.assertNotIn("tool_input", payload["metadata"])
        self.assertNotIn("output", payload["metadata"])
        self.assertNotIn("access_token", payload["metadata"])
        self.assertNotIn("message", payload["metadata"])
        self.assertNotIn("raw tool input", rendered)
        self.assertNotIn("raw tool output", rendered)
        self.assertNotIn("raw model content", rendered)
        self.assertNotIn("hidden-token", rendered)
        self.assertIn(
            "kernel: tool.call.completed",
            tuple(row.label for row in state.activity),
        )
        detail = object_detail_for_id(state, "evt-1")
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertIn("source: tool", detail.lines)
        self.assertIn("duration_ms: 42", detail.lines)

    def test_kernel_event_non_metadata_policy_drops_data_mapping(self) -> None:
        event = kernel_event_to_product_event(
            SimpleNamespace(
                id="evt-raw",
                type="model.raw",
                sequence=1,
                created_at=1.0,
                source="model",
                content_policy="raw",
                data={"status": "ok"},
            ),
            seq=1,
        )
        payload = event_to_dict(event)

        self.assertEqual(payload["metadata"]["content_policy"], "raw")
        self.assertNotIn("status", payload["metadata"])

    def test_kernel_event_error_type_maps_error_tone(self) -> None:
        event = kernel_event_to_product_event(
            SimpleNamespace(
                id="evt-err",
                type="query.turn.failed",
                sequence=1,
                created_at=1.0,
                source="query",
                data={},
            ),
            seq=1,
        )
        state = build_shell_state((event,))

        self.assertEqual(event.severity, "error")
        self.assertEqual(state.activity[0].tone, "error")

    def test_refresh_drains_live_kernel_events_before_idle_status(self) -> None:
        controller = FakeLiveController()
        controller.kernel_events.append(
            SimpleNamespace(
                id="evt-live",
                type="turn.iteration.completed",
                source="query",
                sequence=3,
                content_policy="metadata_only",
                data={"duration_ms": 25, "message": "raw model text"},
            )
        )
        gateway = ProductLiveGateway(controller)

        first = gateway.refresh_events(seq_start=70)
        second = gateway.refresh_events(seq_start=80)
        shell_state = build_shell_state(first)

        self.assertEqual(tuple(event.type for event in first), ("kernel.event",))
        self.assertEqual(first[0].event_id, "live-kernel-070")
        self.assertEqual(first[0].session_id, "sdk-session")
        self.assertEqual(dict(first[0].metadata)["duration_ms"], 25)
        self.assertNotIn("message", dict(first[0].metadata))
        self.assertIn(
            "kernel: turn.iteration.completed",
            tuple(row.label for row in shell_state.activity),
        )
        self.assertEqual(second[0].type, "status.notice")
        self.assertIn("idle", second[0].title.lower())

    async def test_refresh_includes_kernel_events_while_turn_runs(self) -> None:
        controller = SlowLiveController()
        gateway = ProductLiveGateway(controller)

        await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-slow", prompt="hello"),
            seq_start=1,
        )
        await controller.started.wait()
        controller.kernel_events.append(
            SimpleNamespace(id="evt-running", type="tool.started", source="tool")
        )
        running = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-running", session_id="sdk-session"),
            seq_start=20,
        )

        self.assertIn("kernel.event", tuple(event.type for event in running))
        self.assertEqual(controller.kernel_events, [])

        controller.release.set()
        await asyncio.sleep(0)
        await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-cleanup", session_id="sdk-session"),
            seq_start=40,
        )

    async def test_submit_prompt_starts_nonblocking_turn(self) -> None:
        controller = FakeLiveController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-1", prompt="hello"),
            seq_start=1,
        )
        await asyncio.sleep(0)

        self.assertEqual(events[0].type, "gateway.ready")
        self.assertEqual(events[2].type, "status.notice")
        self.assertEqual(events[2].detail, "running")
        self.assertEqual(
            tuple(event.type for event in transcript_events(events)),
            ("message.user", "assistant.result", "message.user"),
        )
        self.assertEqual(controller.prompts, ["hello"])

        refreshed = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-1", session_id="sdk-session"),
            seq_start=10,
        )

        self.assertEqual(refreshed[0].type, "gateway.ready")
        self.assertEqual(refreshed[2].type, "status.notice")
        self.assertIn("ready", refreshed[2].title)
        self.assertEqual(
            tuple(event.type for event in transcript_events(refreshed)),
            (),
        )

    async def test_submit_prompt_surfaces_user_message_when_running_snapshot_is_empty(self) -> None:
        controller = EmptyRunningSnapshotController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-1", prompt="hello"),
            seq_start=1,
        )

        self.assertEqual(
            tuple(event.type for event in transcript_events(events)),
            ("message.user",),
        )

    async def test_refresh_reports_running_until_turn_completes(self) -> None:
        controller = SlowLiveController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-slow", prompt="hello"),
            seq_start=1,
        )
        await controller.started.wait()

        self.assertEqual(controller.prompts, ["hello"])
        self.assertEqual(events[2].detail, "running")

        running = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-running", session_id="sdk-session"),
            seq_start=20,
        )
        self.assertEqual(running[2].detail, "running")
        self.assertEqual(transcript_events(running), ())

        running_again = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-running-again", session_id="sdk-session"),
            seq_start=25,
        )
        self.assertEqual(running_again[2].detail, "running")
        self.assertEqual(transcript_events(running_again), ())

        controller.release.set()
        await asyncio.sleep(0)
        complete = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-complete", session_id="sdk-session"),
            seq_start=30,
        )

        self.assertEqual(complete[0].type, "gateway.ready")
        self.assertIn("ready", complete[2].title)
        self.assertEqual(
            tuple(event.type for event in transcript_events(complete)),
            (),
        )

    async def test_concurrent_submit_is_rejected_while_turn_runs(self) -> None:
        controller = SlowLiveController()
        gateway = ProductLiveGateway(controller)

        await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-slow", prompt="hello"),
            seq_start=1,
        )
        await controller.started.wait()
        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-second", prompt="second"),
            seq_start=10,
        )

        self.assertEqual(controller.prompts, ["hello"])
        self.assertEqual(events[2].title, "Live turn already running")
        self.assertIn("Refresh or abort", events[-1].message)

        controller.release.set()
        await asyncio.sleep(0)
        await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-cleanup", session_id="sdk-session"),
            seq_start=20,
        )

    async def test_submit_waits_for_refresh_before_discarding_completed_result(self) -> None:
        controller = SlowLiveController()
        gateway = ProductLiveGateway(controller)

        await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-slow", prompt="hello"),
            seq_start=1,
        )
        await controller.started.wait()
        controller.release.set()
        await asyncio.sleep(0)
        events = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-second", prompt="second"),
            seq_start=10,
        )

        self.assertEqual(controller.prompts, ["hello"])
        self.assertEqual(events[2].title, "Live turn result pending")
        self.assertIn("Refresh before", events[-1].message)

        await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-cleanup", session_id="sdk-session"),
            seq_start=20,
        )

    async def test_abort_delegates_to_controller_request_abort(self) -> None:
        controller = FakeLiveController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            AbortTurnCommand(command_id="cmd-2", session_id="sdk-session"),
            seq_start=20,
        )

        self.assertTrue(controller.aborted)
        self.assertEqual(controller.snapshot_states[-1], "aborted")
        self.assertEqual(events[0].seq, 20)

    async def test_controller_errors_become_status_events_on_refresh(self) -> None:
        gateway = ProductLiveGateway(FailingLiveController())

        submitted = await gateway.handle_command(
            SubmitPromptCommand(command_id="cmd-err", prompt="hello"),
            seq_start=30,
        )
        await asyncio.sleep(0)
        events = await gateway.handle_command(
            RefreshLiveCommand(command_id="refresh-err", session_id="sdk-session"),
            seq_start=40,
        )

        self.assertEqual(submitted[2].detail, "running")
        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].seq, 40)
        self.assertEqual(events[0].severity, "error")
        self.assertIn("live.refresh", events[0].detail)

    def test_refresh_registers_queued_permission_ask_with_choices(self) -> None:
        controller = PermissionQueueController()
        gateway = ProductLiveGateway(controller)

        events = gateway.refresh_events(seq_start=70)
        payloads = tuple(event_to_dict(event) for event in events)

        permission = next(
            payload for payload in payloads if payload["type"] == "permission.request"
        )
        self.assertEqual(permission["request_id"], "permission:write-1")
        self.assertEqual(permission["tool_name"], "Write")
        self.assertEqual(permission["affected_scope"], "README.md")
        self.assertEqual(
            tuple(choice["id"] for choice in permission["choices"]),
            ("allow", "deny", "allow-once"),
        )
        self.assertEqual(permission["choices"][0]["style"], "primary")
        self.assertEqual(permission["choices"][1]["style"], "danger")

    async def test_permission_decision_resolves_registered_ask(self) -> None:
        controller = PermissionQueueController()
        gateway = ProductLiveGateway(controller)
        gateway.refresh_events(seq_start=70)

        result = await gateway.handle_command(
            PermissionDecisionCommand(
                command_id="perm-allow",
                request_id="permission:write-1",
                decision="allow",
                reason="looks scoped",
                choice_id="allow-once",
            ),
            seq_start=80,
        )

        self.assertEqual(result[0].type, "permission.result")
        self.assertEqual(result[0].decision, "allow")
        self.assertEqual(result[0].choice_id, "allow-once")
        self.assertEqual(len(controller.resolved), 1)
        self.assertEqual(getattr(controller.resolved[0], "behavior"), "allow")
        self.assertEqual(getattr(controller.resolved[0], "accept_feedback"), "allow-once")

    async def test_permission_decision_resolver_failure_keeps_pending_ask(self) -> None:
        controller = RecoveringPermissionQueueController()
        gateway = ProductLiveGateway(controller)
        gateway.refresh_events(seq_start=70)

        failed = await gateway.handle_command(
            PermissionDecisionCommand(
                command_id="perm-fail",
                request_id="permission:write-1",
                decision="deny",
            ),
            seq_start=80,
        )
        retried = await gateway.handle_command(
            PermissionDecisionCommand(
                command_id="perm-retry",
                request_id="permission:write-1",
                decision="deny",
                reason="not scoped",
            ),
            seq_start=81,
        )

        self.assertEqual(failed[0].type, "status.notice")
        self.assertEqual(failed[0].severity, "error")
        self.assertIn("permission.decide", failed[0].detail)
        self.assertEqual(retried[0].type, "permission.result")
        self.assertEqual(retried[0].decision, "deny")
        self.assertEqual(len(controller.resolved), 1)
        self.assertEqual(getattr(controller.resolved[0], "behavior"), "deny")

    async def test_permission_decision_for_missing_request_warns(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            PermissionDecisionCommand(
                command_id="perm-missing",
                request_id="permission:missing",
                decision="deny",
            ),
            seq_start=90,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("not found", events[0].title.lower())

    async def test_approval_decision_reports_explicit_warning(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            ApprovalDecisionCommand(
                command_id="approval-1",
                request_id="approval:missing",
                decision="approve",
            ),
            seq_start=100,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("not wired", events[0].title)

    async def test_goal_action_without_runtime_returns_warning(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            GoalActionCommand(command_id="goal-status", action="status"),
            seq_start=40,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("unavailable", events[0].title.lower())

    async def test_goal_start_maps_runtime_state_and_events(self) -> None:
        runtime = FakeGoalRuntime()
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        events = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-start",
                action="start",
                objective="ship RTUIR-004",
                session_id="sdk-session",
            ),
            seq_start=50,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        shell_state = build_shell_state(events)

        self.assertEqual(runtime.started, ["ship RTUIR-004"])
        self.assertIn("goal.action", gateway.capabilities.as_tuple())
        self.assertIn("goal.status", tuple(payload["type"] for payload in payloads))
        self.assertIn("goal.event", tuple(payload["type"] for payload in payloads))
        goal_event_payload = next(
            payload for payload in payloads if payload["type"] == "goal.event"
        )
        self.assertNotIn("prompt", goal_event_payload["metadata"])
        self.assertNotIn("access_token", goal_event_payload["metadata"])
        self.assertEqual(goal_event_payload["metadata"]["tokens_used"], 42)
        self.assertEqual(shell_state.transcript, ())
        self.assertIn("goal: active", tuple(row.label for row in shell_state.activity))

    async def test_goal_run_until_idle_is_explicit_and_bounded(self) -> None:
        runtime = FakeGoalRuntime()
        runtime.start("ship RTUIR-004")
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        events = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-idle",
                action="run_until_idle",
                session_id="sdk-session",
                max_continuations=2,
            ),
            seq_start=60,
        )

        self.assertEqual(runtime.max_continuations, 2)
        status = next(event for event in events if event.type == "goal.status")
        self.assertIn("continued", status.detail)

    async def test_goal_status_maps_pending_task_ids_to_runtime_objects(self) -> None:
        runtime = FakeGoalRuntime()
        runtime.store.states.append(
            FakeGoalState(
                goal_id="goal-1",
                session_id="sdk-session",
                status="active",
                spec=FakeGoalSpec("ship RTUIR-008"),
                pending_task_ids=("task-1", "task-2"),
            )
        )
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        events = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-status",
                action="status",
                session_id="sdk-session",
            ),
            seq_start=70,
        )
        payloads = tuple(event_to_dict(event) for event in events)
        shell_state = build_shell_state(events)

        runtime_objects = tuple(
            payload for payload in payloads if payload["type"] == "runtime.object"
        )
        self.assertEqual(
            tuple(payload["object_id"] for payload in runtime_objects),
            ("task-1", "task-2"),
        )
        self.assertEqual(
            tuple(row.task_id for row in shell_state.tasks),
            ("task-1", "task-2"),
        )
        self.assertEqual(shell_state.tasks[0].owner_id, "goal-1")
        self.assertEqual(shell_state.tasks[0].metadata, (("source", "goal.pending_task_ids"),))

    async def test_goal_pending_task_ids_keep_same_display_id_per_session(self) -> None:
        runtime = FakeGoalRuntime()
        runtime.store.states.extend(
            (
                FakeGoalState(
                    goal_id="goal-one",
                    session_id="session-one",
                    status="active",
                    spec=FakeGoalSpec("ship one"),
                    pending_task_ids=("task-1",),
                ),
                FakeGoalState(
                    goal_id="goal-two",
                    session_id="session-two",
                    status="active",
                    spec=FakeGoalSpec("ship two"),
                    pending_task_ids=("task-1",),
                ),
            )
        )
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        first = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-status-one",
                action="status",
                session_id="session-one",
            ),
            seq_start=70,
        )
        second = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-status-two",
                action="status",
                session_id="session-two",
            ),
            seq_start=90,
        )
        shell_state = build_shell_state((*first, *second))

        self.assertEqual(tuple(row.task_id for row in shell_state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in shell_state.tasks),
            ("session-one", "session-two"),
        )
        self.assertEqual(
            tuple(row.owner_id for row in shell_state.tasks),
            ("goal-one", "goal-two"),
        )
        self.assertNotEqual(
            shell_state.tasks[0].object_key,
            shell_state.tasks[1].object_key,
        )

    async def test_goal_resume_and_cancel_require_goal_id(self) -> None:
        runtime = FakeGoalRuntime()
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        resume = await gateway.handle_command(
            GoalActionCommand(command_id="goal-resume", action="resume"),
            seq_start=110,
        )
        cancel = await gateway.handle_command(
            GoalActionCommand(command_id="goal-cancel", action="cancel"),
            seq_start=111,
        )

        self.assertEqual(resume[0].type, "status.notice")
        self.assertEqual(resume[0].severity, "error")
        self.assertIn("id required", resume[0].title.lower())
        self.assertEqual(cancel[0].type, "status.notice")
        self.assertEqual(cancel[0].severity, "error")

    async def test_goal_run_until_idle_requires_positive_limit(self) -> None:
        runtime = FakeGoalRuntime()
        gateway = ProductLiveGateway(FakeGoalController(runtime))

        missing = await gateway.handle_command(
            GoalActionCommand(command_id="goal-unbounded", action="run_until_idle"),
            seq_start=120,
        )
        invalid = await gateway.handle_command(
            GoalActionCommand(
                command_id="goal-zero",
                action="run_until_idle",
                max_continuations=0,
            ),
            seq_start=121,
        )

        self.assertEqual(missing[0].type, "status.notice")
        self.assertEqual(missing[0].severity, "error")
        self.assertIn("limit", missing[0].title.lower())
        self.assertEqual(invalid[0].type, "status.notice")
        self.assertEqual(invalid[0].severity, "error")

    async def test_transcript_search_uses_attached_store_and_maps_results(self) -> None:
        controller = TranscriptSearchController()
        gateway = ProductLiveGateway(controller)
        captured: dict[str, object] = {}

        async def fake_search(store: object, **kwargs: object) -> object:
            captured["store"] = store
            captured.update(kwargs)
            return SimpleNamespace(
                matches=(
                    SimpleNamespace(
                        session_id="sdk-session",
                        entry_id="entry-1",
                        role="assistant",
                        snippet="bounded match",
                        score=10,
                        order=1,
                        created_at=12.5,
                        runtime_session_id="runtime-1",
                        source_path="/repo/.raygent/transcripts/sdk-session.jsonl",
                    ),
                ),
                warnings=(),
                scopes_searched=(controller.transcript_scope,),
                scanned_entry_count=3,
                matched_entry_count=1,
                dropped_match_count=0,
                truncated=False,
                read_stats=(),
            )

        with patch(
            "raygent_tui.product.live_gateway.search_raygent_transcripts",
            fake_search,
        ):
            events = await gateway.handle_command(
                TranscriptSearchCommand(
                    command_id="search-1",
                    query="bounded",
                    session_id="sdk-session",
                    max_results=4,
                ),
                seq_start=130,
            )

        payloads = tuple(event_to_dict(event) for event in events)
        shell_state = build_shell_state(events)

        self.assertIs(captured["store"], controller.transcript_store)
        self.assertIs(captured["transcript_scope"], controller.transcript_scope)
        self.assertEqual(captured["query"], "bounded")
        self.assertEqual(captured["max_results"], 4)
        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertIn("transcript.search", payloads[0]["capabilities"])
        self.assertIn(
            "transcript.search.match",
            tuple(payload["type"] for payload in payloads),
        )
        self.assertEqual(shell_state.transcript, ())
        self.assertIn(
            "search: assistant",
            tuple(row.label for row in shell_state.activity),
        )

    async def test_transcript_search_without_attached_handles_warns(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            TranscriptSearchCommand(command_id="search-missing", query="hello"),
            seq_start=140,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("unavailable", events[0].title.lower())

    async def test_transcript_search_caps_requested_result_count(self) -> None:
        controller = TranscriptSearchController()
        gateway = ProductLiveGateway(controller)
        captured: dict[str, object] = {}

        async def fake_search(_store: object, **kwargs: object) -> object:
            captured.update(kwargs)
            return SimpleNamespace(matches=(), warnings=(), scopes_searched=())

        with patch(
            "raygent_tui.product.live_gateway.search_raygent_transcripts",
            fake_search,
        ):
            await gateway.handle_command(
                TranscriptSearchCommand(
                    command_id="search-cap",
                    query="needle",
                    max_results=1000,
                ),
                seq_start=145,
            )

        self.assertEqual(captured["max_results"], 25)

    async def test_task_output_inspect_reads_attached_store_and_maps_event(self) -> None:
        controller = TaskOutputController()
        gateway = ProductLiveGateway(controller)

        events = await gateway.handle_command(
            TaskOutputInspectCommand(
                command_id="task-output-1",
                task_id="task-1",
                session_id="sdk-session",
                max_bytes=32,
            ),
            seq_start=150,
        )
        payload = event_to_dict(events[0])
        shell_state = build_shell_state(events)

        self.assertEqual(controller.task_output_store.reads, [("task-1", 32)])
        self.assertEqual(payload["type"], "artifact.available")
        self.assertEqual(payload["kind"], "task_output")
        self.assertEqual(payload["metadata"]["task_id"], "task-1")
        self.assertEqual(payload["metadata"]["bytes_total"], 19)
        self.assertEqual(payload["metadata"]["preview"], "bounded task output")
        self.assertEqual(tuple(row.task_id for row in shell_state.tasks), ("task-1",))
        self.assertEqual(shell_state.transcript, ())

    async def test_task_output_inspect_without_store_warns(self) -> None:
        gateway = ProductLiveGateway(FakeLiveController())

        events = await gateway.handle_command(
            TaskOutputInspectCommand(command_id="task-output-missing", task_id="task-1"),
            seq_start=160,
        )

        self.assertEqual(events[0].type, "status.notice")
        self.assertEqual(events[0].severity, "warning")
        self.assertIn("unavailable", events[0].title.lower())

    def test_permission_results_map_to_allow_or_deny(self) -> None:
        snapshot = FakeSnapshot(
            session=OperatorSession(
                summary=SessionSummary(id="sdk-session", source="live"),
                decisions=(
                    DecisionSummary(
                        id="perm-deny",
                        prompt="Allow Write?",
                        state="denied",
                        kind="permission",
                        reason="outside scope",
                        tool_name="Write",
                    ),
                ),
            )
        )

        payloads = tuple(event_to_dict(event) for event in live_snapshot_to_events(snapshot))

        permission_result = next(
            payload for payload in payloads if payload["type"] == "permission.result"
        )
        self.assertEqual(permission_result["decision"], "deny")
        self.assertEqual(permission_result["reason"], "outside scope")

    def test_approval_decisions_keep_approval_event_shape(self) -> None:
        snapshot = FakeSnapshot(
            session=OperatorSession(
                summary=SessionSummary(id="sdk-session", source="live"),
                decisions=(
                    DecisionSummary(
                        id="approval-1",
                        prompt="Continue run?",
                        state="pending",
                        kind="approval",
                        reason="operator confirmation required",
                    ),
                    DecisionSummary(
                        id="approval-2",
                        prompt="Continue another run?",
                        state="resolved",
                        kind="approval",
                        reason="operator approved",
                    ),
                ),
            )
        )

        payloads = tuple(event_to_dict(event) for event in live_snapshot_to_events(snapshot))

        approval_request = next(
            payload for payload in payloads if payload["type"] == "approval.request"
        )
        approval_result = next(
            payload for payload in payloads if payload["type"] == "approval.result"
        )
        self.assertEqual(approval_request["title"], "Continue run?")
        self.assertEqual(approval_result["decision"], "approve")


if __name__ == "__main__":
    unittest.main()
