from __future__ import annotations

from collections.abc import AsyncIterable, Mapping, Sequence
from dataclasses import dataclass, is_dataclass, replace
from importlib import import_module
from inspect import isawaitable
from typing import Any, Callable, Protocol

from raygent_tui.adapters.live import LiveEventAdapter
from raygent_tui.adapters.permissions import (
    OperatorPermissionDecisionFlow,
    PermissionDecisionResponder,
)
from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TaskOrWorkerSummary,
    TimelineEvent,
)


RaygentCreateFactory = Callable[..., object]
RuntimeMetadataValue = str | int | float | bool | None
RuntimeMetadata = tuple[tuple[str, RuntimeMetadataValue], ...]


class RaygentSDKUnavailableError(RuntimeError):
    """Raised when the optional `raygent_harness.sdk` factory is unavailable."""


@dataclass(frozen=True)
class RuntimeHandleSnapshot:
    """Safe scalar summary of an attached Raygent SDK session's runtime handles."""

    session_id: str | None = None
    cwd: str | None = None
    output_dir: str | None = None
    transcript_path: str | None = None
    has_handles: bool = False
    has_task_store: bool = False
    has_task_output_store: bool = False
    has_transcript_store: bool = False
    has_transcript_scope: bool = False
    has_observability: bool = False
    has_abort_event: bool = False
    has_goal_runtime: bool = False
    task_count: int | None = None
    is_closed: bool | None = None
    tool_profile: str | None = None
    context_profile: str | None = None
    provider_profile: str | None = None
    model: str | None = None
    factory_mode: str | None = None

    def capability_labels(self) -> tuple[str, ...]:
        """Return observed handle labels, not executable action permissions."""

        labels: list[str] = []
        if self.has_handles:
            labels.append("runtime.handle")
        if (
            self.has_transcript_store
            or self.has_transcript_scope
            or self.transcript_path
        ):
            labels.append("runtime.handle.transcript")
        if self.has_task_output_store or self.output_dir:
            labels.append("runtime.handle.task_output")
        if self.has_task_store:
            labels.append("runtime.handle.task_store")
        if self.has_observability:
            labels.append("runtime.handle.observability")
        if self.has_abort_event:
            labels.append("runtime.handle.abort_event")
        if self.has_goal_runtime:
            labels.append("runtime.handle.goal_runtime")
        return tuple(labels)

    def metadata(self) -> RuntimeMetadata:
        return _safe_runtime_metadata(
            ("runtime_handles", self.has_handles),
            ("runtime_session_id", self.session_id),
            ("runtime_cwd", self.cwd),
            ("runtime_output_dir", self.output_dir),
            ("runtime_transcript_path", self.transcript_path),
            ("runtime_transcript_store", self.has_transcript_store),
            ("runtime_transcript_scope", self.has_transcript_scope),
            ("runtime_task_store", self.has_task_store),
            ("runtime_task_output_store", self.has_task_output_store),
            ("runtime_task_count", self.task_count),
            ("runtime_observability", self.has_observability),
            ("runtime_abort_event", self.has_abort_event),
            ("runtime_goal_runtime", self.has_goal_runtime),
            ("runtime_closed", self.is_closed),
            ("runtime_tool_profile", self.tool_profile),
            ("runtime_context_profile", self.context_profile),
            ("runtime_provider_profile", self.provider_profile),
            ("runtime_model", self.model),
            ("runtime_factory_mode", self.factory_mode),
        )


@dataclass(frozen=True)
class RuntimeIdentityDescriptorRecord:
    """Safe product-facing facts derived from one Raygent descriptor."""

    descriptor_type: str
    kind: str
    object_id: str
    session_id: str | None = None
    runtime_session_id: str | None = None
    agent_id: str | None = None
    lifecycle_category: str | None = None
    native_status: str | None = None
    source: str | None = None
    metadata: RuntimeMetadata = ()


@dataclass(frozen=True)
class RuntimeIdentitySnapshotSummary:
    """Safe scalar summary of Raygent runtime identity descriptors.

    Raygent owns descriptor construction and runtime provenance. The TUI keeps
    only bounded summary facts here so product views can advertise descriptor
    support without treating references as capabilities or reading raw stores.
    """

    available: bool = False
    session_id: str | None = None
    descriptor_count: int = 0
    descriptor_kinds: tuple[str, ...] = ()
    schema_version: int | None = None
    truncated: bool = False
    warning_count: int = 0
    warning_keys: tuple[str, ...] = ()
    reference_ids: tuple[str, ...] = ()
    records: tuple[RuntimeIdentityDescriptorRecord, ...] = ()

    def capability_labels(self) -> tuple[str, ...]:
        if not self.available:
            return ()
        return ("runtime.identity", "runtime.identity.snapshot")

    def metadata(self) -> RuntimeMetadata:
        return _safe_runtime_metadata(
            ("runtime_identity", self.available),
            ("runtime_identity_session_id", self.session_id),
            ("runtime_identity_schema_version", self.schema_version),
            ("runtime_identity_descriptor_count", self.descriptor_count),
            ("runtime_identity_descriptor_kinds", _csv(self.descriptor_kinds)),
            ("runtime_identity_truncated", self.truncated),
            ("runtime_identity_warning_count", self.warning_count),
            ("runtime_identity_warnings", _csv(self.warning_keys)),
            ("runtime_identity_reference_ids", _csv(self.reference_ids)),
        )


class RaygentSDKSession(Protocol):
    """Dependency-light shape for `raygent_harness.sdk.RaygentSession`."""

    def run(
        self,
        prompt: str,
        *,
        callbacks: object | None = None,
    ) -> AsyncIterable[object]:
        """Yield Raygent SDK messages for one submitted turn."""


class RaygentSDKSubmitSession(Protocol):
    """Fallback shape for sessions exposing only `submit_message(...)`."""

    def submit_message(
        self,
        prompt: str,
        *,
        callbacks: object | None = None,
    ) -> AsyncIterable[object]:
        """Yield Raygent SDK messages for one submitted turn."""


class SDKSessionAdapter:
    """Collected operator view over one Raygent SDK session run.

    Raygent owns the session and run lifecycle. This adapter consumes an
    existing `RaygentSession`-shaped object, collects the yielded SDK messages,
    and delegates message-to-read-model mapping to `LiveEventAdapter`.
    """

    def __init__(
        self,
        live_adapter: LiveEventAdapter,
        *,
        session: object,
        prompt: str,
        callbacks: object | None = None,
    ) -> None:
        self._live_adapter = live_adapter
        self.session = session
        self.prompt = prompt
        self.callbacks = callbacks

    @classmethod
    async def run_prompt(
        cls,
        session: RaygentSDKSession | RaygentSDKSubmitSession,
        prompt: str,
        *,
        callbacks: object | None = None,
        session_id: str | None = None,
        label: str | None = None,
        warnings: Sequence[str] = (),
    ) -> SDKSessionAdapter:
        events = _run_stream(session, prompt, callbacks=callbacks)
        live_adapter = await LiveEventAdapter.from_async_events(
            events,
            session_id=session_id or _session_id(session),
            label=label or _session_label(session),
            warnings=warnings,
        )
        return cls(live_adapter, session=session, prompt=prompt, callbacks=callbacks)

    def list_sessions(self) -> tuple[SessionSummary, ...]:
        return self._live_adapter.list_sessions()

    def get_session(self, session_id: str) -> OperatorSession:
        return self._live_adapter.get_session(session_id)

    def timeline(self, session_id: str) -> tuple[TimelineEvent, ...]:
        return self._live_adapter.timeline(session_id)

    def tasks(self, session_id: str) -> tuple[TaskOrWorkerSummary, ...]:
        return self._live_adapter.tasks(session_id)

    def decisions(self, session_id: str) -> tuple[DecisionSummary, ...]:
        return self._live_adapter.decisions(session_id)

    def raw_entries(self, session_id: str) -> tuple[Mapping[str, object], ...]:
        return self._live_adapter.raw_entries(session_id)


class SDKAttachedSession:
    """TUI-side handle for one factory-created Raygent SDK session.

    The Raygent session remains the lifecycle owner. This wrapper only exposes
    the small operator-facing delegation points the TUI needs.
    """

    def __init__(
        self,
        session: RaygentSDKSession | RaygentSDKSubmitSession,
        *,
        permission_handler: object | None = None,
        permission_flow: OperatorPermissionDecisionFlow | None = None,
        tool_profile: str | None = None,
        context_profile: str | None = None,
        runtime_metadata: Mapping[str, object] | None = None,
        factory_mode: str | None = None,
    ) -> None:
        self.session = session
        self.permission_handler = permission_handler
        self.permission_flow = permission_flow
        self._tool_profile = tool_profile
        self._context_profile = context_profile
        self._runtime_metadata = dict(runtime_metadata or {})
        if factory_mode is not None:
            self._runtime_metadata["factory_mode"] = factory_mode

    @property
    def session_id(self) -> str | None:
        return _session_id(self.session)

    @property
    def handles(self) -> object | None:
        return getattr(self.session, "handles", None)

    @property
    def goal_runtime(self) -> object | None:
        return _nested_attr(self.session, "handles", "goal_runtime")

    @property
    def has_goal_runtime(self) -> bool:
        return self.goal_runtime is not None

    @property
    def has_kernel_event_callback(self) -> bool:
        return callable(getattr(self.session, "add_kernel_event_callback", None))

    @property
    def cwd(self) -> str | None:
        return _display_str(
            _nested_attr(self.session, "handles", "cwd")
            or _nested_attr(self.session, "config", "cwd")
            or getattr(self.session, "cwd", None)
        )

    @property
    def output_dir(self) -> object | None:
        return _nested_attr(self.session, "handles", "output_dir") or getattr(
            self.session,
            "output_dir",
            None,
        )

    @property
    def transcript_path(self) -> str | None:
        value = _nested_attr(self.session, "handles", "transcript_path") or getattr(
            self.session,
            "transcript_path",
            None,
        )
        return value if isinstance(value, str) and value else None

    @property
    def is_closed(self) -> bool | None:
        value = getattr(self.session, "is_closed", None)
        return value if isinstance(value, bool) else None

    @property
    def tool_profile(self) -> str | None:
        return self._tool_profile or _display_str(
            _nested_attr(self.session, "config", "tools")
            or getattr(self.session, "tools", None)
        )

    @property
    def context_profile(self) -> str | None:
        return self._context_profile or _display_str(
            _nested_attr(self.session, "config", "context")
            or getattr(self.session, "context", None)
        )

    @property
    def runtime_metadata(self) -> Mapping[str, object]:
        return dict(self._runtime_metadata)

    @property
    def runtime_snapshot(self) -> RuntimeHandleSnapshot:
        handles = self.handles
        return RuntimeHandleSnapshot(
            session_id=self.session_id,
            cwd=self.cwd,
            output_dir=_display_str(self.output_dir),
            transcript_path=self.transcript_path,
            has_handles=handles is not None,
            has_task_store=_nested_attr(handles, "task_store") is not None,
            has_task_output_store=_nested_attr(handles, "task_output_store") is not None,
            has_transcript_store=_nested_attr(handles, "transcript_store") is not None,
            has_transcript_scope=_nested_attr(handles, "transcript_scope") is not None,
            has_observability=_nested_attr(handles, "observability") is not None,
            has_abort_event=_nested_attr(handles, "abort_event") is not None,
            has_goal_runtime=self.has_goal_runtime,
            task_count=_task_count(_nested_attr(handles, "task_store")),
            is_closed=self.is_closed,
            tool_profile=self.tool_profile,
            context_profile=self.context_profile,
            provider_profile=self.provider_profile,
            model=self.model,
            factory_mode=self.factory_mode,
        )

    @property
    def runtime_identity_snapshot(self) -> RuntimeIdentitySnapshotSummary:
        return describe_runtime_identity_snapshot(self.session)

    @property
    def factory_mode(self) -> str | None:
        return _display_str(
            self._runtime_metadata.get("factory_mode")
            or getattr(self.session, "factory_mode", None)
        )

    @property
    def provider_profile(self) -> str | None:
        return _display_str(self._runtime_metadata.get("provider_profile"))

    @property
    def provider_import(self) -> str | None:
        return _display_str(self._runtime_metadata.get("provider_import"))

    @property
    def model(self) -> str | None:
        return _display_str(
            self._runtime_metadata.get("model")
            or _nested_attr(self.session, "config", "model")
        )

    def runtime_metadata_value(self, key: str) -> object | None:
        return self._runtime_metadata.get(key)

    async def run_prompt(
        self,
        prompt: str,
        *,
        callbacks: object | None = None,
        session_id: str | None = None,
        label: str | None = None,
        warnings: Sequence[str] = (),
    ) -> SDKSessionAdapter:
        return await SDKSessionAdapter.run_prompt(
            self.session,
            prompt,
            callbacks=callbacks,
            session_id=session_id,
            label=label,
            warnings=warnings,
        )

    def abort(self) -> None:
        abort = getattr(self.session, "abort", None)
        if not callable(abort):
            raise AttributeError("Raygent SDK session does not expose abort()")
        abort()

    def add_kernel_event_callback(self, callback: Callable[[object], None]) -> object:
        register = getattr(self.session, "add_kernel_event_callback", None)
        if not callable(register):
            raise AttributeError(
                "Raygent SDK session does not expose add_kernel_event_callback()"
            )
        return register(callback)

    async def close(self, **kwargs: object) -> object:
        close = getattr(self.session, "close", None)
        if not callable(close):
            raise AttributeError("Raygent SDK session does not expose close()")
        result = close(**kwargs)
        if isawaitable(result):
            return await result
        return result


def create_raygent_sdk_session(
    config: object | None = None,
    *,
    create_raygent: RaygentCreateFactory | None = None,
    permission_responder: PermissionDecisionResponder | None = None,
    permission_handler: object | None = None,
    permission_session_id: str | None = None,
    permission_label: str | None = None,
    tool_profile: str | None = None,
    context_profile: str | None = None,
    runtime_metadata: Mapping[str, object] | None = None,
    **factory_kwargs: object,
) -> SDKAttachedSession:
    """Create and wrap a Raygent SDK session through the public factory.

    `raygent_harness.sdk` is imported lazily so replay/decision-only TUI
    features do not require the harness package. Tests can inject
    `create_raygent` to avoid real providers, tools, credentials, or network.
    """

    if permission_responder is not None and permission_handler is not None:
        raise ValueError(
            "Pass either permission_responder or permission_handler, not both."
        )

    permission_flow: OperatorPermissionDecisionFlow | None = None
    if permission_responder is not None:
        permission_flow = OperatorPermissionDecisionFlow(
            permission_responder,
            session_id=permission_session_id
            or _str(factory_kwargs.get("session_id"))
            or _config_session_id(config),
            label=permission_label,
        )
        permission_handler = permission_flow

    config, factory_kwargs = _factory_inputs_with_permission_handler(
        config,
        factory_kwargs,
        permission_handler=permission_handler,
    )
    session, factory_mode = _create_session(
        config,
        create_raygent=create_raygent,
        factory_kwargs=factory_kwargs,
    )
    return SDKAttachedSession(
        session,  # type: ignore[arg-type]
        permission_handler=permission_handler,
        permission_flow=permission_flow,
        tool_profile=tool_profile or _str(factory_kwargs.get("tools")),
        context_profile=context_profile or _str(factory_kwargs.get("context")),
        runtime_metadata=runtime_metadata,
        factory_mode=factory_mode,
    )


async def _run_stream(
    session: object,
    prompt: str,
    *,
    callbacks: object | None,
) -> AsyncIterable[object]:
    run = getattr(session, "run", None)
    submit_message = getattr(session, "submit_message", None)
    method = run if callable(run) else submit_message
    if not callable(method):
        raise TypeError("Raygent SDK session must expose run(...) or submit_message(...)")

    async for event in method(prompt, callbacks=callbacks):
        yield event


def _session_id(session: object) -> str | None:
    value = getattr(session, "session_id", None)
    return value if isinstance(value, str) and value else None


def _session_label(session: object) -> str | None:
    model = _nested_attr(session, "config", "model")
    if isinstance(model, str) and model:
        return f"Raygent SDK: {model}"
    return None


def _create_session(
    config: object | None,
    *,
    create_raygent: RaygentCreateFactory | None,
    factory_kwargs: Mapping[str, object],
) -> tuple[object, str]:
    if create_raygent is not None:
        if config is not None:
            return create_raygent(config, **factory_kwargs), "create_raygent"
        return create_raygent(**factory_kwargs), "create_raygent"

    sdk_module = _load_sdk_module()
    factory = _create_raygent_factory(sdk_module)
    if factory is not None:
        if config is None:
            config = _build_factory_config(sdk_module, factory_kwargs)
        return factory.create_session(config), "RaygentFactory"

    factory = _create_raygent_from_module(sdk_module)
    if config is not None:
        return factory(config, **factory_kwargs), "create_raygent"
    return factory(**factory_kwargs), "create_raygent"


def _load_sdk_module() -> object:
    try:
        return import_module("raygent_harness.sdk")
    except ModuleNotFoundError as exc:
        message = str(exc)
        if exc.name == "raygent_harness" or (
            exc.name is not None and exc.name.startswith("raygent_harness.")
        ) or "raygent_harness" in message:
            raise RaygentSDKUnavailableError(
                "raygent_harness.sdk is required for SDK factory attach. "
                "Install or expose Raygent before creating a live SDK session."
            ) from exc
        raise


def describe_runtime_identity_snapshot(
    session_or_handles: object,
) -> RuntimeIdentitySnapshotSummary:
    """Return a safe optional summary from Raygent runtime identity snapshots."""

    runtime_identity = _load_runtime_identity_module()
    if runtime_identity is None:
        return RuntimeIdentitySnapshotSummary()
    describe = getattr(runtime_identity, "describe_runtime_session", None)
    if not callable(describe):
        return RuntimeIdentitySnapshotSummary()
    try:
        options = _runtime_identity_snapshot_options(runtime_identity)
        snapshot = describe(session_or_handles, options=options)
    except Exception:
        return RuntimeIdentitySnapshotSummary()
    return _summarize_runtime_identity_snapshot(
        snapshot,
        schema_version=_optional_int(
            getattr(runtime_identity, "RUNTIME_IDENTITY_SCHEMA_VERSION", None)
        ),
    )


def _load_runtime_identity_module() -> object | None:
    try:
        return import_module("raygent_harness.services.runtime_identity")
    except ModuleNotFoundError as exc:
        message = str(exc)
        if exc.name == "raygent_harness" or (
            exc.name is not None and exc.name.startswith("raygent_harness.")
        ) or "raygent_harness" in message:
            return None
        raise


def _runtime_identity_snapshot_options(runtime_identity: object) -> object | None:
    options_factory = getattr(runtime_identity, "RuntimeIdentitySnapshotOptions", None)
    if not callable(options_factory):
        return None
    return options_factory(
        include_transcript_scope=True,
        include_tasks=True,
        include_goal_runtime=True,
        include_active_goal=False,
        max_tasks=25,
        max_supplied_items=0,
        max_descriptors=64,
    )


def _summarize_runtime_identity_snapshot(
    snapshot: object,
    *,
    schema_version: int | None,
) -> RuntimeIdentitySnapshotSummary:
    descriptors = tuple(getattr(snapshot, "descriptors", ()) or ())
    ref_values = tuple(_descriptor_ref(descriptor) for descriptor in descriptors)
    refs = tuple(ref for ref in ref_values if ref is not None)
    descriptor_kinds = tuple(
        sorted(
            {
                kind
                for ref in refs
                if (kind := _display_str(getattr(ref, "kind", None))) is not None
            }
        )
    )
    reference_ids = _selected_safe_reference_ids(refs)
    records = tuple(
        record
        for descriptor in descriptors
        if (record := _descriptor_record(descriptor)) is not None
    )
    warning_values = tuple(getattr(snapshot, "warnings", ()) or ())
    warning_keys = tuple(
        key for value in warning_values if (key := _safe_warning_key(value)) is not None
    )
    return RuntimeIdentitySnapshotSummary(
        available=True,
        session_id=_display_str(getattr(snapshot, "session_id", None)),
        descriptor_count=len(descriptors),
        descriptor_kinds=descriptor_kinds,
        schema_version=schema_version or _schema_version_from_refs(refs),
        truncated=bool(getattr(snapshot, "truncated", False)),
        warning_count=len(warning_values),
        warning_keys=warning_keys[:8],
        reference_ids=reference_ids[:8],
        records=records[:64],
    )


def _descriptor_ref(descriptor: object) -> object | None:
    ref = getattr(descriptor, "ref", None)
    return ref if ref is not None else None


def _descriptor_record(descriptor: object) -> RuntimeIdentityDescriptorRecord | None:
    ref = _descriptor_ref(descriptor)
    if ref is None:
        return None
    kind = _display_str(getattr(ref, "kind", None))
    object_id = _safe_reference_id(getattr(ref, "object_id", None))
    if kind is None or object_id is None:
        return None
    lifecycle = getattr(descriptor, "lifecycle", None)
    provenance = getattr(descriptor, "provenance", None)
    metadata = _safe_runtime_metadata(
        ("runtime_descriptor_type", _descriptor_type_name(descriptor)),
        ("runtime_ref_kind", kind),
        ("runtime_ref_id", object_id),
        ("runtime_lifecycle_category", getattr(lifecycle, "category", None)),
        ("runtime_native_status", getattr(lifecycle, "native_status", None)),
        ("runtime_source", getattr(provenance, "source", None)),
        ("runtime_session_id", getattr(ref, "runtime_session_id", None)),
        ("runtime_agent_id", getattr(ref, "agent_id", None)),
        (
            "runtime_provenance_task_id",
            _safe_reference_object_id(getattr(provenance, "task_ref", None)),
        ),
        (
            "runtime_provenance_goal_id",
            _safe_reference_object_id(getattr(provenance, "goal_ref", None)),
        ),
        (
            "runtime_provenance_tool_use_id",
            _safe_reference_object_id(getattr(provenance, "tool_use_ref", None)),
        ),
        (
            "runtime_provenance_transcript_entry_id",
            _safe_reference_object_id(
                getattr(provenance, "transcript_entry_ref", None)
            ),
        ),
        (
            "runtime_provenance_event_id",
            _safe_reference_object_id(getattr(provenance, "event_ref", None)),
        ),
        *_descriptor_specific_metadata(descriptor),
    )
    return RuntimeIdentityDescriptorRecord(
        descriptor_type=_descriptor_type_name(descriptor),
        kind=kind,
        object_id=object_id,
        session_id=_display_str(getattr(ref, "session_id", None)),
        runtime_session_id=_display_str(getattr(ref, "runtime_session_id", None)),
        agent_id=_display_str(getattr(ref, "agent_id", None)),
        lifecycle_category=_display_str(getattr(lifecycle, "category", None)),
        native_status=_display_str(getattr(lifecycle, "native_status", None)),
        source=_display_str(getattr(provenance, "source", None)),
        metadata=metadata,
    )


def _descriptor_type_name(descriptor: object) -> str:
    name = type(descriptor).__name__
    if name.endswith("Descriptor"):
        name = name[: -len("Descriptor")]
    if not name:
        return "runtime_object"
    normalized = []
    for index, char in enumerate(name):
        if index > 0 and char.isupper():
            normalized.append("_")
        normalized.append(char.lower())
    return "".join(normalized)


def _safe_reference_object_id(ref: object | None) -> str | None:
    if ref is None:
        return None
    return _safe_reference_id(getattr(ref, "object_id", None))


def _descriptor_specific_metadata(descriptor: object) -> RuntimeMetadata:
    descriptor_type = _descriptor_type_name(descriptor)
    if descriptor_type == "session":
        return _safe_runtime_metadata(
            ("cwd_path_present", getattr(descriptor, "cwd_path_present", None)),
            (
                "transcript_path_present",
                getattr(descriptor, "transcript_path_present", None),
            ),
            (
                "output_dir_path_present",
                getattr(descriptor, "output_dir_path_present", None),
            ),
            ("task_store_present", getattr(descriptor, "task_store_present", None)),
            (
                "task_output_store_present",
                getattr(descriptor, "task_output_store_present", None),
            ),
            (
                "transcript_store_present",
                getattr(descriptor, "transcript_store_present", None),
            ),
            ("observability_present", getattr(descriptor, "observability_present", None)),
            (
                "goal_runtime_attached",
                getattr(descriptor, "goal_runtime_attached", None),
            ),
        )
    if descriptor_type == "task":
        provenance = getattr(descriptor, "provenance", None)
        return _safe_runtime_metadata(
            ("task_type", getattr(descriptor, "task_type", None)),
            (
                "tool_use_id",
                _safe_reference_object_id(getattr(provenance, "tool_use_ref", None))
                or _safe_reference_id(getattr(descriptor, "tool_use_id", None)),
            ),
            (
                "output_file_present",
                getattr(descriptor, "output_file_present", None),
            ),
            (
                "output_reference_present",
                getattr(descriptor, "output_reference_present", None),
            ),
        )
    if descriptor_type == "task_output":
        provenance = getattr(descriptor, "provenance", None)
        return _safe_runtime_metadata(
            (
                "task_id",
                _safe_reference_object_id(getattr(provenance, "task_ref", None))
                or _safe_reference_id(
                    getattr(_descriptor_ref(descriptor), "object_id", None)
                ),
            ),
            ("store_kind", getattr(descriptor, "store_kind", None)),
            ("path_present", getattr(descriptor, "path_present", None)),
            ("bytes_total", getattr(descriptor, "bytes_total", None)),
            ("start_offset", getattr(descriptor, "start_offset", None)),
            ("bytes_read", getattr(descriptor, "bytes_read", None)),
            ("next_offset", getattr(descriptor, "next_offset", None)),
            ("truncated_before", getattr(descriptor, "truncated_before", None)),
            ("truncated_after", getattr(descriptor, "truncated_after", None)),
        )
    if descriptor_type == "goal":
        pending_task_ids = tuple(getattr(descriptor, "pending_task_ids", ()) or ())
        artifact_refs = tuple(getattr(descriptor, "artifact_refs", ()) or ())
        return _safe_runtime_metadata(
            ("native_goal_status", getattr(descriptor, "native_goal_status", None)),
            ("turn_count", getattr(descriptor, "turn_count", None)),
            ("tokens_used", getattr(descriptor, "tokens_used", None)),
            ("pending_task_count", len(pending_task_ids)),
            ("artifact_count", len(artifact_refs)),
        )
    if descriptor_type == "artifact":
        return _safe_runtime_metadata(
            ("artifact_kind", getattr(descriptor, "artifact_kind", None)),
            ("uri_present", getattr(descriptor, "uri_present", None)),
            ("metadata_only", getattr(descriptor, "metadata_only", None)),
        )
    if descriptor_type == "event":
        return _safe_runtime_metadata(
            ("event_type", getattr(descriptor, "event_type", None)),
            ("sequence", getattr(descriptor, "sequence", None)),
            ("event_source", getattr(descriptor, "event_source", None)),
            ("content_policy", getattr(descriptor, "content_policy", None)),
            ("data_present", getattr(descriptor, "data_present", None)),
        )
    if descriptor_type == "transcript_entry":
        return _safe_runtime_metadata(
            ("entry_type", getattr(descriptor, "entry_type", None)),
            ("role", getattr(descriptor, "role", None)),
            ("source_path_present", getattr(descriptor, "source_path_present", None)),
            ("is_sidechain", getattr(descriptor, "is_sidechain", None)),
            (
                "message_fields_present",
                getattr(descriptor, "message_fields_present", None),
            ),
        )
    if descriptor_type == "recovery":
        return _safe_runtime_metadata(
            (
                "transcript_path_present",
                getattr(descriptor, "transcript_path_present", None),
            ),
            ("warning_count", getattr(descriptor, "warning_count", None)),
            (
                "restored_route_count",
                getattr(descriptor, "restored_route_count", None),
            ),
            (
                "task_output_status_count",
                getattr(descriptor, "task_output_status_count", None),
            ),
            (
                "improvement_chain_status",
                getattr(descriptor, "improvement_chain_status", None),
            ),
        )
    return ()


def _schema_version_from_refs(refs: Sequence[object]) -> int | None:
    for ref in refs:
        value = _optional_int(getattr(ref, "schema_version", None))
        if value is not None:
            return value
    return None


def _selected_safe_reference_ids(refs: Sequence[object]) -> tuple[str, ...]:
    values: list[str] = []
    seen: set[str] = set()
    for ref in refs:
        kind = _display_str(getattr(ref, "kind", None))
        object_id = _safe_reference_id(getattr(ref, "object_id", None))
        if kind is None or object_id is None:
            continue
        label = f"{kind}:{object_id}"
        if label in seen:
            continue
        seen.add(label)
        values.append(label)
    return tuple(values)


def _safe_reference_id(value: object) -> str | None:
    text = _display_str(value)
    if text is None:
        return None
    lowered = text.casefold()
    if len(text) > 80 or "://" in text or "/" in text or "\\" in text:
        return None
    if any(
        marker in lowered
        for marker in ("token", "secret", "api_key", "api-key", "apikey", "password")
    ):
        return None
    if any(char.isspace() for char in text):
        return None
    return text


def _safe_warning_key(value: object) -> str | None:
    text = _display_str(value)
    if text is None or len(text) > 80:
        return None
    if not all(char.isalnum() or char in {"_", "-", "."} for char in text):
        return None
    return text


def _create_raygent_from_module(sdk_module: object) -> RaygentCreateFactory:
    factory = getattr(sdk_module, "create_raygent", None)
    if not callable(factory):
        raise RaygentSDKUnavailableError(
            "raygent_harness.sdk does not expose callable create_raygent(...)."
        )
    return factory


def _create_raygent_factory(sdk_module: object) -> object | None:
    factory = getattr(sdk_module, "RaygentFactory", None)
    if not callable(factory):
        return None
    try:
        instance = factory()
    except Exception:
        return None
    if not callable(getattr(instance, "create_session", None)):
        return None
    return instance


def _build_factory_config(
    sdk_module: object,
    factory_kwargs: Mapping[str, object],
) -> object:
    config_factory = getattr(sdk_module, "RaygentFactoryConfig", None)
    model_options_factory = getattr(sdk_module, "RaygentModelOptions", None)
    session_options_factory = getattr(sdk_module, "RaygentSessionOptions", None)
    tool_options_factory = getattr(sdk_module, "RaygentToolOptions", None)
    context_options_factory = getattr(sdk_module, "RaygentContextOptions", None)
    permission_options_factory = getattr(sdk_module, "RaygentPermissionOptions", None)

    if not callable(config_factory):
        raise RaygentSDKUnavailableError(
            "raygent_harness.sdk does not expose RaygentFactoryConfig."
        )
    if not all(
        callable(factory)
        for factory in (
            model_options_factory,
            session_options_factory,
            tool_options_factory,
            context_options_factory,
            permission_options_factory,
        )
    ):
        return config_factory(**dict(factory_kwargs))

    kwargs = dict(factory_kwargs)
    model_options = kwargs.pop("model_options", None)
    session_options = kwargs.pop("session_options", None)
    tool_options = kwargs.pop("tool_options", None)
    context_options = kwargs.pop("context_options", None)
    permission_options = kwargs.pop("permission_options", None)
    provider = kwargs.pop("provider", None)
    model = kwargs.pop("model", None)
    cwd = kwargs.pop("cwd", ".")
    session_id = kwargs.pop("session_id", None)
    tools = kwargs.pop("tools", "none")
    context = kwargs.pop("context", "none")
    tool_profile_options = kwargs.pop("tool_profile_options", None)
    permission_context = kwargs.pop("permission_context", None)
    permission_handler = kwargs.pop("permission_handler", None)
    if (
        permission_handler is not None
        and _nested_attr(permission_options, "handler") is not None
    ):
        raise ValueError("RaygentFactoryConfig already has a permission handler.")

    return config_factory(
        model_options=model_options
        or model_options_factory(
            provider=provider,
            model=model,
        ),
        session_options=session_options
        or session_options_factory(
            cwd=cwd,
            session_id=session_id,
        ),
        tool_options=tool_options
        or tool_options_factory(
            tools=tools,
            profile_options=tool_profile_options,
        ),
        context_options=context_options
        or context_options_factory(
            context=context,
        ),
        permission_options=permission_options
        or permission_options_factory(
            context=permission_context,
        ),
        permission_handler=permission_handler,
        **kwargs,
    )


def _factory_inputs_with_permission_handler(
    config: object | None,
    factory_kwargs: Mapping[str, object],
    *,
    permission_handler: object | None,
) -> tuple[object | None, dict[str, object]]:
    kwargs = dict(factory_kwargs)
    if permission_handler is None:
        return config, kwargs
    if config is None:
        kwargs["permission_handler"] = permission_handler
        return None, kwargs
    if kwargs:
        raise ValueError(
            "Pass either RaygentFactoryConfig or keyword factory options, not both."
        )
    if (
        getattr(config, "permission_handler", None) is not None
        or _nested_attr(config, "permission_options", "handler") is not None
    ):
        raise ValueError("RaygentFactoryConfig already has a permission_handler.")
    if not is_dataclass(config) or not hasattr(config, "permission_handler"):
        raise TypeError(
            "permission_responder with config requires a RaygentFactoryConfig-like "
            "dataclass exposing permission_handler."
        )
    return replace(config, permission_handler=permission_handler), kwargs


def _config_session_id(config: object | None) -> str | None:
    if config is None:
        return None
    return _str(getattr(config, "session_id", None))


def _nested_attr(value: object, *names: str) -> Any:
    current = value
    for name in names:
        current = getattr(current, name, None)
        if current is None:
            return None
    return current


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _display_str(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def _task_count(task_store: object | None) -> int | None:
    tasks = getattr(task_store, "tasks", None)
    if isinstance(tasks, Mapping):
        return len(tasks)
    if isinstance(tasks, Sequence) and not isinstance(tasks, str | bytes):
        return len(tasks)
    return None


def _safe_runtime_metadata(*items: tuple[str, object]) -> RuntimeMetadata:
    return tuple(
        (key, value)
        for key, value in items
        if isinstance(value, str | int | float | bool) or value is None
    )


def _csv(values: Sequence[str]) -> str | None:
    return ",".join(values) if values else None
