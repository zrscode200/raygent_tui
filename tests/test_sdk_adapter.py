from __future__ import annotations

import asyncio
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from raygent_tui.adapters.permissions import OperatorPermissionDecisionFlow
from raygent_tui.adapters.sdk import (
    RaygentSDKUnavailableError,
    RuntimeIdentityDescriptorRecord,
    RuntimeHandleSnapshot,
    RuntimeIdentitySnapshotSummary,
    SDKAttachedSession,
    SDKSessionAdapter,
    create_raygent_sdk_session,
    describe_runtime_identity_snapshot,
)


@dataclass(frozen=True)
class FakeConfig:
    model: str = "demo-model"
    cwd: str = "/repo"
    tools: tuple[str, ...] = ("Read", "Write")


class FakeRaygentSession:
    session_id = "sdk-session"
    config = FakeConfig()

    def __init__(self, events: list[object]) -> None:
        self.events = events
        self.prompts: list[str] = []
        self.callbacks: list[object | None] = []

    async def run(self, prompt: str, *, callbacks: object | None = None):
        self.prompts.append(prompt)
        self.callbacks.append(callbacks)
        for event in self.events:
            yield event


class FakeSubmitOnlySession:
    session_id = "submit-session"

    async def submit_message(self, prompt: str, *, callbacks: object | None = None):
        _ = callbacks
        yield {
            "type": "assistant",
            "session_id": self.session_id,
            "message": {"role": "assistant", "content": f"reply to {prompt}"},
        }
        yield {
            "type": "result",
            "subtype": "success",
            "session_id": self.session_id,
            "result": "done",
        }


class FakeLifecycleSession(FakeRaygentSession):
    def __init__(
        self,
        events: list[object],
        *,
        goal_runtime: object | None = None,
    ) -> None:
        super().__init__(events)
        self.raw_task_store = SimpleNamespace(
            tasks={"task-1": object(), "task-2": object()}
        )
        self.raw_task_output_store = object()
        self.raw_transcript_store = object()
        self.raw_transcript_scope = object()
        self.raw_observability = object()
        self.raw_abort_event = object()
        self.handles = SimpleNamespace(
            cwd="/repo-from-handles",
            output_dir="/tmp/raygent-tasks",
            transcript_path="/tmp/raygent-transcript.jsonl",
            task_store=self.raw_task_store,
            task_output_store=self.raw_task_output_store,
            transcript_store=self.raw_transcript_store,
            transcript_scope=self.raw_transcript_scope,
            observability=self.raw_observability,
            abort_event=self.raw_abort_event,
            goal_runtime=goal_runtime,
        )
        self.is_closed = False
        self.aborted = False
        self.close_kwargs: dict[str, object] | None = None
        self.kernel_event_callbacks: list[object] = []

    def abort(self) -> None:
        self.aborted = True

    def add_kernel_event_callback(self, callback: object) -> object:
        self.kernel_event_callbacks.append(callback)

        class Handle:
            def __init__(self, callbacks: list[object], value: object) -> None:
                self.callbacks = callbacks
                self.value = value
                self.closed = False

            def close(self) -> None:
                self.closed = True
                self.callbacks.remove(self.value)

        return Handle(self.kernel_event_callbacks, callback)

    async def close(self, **kwargs: object) -> bool:
        self.close_kwargs = kwargs
        self.is_closed = True
        return True


@dataclass(frozen=True)
class FakeRaygentFactoryConfig:
    provider: object
    model: str
    session_id: str | None = None
    permission_handler: object | None = None


@dataclass(frozen=True)
class FakeAllowDecision:
    behavior: str = "allow"
    message: str = "operator allowed"
    updated_input: dict[str, object] | None = None


@dataclass(frozen=True)
class FakeRuntimeObjectReference:
    kind: str
    object_id: str
    schema_version: int = 7


@dataclass(frozen=True)
class FakeRuntimeProvenance:
    task_ref: FakeRuntimeObjectReference | None = None
    source: str | None = None


@dataclass(frozen=True)
class FakeRuntimeDescriptor:
    ref: FakeRuntimeObjectReference


@dataclass(frozen=True)
class TaskOutputDescriptor:
    ref: FakeRuntimeObjectReference
    provenance: FakeRuntimeProvenance
    store_kind: str = "bounded_read"
    path_present: bool = False
    bytes_total: int | None = None
    start_offset: int | None = None
    bytes_read: int | None = None
    next_offset: int | None = None
    truncated_before: bool = False
    truncated_after: bool = False


@dataclass(frozen=True)
class FakeRuntimeIdentitySnapshot:
    session_id: str
    descriptors: tuple[object, ...]
    warnings: tuple[str, ...] = ()
    truncated: bool = False


class FakeRuntimeIdentityOptions:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs


class SDKSessionAdapterTests(unittest.TestCase):
    def test_run_prompt_collects_raygent_sdk_messages(self) -> None:
        callbacks = object()
        session = FakeRaygentSession(
            [
                {
                    "type": "system",
                    "subtype": "init",
                    "session_id": "sdk-session",
                    "model": "demo-model",
                    "tools": ["Read"],
                    "created_at": 1.0,
                },
                {
                    "type": "assistant",
                    "session_id": "sdk-session",
                    "message": {
                        "role": "assistant",
                        "content": "attached through sdk",
                    },
                    "created_at": 2.0,
                },
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "sdk-session",
                    "result": "done",
                    "usage": {"input_tokens": 3, "output_tokens": 2},
                    "created_at": 3.0,
                },
            ]
        )

        adapter = self.run_async(
            SDKSessionAdapter.run_prompt(
                session,
                "Inspect this project.",
                callbacks=callbacks,
            )
        )

        self.assertIs(adapter.session, session)
        self.assertEqual(adapter.prompt, "Inspect this project.")
        self.assertIs(adapter.callbacks, callbacks)
        self.assertEqual(session.prompts, ["Inspect this project."])
        self.assertEqual(session.callbacks, [callbacks])

        [summary] = adapter.list_sessions()
        self.assertEqual(summary.id, "sdk-session")
        self.assertEqual(summary.label, "Raygent SDK: demo-model")
        self.assertEqual(summary.message_count, 1)
        self.assertEqual(summary.started_at, 1.0)
        self.assertEqual(summary.updated_at, 3.0)

        operator_session = adapter.get_session("sdk-session")
        self.assertEqual(
            [event.kind for event in operator_session.timeline],
            ["runtime_event", "message.assistant", "runtime.terminal"],
        )
        self.assertIn("model=demo-model", operator_session.timeline[0].detail)
        self.assertIn("attached through sdk", operator_session.timeline[1].detail)
        self.assertIn("usage input=3 output=2", operator_session.timeline[2].detail)
        self.assertEqual(len(adapter.raw_entries("sdk-session")), 3)

    def test_run_prompt_can_use_submit_message_fallback(self) -> None:
        adapter = self.run_async(
            SDKSessionAdapter.run_prompt(
                FakeSubmitOnlySession(),
                "hello",
                label="Submit fallback",
            )
        )

        session = adapter.get_session("submit-session")
        self.assertEqual(session.summary.label, "Submit fallback")
        self.assertEqual(
            [event.kind for event in session.timeline],
            ["message.assistant", "runtime.terminal"],
        )
        self.assertIn("reply to hello", session.timeline[0].detail)

    def test_run_prompt_rejects_objects_without_sdk_run_methods(self) -> None:
        with self.assertRaisesRegex(TypeError, "run.*submit_message"):
            self.run_async(SDKSessionAdapter.run_prompt(object(), "hello"))

    def test_factory_attach_wires_operator_permission_flow(self) -> None:
        captured_kwargs: dict[str, object] = {}
        session = FakeLifecycleSession(
            [
                {
                    "type": "assistant",
                    "session_id": "sdk-session",
                    "message": {"role": "assistant", "content": "factory reply"},
                },
                {
                    "type": "result",
                    "subtype": "success",
                    "session_id": "sdk-session",
                    "result": "done",
                },
            ]
        )

        def fake_create_raygent(**kwargs: object) -> FakeLifecycleSession:
            captured_kwargs.update(kwargs)
            return session

        async def responder(_summary: object, _request: object) -> FakeAllowDecision:
            return FakeAllowDecision()

        attached = create_raygent_sdk_session(
            create_raygent=fake_create_raygent,
            provider=object(),
            model="demo-model",
            session_id="sdk-session",
            tools="project",
            context="environment",
            permission_responder=responder,
            permission_label="Operator permissions",
        )

        self.assertIsInstance(attached, SDKAttachedSession)
        self.assertIs(attached.session, session)
        self.assertIsInstance(attached.permission_flow, OperatorPermissionDecisionFlow)
        self.assertIs(captured_kwargs["permission_handler"], attached.permission_flow)
        self.assertIs(attached.permission_handler, attached.permission_flow)
        self.assertEqual(attached.session_id, "sdk-session")
        self.assertEqual(attached.cwd, "/repo-from-handles")
        self.assertEqual(attached.output_dir, "/tmp/raygent-tasks")
        self.assertEqual(attached.transcript_path, "/tmp/raygent-transcript.jsonl")
        self.assertIsNone(attached.goal_runtime)
        self.assertFalse(attached.has_goal_runtime)
        self.assertFalse(attached.is_closed)
        self.assertEqual(attached.tool_profile, "project")
        self.assertEqual(attached.context_profile, "environment")
        self.assertEqual(attached.factory_mode, "create_raygent")
        self.assertIsInstance(attached.runtime_snapshot, RuntimeHandleSnapshot)
        self.assertTrue(attached.runtime_snapshot.has_handles)

        adapter = self.run_async(attached.run_prompt("hello"))
        self.assertEqual(session.prompts, ["hello"])
        self.assertIn("factory reply", adapter.timeline("sdk-session")[0].detail)

        attached.abort()
        self.assertTrue(session.aborted)
        self.assertTrue(
            self.run_async(attached.close(drain_memory_extractions_timeout_s=1.0))
        )
        self.assertEqual(session.close_kwargs, {"drain_memory_extractions_timeout_s": 1.0})
        self.assertTrue(attached.is_closed)

    def test_factory_attach_exposes_goal_runtime_capability(self) -> None:
        goal_runtime = object()
        session = FakeLifecycleSession([], goal_runtime=goal_runtime)

        attached = create_raygent_sdk_session(
            create_raygent=lambda **_kwargs: session,
            provider=object(),
            model="demo-model",
        )

        self.assertIs(attached.goal_runtime, goal_runtime)
        self.assertTrue(attached.has_goal_runtime)
        self.assertTrue(attached.runtime_snapshot.has_goal_runtime)

    def test_runtime_snapshot_contains_only_safe_scalar_metadata(self) -> None:
        session = FakeLifecycleSession([], goal_runtime=object())
        attached = SDKAttachedSession(
            session,
            tool_profile="project",
            context_profile="environment",
            runtime_metadata={
                "provider_profile": "deepseek",
                "model": "deepseek-chat",
                "raw_provider": object(),
            },
            factory_mode="RaygentFactory",
        )

        snapshot = attached.runtime_snapshot
        metadata = dict(snapshot.metadata())

        self.assertTrue(snapshot.has_handles)
        self.assertTrue(snapshot.has_task_store)
        self.assertTrue(snapshot.has_task_output_store)
        self.assertTrue(snapshot.has_transcript_store)
        self.assertTrue(snapshot.has_transcript_scope)
        self.assertTrue(snapshot.has_observability)
        self.assertTrue(snapshot.has_abort_event)
        self.assertEqual(snapshot.task_count, 2)
        self.assertEqual(metadata["runtime_task_count"], 2)
        self.assertEqual(metadata["runtime_output_dir"], "/tmp/raygent-tasks")
        self.assertEqual(metadata["runtime_provider_profile"], "deepseek")
        self.assertEqual(metadata["runtime_model"], "deepseek-chat")
        self.assertIn("runtime.handle.task_output", snapshot.capability_labels())
        for value in metadata.values():
            self.assertIsInstance(value, str | int | float | bool | type(None))
        rendered = repr(metadata)
        self.assertNotIn("raw_task_store", rendered)
        self.assertNotIn("raw_task_output_store", rendered)
        self.assertNotIn("raw_transcript_store", rendered)
        self.assertNotIn("raw_observability", rendered)

    def test_runtime_snapshot_gracefully_handles_sessions_without_handles(self) -> None:
        attached = SDKAttachedSession(
            FakeRaygentSession([]),
            runtime_metadata={"provider_profile": "custom"},
        )

        snapshot = attached.runtime_snapshot
        metadata = dict(snapshot.metadata())

        self.assertFalse(snapshot.has_handles)
        self.assertFalse(snapshot.has_task_store)
        self.assertIsNone(snapshot.task_count)
        self.assertEqual(snapshot.capability_labels(), ())
        self.assertEqual(metadata["runtime_handles"], False)
        self.assertEqual(metadata["runtime_provider_profile"], "custom")
        self.assertEqual(metadata["runtime_model"], "demo-model")

    def test_runtime_identity_snapshot_uses_lazy_bounded_descriptor_summary(self) -> None:
        captured: dict[str, object] = {}

        def describe_runtime_session(
            target: object,
            *,
            options: FakeRuntimeIdentityOptions | None = None,
        ) -> FakeRuntimeIdentitySnapshot:
            captured["target"] = target
            captured["options"] = options
            return FakeRuntimeIdentitySnapshot(
                session_id="sdk-session",
                descriptors=(
                    FakeRuntimeDescriptor(
                        FakeRuntimeObjectReference("session", "sdk-session")
                    ),
                    FakeRuntimeDescriptor(
                        FakeRuntimeObjectReference("task", "task-1")
                    ),
                    FakeRuntimeDescriptor(
                        FakeRuntimeObjectReference("artifact", "/tmp/raw/path")
                    ),
                ),
                warnings=("tasks_truncated",),
                truncated=True,
            )

        module = SimpleNamespace(
            RUNTIME_IDENTITY_SCHEMA_VERSION=7,
            RuntimeIdentitySnapshotOptions=FakeRuntimeIdentityOptions,
            describe_runtime_session=describe_runtime_session,
        )
        session = FakeLifecycleSession([])
        attached = SDKAttachedSession(session)

        with patch(
            "raygent_tui.adapters.sdk._load_runtime_identity_module",
            return_value=module,
        ):
            summary = attached.runtime_identity_snapshot

        self.assertIsInstance(summary, RuntimeIdentitySnapshotSummary)
        self.assertIs(captured["target"], session)
        options = captured["options"]
        self.assertIsInstance(options, FakeRuntimeIdentityOptions)
        assert isinstance(options, FakeRuntimeIdentityOptions)
        self.assertEqual(options.kwargs["max_tasks"], 25)
        self.assertEqual(options.kwargs["max_supplied_items"], 0)
        self.assertEqual(options.kwargs["max_descriptors"], 64)
        self.assertFalse(options.kwargs["include_active_goal"])

        metadata = dict(summary.metadata())
        self.assertTrue(summary.available)
        self.assertEqual(summary.descriptor_count, 3)
        self.assertEqual(summary.descriptor_kinds, ("artifact", "session", "task"))
        self.assertEqual(summary.schema_version, 7)
        self.assertTrue(summary.truncated)
        self.assertEqual(summary.warning_count, 1)
        self.assertIn("runtime.identity", summary.capability_labels())
        self.assertEqual(
            metadata["runtime_identity_reference_ids"],
            "session:sdk-session,task:task-1",
        )
        self.assertTrue(
            all(
                isinstance(record, RuntimeIdentityDescriptorRecord)
                for record in summary.records
            )
        )
        self.assertEqual(
            tuple((record.kind, record.object_id) for record in summary.records),
            (("session", "sdk-session"), ("task", "task-1")),
        )
        rendered = repr(metadata)
        self.assertNotIn("/tmp/raw/path", rendered)
        self.assertNotIn("FakeRuntimeDescriptor", rendered)

    def test_runtime_identity_snapshot_falls_back_when_feature_is_unavailable(
        self,
    ) -> None:
        session = FakeLifecycleSession([])

        with patch(
            "raygent_tui.adapters.sdk._load_runtime_identity_module",
            return_value=None,
        ):
            summary = describe_runtime_identity_snapshot(session)

        self.assertFalse(summary.available)
        self.assertEqual(summary.capability_labels(), ())
        self.assertEqual(dict(summary.metadata())["runtime_identity"], False)

    def test_runtime_identity_task_output_record_keeps_bounded_offsets(self) -> None:
        def describe_runtime_session(
            _target: object,
            *,
            options: FakeRuntimeIdentityOptions | None = None,
        ) -> FakeRuntimeIdentitySnapshot:
            _ = options
            return FakeRuntimeIdentitySnapshot(
                session_id="sdk-session",
                descriptors=(
                    TaskOutputDescriptor(
                        ref=FakeRuntimeObjectReference("task_output", "output-1"),
                        provenance=FakeRuntimeProvenance(
                            task_ref=FakeRuntimeObjectReference("task", "task-1"),
                            source="task_output_read_result",
                        ),
                        bytes_total=100,
                        start_offset=10,
                        bytes_read=20,
                        next_offset=30,
                        truncated_before=True,
                    ),
                ),
            )

        module = SimpleNamespace(
            RuntimeIdentitySnapshotOptions=FakeRuntimeIdentityOptions,
            describe_runtime_session=describe_runtime_session,
        )

        with patch(
            "raygent_tui.adapters.sdk._load_runtime_identity_module",
            return_value=module,
        ):
            summary = describe_runtime_identity_snapshot(FakeLifecycleSession([]))

        self.assertEqual(len(summary.records), 1)
        metadata = dict(summary.records[0].metadata)
        self.assertEqual(metadata["task_id"], "task-1")
        self.assertEqual(metadata["store_kind"], "bounded_read")
        self.assertEqual(metadata["bytes_total"], 100)
        self.assertEqual(metadata["start_offset"], 10)
        self.assertEqual(metadata["bytes_read"], 20)
        self.assertEqual(metadata["next_offset"], 30)
        self.assertTrue(metadata["truncated_before"])

    def test_runtime_identity_snapshot_suppresses_descriptor_failures(self) -> None:
        def describe_runtime_session(
            _target: object,
            *,
            options: object | None = None,
        ) -> object:
            _ = options
            raise RuntimeError("/tmp/raw/runtime-identity-path")

        module = SimpleNamespace(
            RuntimeIdentitySnapshotOptions=FakeRuntimeIdentityOptions,
            describe_runtime_session=describe_runtime_session,
        )

        with patch(
            "raygent_tui.adapters.sdk._load_runtime_identity_module",
            return_value=module,
        ):
            summary = describe_runtime_identity_snapshot(FakeLifecycleSession([]))

        self.assertFalse(summary.available)
        self.assertNotIn("/tmp/raw/runtime-identity-path", repr(summary.metadata()))

    def test_attached_session_delegates_kernel_event_callbacks(self) -> None:
        session = FakeLifecycleSession([])
        attached = SDKAttachedSession(session)
        captured: list[object] = []

        handle = attached.add_kernel_event_callback(captured.append)

        self.assertTrue(attached.has_kernel_event_callback)
        self.assertEqual(session.kernel_event_callbacks, [captured.append])
        session.kernel_event_callbacks[0]("event-1")  # type: ignore[index,operator]
        self.assertEqual(captured, ["event-1"])
        handle.close()
        self.assertTrue(handle.closed)
        self.assertEqual(session.kernel_event_callbacks, [])

    def test_attached_session_reports_missing_kernel_event_callback(self) -> None:
        attached = SDKAttachedSession(FakeRaygentSession([]))

        self.assertFalse(attached.has_kernel_event_callback)
        with self.assertRaisesRegex(AttributeError, "add_kernel_event_callback"):
            attached.add_kernel_event_callback(lambda _event: None)

    def test_factory_attach_can_add_permission_flow_to_config(self) -> None:
        original_config = FakeRaygentFactoryConfig(
            provider=object(),
            model="demo-model",
            session_id="cfg-session",
        )
        captured_config: FakeRaygentFactoryConfig | None = None

        def fake_create_raygent(config: FakeRaygentFactoryConfig) -> FakeRaygentSession:
            nonlocal captured_config
            captured_config = config
            return FakeRaygentSession([])

        async def responder(_summary: object, _request: object) -> FakeAllowDecision:
            return FakeAllowDecision()

        attached = create_raygent_sdk_session(
            original_config,
            create_raygent=fake_create_raygent,
            permission_responder=responder,
        )

        self.assertIsNone(original_config.permission_handler)
        self.assertIsNot(captured_config, original_config)
        self.assertIs(captured_config.permission_handler, attached.permission_flow)

    def test_factory_attach_prefers_raygent_factory_grouped_config(self) -> None:
        @dataclass(frozen=True)
        class ModelOptions:
            provider: object
            model: str

        @dataclass(frozen=True)
        class SessionOptions:
            cwd: str
            session_id: str | None

        @dataclass(frozen=True)
        class ToolOptions:
            tools: str
            profile_options: object | None

        @dataclass(frozen=True)
        class ContextOptions:
            context: str

        @dataclass(frozen=True)
        class PermissionOptions:
            context: object | None

        @dataclass(frozen=True)
        class FactoryConfig:
            model_options: ModelOptions
            session_options: SessionOptions
            tool_options: ToolOptions
            context_options: ContextOptions
            permission_options: PermissionOptions
            permission_handler: object | None = None

        captured_configs: list[FactoryConfig] = []
        provider = object()
        permission_context = object()
        session = FakeLifecycleSession([])

        class Factory:
            def create_session(self, config: FactoryConfig) -> FakeLifecycleSession:
                captured_configs.append(config)
                return session

        sdk_module = SimpleNamespace(
            RaygentFactory=Factory,
            RaygentFactoryConfig=FactoryConfig,
            RaygentModelOptions=ModelOptions,
            RaygentSessionOptions=SessionOptions,
            RaygentToolOptions=ToolOptions,
            RaygentContextOptions=ContextOptions,
            RaygentPermissionOptions=PermissionOptions,
        )

        with patch("raygent_tui.adapters.sdk._load_sdk_module", return_value=sdk_module):
            attached = create_raygent_sdk_session(
                provider=provider,
                model="demo-model",
                cwd="/work",
                session_id="factory-session",
                tools="project",
                context="environment",
                permission_context=permission_context,
            )

        [captured] = captured_configs
        self.assertIs(attached.session, session)
        self.assertEqual(attached.factory_mode, "RaygentFactory")
        self.assertIs(captured.model_options.provider, provider)
        self.assertEqual(captured.model_options.model, "demo-model")
        self.assertEqual(captured.session_options.cwd, "/work")
        self.assertEqual(captured.session_options.session_id, "factory-session")
        self.assertEqual(captured.tool_options.tools, "project")
        self.assertEqual(captured.context_options.context, "environment")
        self.assertIs(captured.permission_options.context, permission_context)

    def test_factory_attach_accepts_prebuilt_grouped_options(self) -> None:
        @dataclass(frozen=True)
        class ModelOptions:
            provider: object
            model: str

        @dataclass(frozen=True)
        class SessionOptions:
            cwd: str
            session_id: str | None

        @dataclass(frozen=True)
        class ToolOptions:
            tools: str
            profile_options: object | None = None

        @dataclass(frozen=True)
        class ContextOptions:
            context: str

        @dataclass(frozen=True)
        class PermissionOptions:
            context: object | None = None
            handler: object | None = None

        @dataclass(frozen=True)
        class FactoryConfig:
            model_options: ModelOptions
            session_options: SessionOptions
            tool_options: ToolOptions
            context_options: ContextOptions
            permission_options: PermissionOptions
            permission_handler: object | None = None

        captured_configs: list[FactoryConfig] = []
        session = FakeLifecycleSession([])

        class Factory:
            def create_session(self, config: FactoryConfig) -> FakeLifecycleSession:
                captured_configs.append(config)
                return session

        sdk_module = SimpleNamespace(
            RaygentFactory=Factory,
            RaygentFactoryConfig=FactoryConfig,
            RaygentModelOptions=ModelOptions,
            RaygentSessionOptions=SessionOptions,
            RaygentToolOptions=ToolOptions,
            RaygentContextOptions=ContextOptions,
            RaygentPermissionOptions=PermissionOptions,
        )
        model_options = ModelOptions(provider=object(), model="demo-model")
        session_options = SessionOptions(cwd="/work", session_id="factory-session")
        tool_options = ToolOptions(tools="project")
        context_options = ContextOptions(context="environment")
        permission_options = PermissionOptions(context=object())

        with patch("raygent_tui.adapters.sdk._load_sdk_module", return_value=sdk_module):
            attached = create_raygent_sdk_session(
                model_options=model_options,
                session_options=session_options,
                tool_options=tool_options,
                context_options=context_options,
                permission_options=permission_options,
            )

        [captured] = captured_configs
        self.assertIs(attached.session, session)
        self.assertIs(captured.model_options, model_options)
        self.assertIs(captured.session_options, session_options)
        self.assertIs(captured.tool_options, tool_options)
        self.assertIs(captured.context_options, context_options)
        self.assertIs(captured.permission_options, permission_options)

    def test_factory_attach_rejects_prebuilt_grouped_permission_handler(
        self,
    ) -> None:
        @dataclass(frozen=True)
        class PermissionOptions:
            handler: object | None = None

        @dataclass(frozen=True)
        class FactoryConfig:
            permission_handler: object | None = None
            permission_options: PermissionOptions | None = None

        async def responder(_summary: object, _request: object) -> FakeAllowDecision:
            return FakeAllowDecision()

        with self.assertRaisesRegex(ValueError, "permission_handler"):
            create_raygent_sdk_session(
                FactoryConfig(permission_options=PermissionOptions(handler=object())),
                create_raygent=lambda _config: FakeRaygentSession([]),
                permission_responder=responder,
            )

    def test_factory_attach_falls_back_to_create_raygent_when_factory_missing(self) -> None:
        captured_kwargs: dict[str, object] = {}
        session = FakeLifecycleSession([])

        def fake_create_raygent(**kwargs: object) -> FakeLifecycleSession:
            captured_kwargs.update(kwargs)
            return session

        sdk_module = SimpleNamespace(create_raygent=fake_create_raygent)

        with patch("raygent_tui.adapters.sdk._load_sdk_module", return_value=sdk_module):
            attached = create_raygent_sdk_session(
                provider=object(),
                model="demo-model",
                cwd="/work",
                tools="none",
                context="none",
            )

        self.assertIs(attached.session, session)
        self.assertEqual(attached.factory_mode, "create_raygent")
        self.assertEqual(captured_kwargs["model"], "demo-model")
        self.assertEqual(captured_kwargs["cwd"], "/work")

    def test_factory_attach_rejects_ambiguous_permission_handler_inputs(self) -> None:
        async def responder(_summary: object, _request: object) -> FakeAllowDecision:
            return FakeAllowDecision()

        with self.assertRaisesRegex(ValueError, "permission_responder"):
            create_raygent_sdk_session(
                create_raygent=lambda **_kwargs: FakeRaygentSession([]),
                permission_responder=responder,
                permission_handler=object(),
            )

    def test_factory_attach_reports_missing_raygent_sdk(self) -> None:
        with patch(
            "raygent_tui.adapters.sdk.import_module",
            side_effect=ModuleNotFoundError("No module named 'raygent_harness'"),
        ):
            with self.assertRaisesRegex(RaygentSDKUnavailableError, "raygent_harness"):
                create_raygent_sdk_session(provider=object(), model="demo-model")

    def run_async(self, awaitable: Any) -> Any:
        return asyncio.run(awaitable)


if __name__ == "__main__":
    unittest.main()
