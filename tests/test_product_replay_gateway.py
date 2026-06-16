from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TaskOrWorkerSummary,
    TimelineEvent,
)
from raygent_tui.product import (
    artifact_summary_to_event,
    build_shell_state,
    event_to_dict,
    export_summary_to_events,
    object_detail_for_id,
    replay_workspace_to_events,
    replay_session_to_events,
    session_discovery_to_events,
    search_shell_state,
    task_output_reference_to_event,
    transcript_search_result_to_events,
    transcript_events,
)


class ProductReplayGatewayTests(unittest.TestCase):
    def test_replay_session_maps_transcript_artifacts_and_decisions(self) -> None:
        session = OperatorSession(
            summary=SessionSummary(
                id="sess-replay",
                source="replay",
                label="Replay run",
                cwd="/repo",
                mode="default",
                message_count=2,
                stream_event_count=1,
            ),
            timeline=(
                TimelineEvent(
                    id="user-1",
                    kind="message.user",
                    title="User",
                    detail="summarize the repo",
                ),
                TimelineEvent(
                    id="assistant-1",
                    kind="message.assistant",
                    title="Assistant",
                    detail="I found one artifact.",
                ),
                TimelineEvent(
                    id="artifact-evt",
                    kind="stream_event",
                    title="Stream artifact_created",
                    detail="planned diff",
                    debug={
                        "event": {
                            "type": "artifact_created",
                            "artifact_id": "artifact-1",
                            "kind": "diff",
                            "description": "planned diff",
                            "uri": "raygent://artifact/1",
                            "path": "/missing/raw-diff.json",
                            "content": "raw diff body",
                            "output": "raw command output",
                            "metadata": {
                                "line_count": 8,
                                "content": "raw metadata body",
                                "api_key": "secret-token",
                            },
                        }
                    },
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

        events = replay_session_to_events(session, seq_start=10)
        payloads = tuple(event_to_dict(event) for event in events)

        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertEqual(payloads[0]["seq"], 10)
        self.assertEqual(payloads[0]["repo"], "/repo")
        self.assertEqual(payloads[1]["type"], "session.info")
        self.assertEqual(
            tuple(event.type for event in transcript_events(events)),
            ("message.user", "assistant.result"),
        )
        artifact = next(
            payload for payload in payloads if payload["type"] == "artifact.available"
        )
        self.assertEqual(artifact["artifact_id"], "artifact-1")
        self.assertEqual(artifact["kind"], "diff")
        self.assertEqual(artifact["path"], "/missing/raw-diff.json")
        self.assertEqual(artifact["metadata"]["line_count"], 8)
        permission = next(
            payload for payload in payloads if payload["type"] == "permission.request"
        )
        self.assertEqual(permission["tool_name"], "Write")

        rendered = json.dumps(payloads, sort_keys=True)
        self.assertNotIn("raw diff body", rendered)
        self.assertNotIn("raw command output", rendered)
        self.assertNotIn("raw metadata body", rendered)
        self.assertNotIn("secret-token", rendered)

    def test_replay_session_maps_task_summaries_to_runtime_objects(self) -> None:
        events = replay_session_to_events(
            OperatorSession(
                summary=SessionSummary(
                    id="sess-replay",
                    source="replay",
                    label="Replay run",
                    cwd="/repo",
                ),
                tasks=(
                    TaskOrWorkerSummary(
                        id="task-1",
                        label="Collect evidence",
                        state="completed",
                        kind="task",
                        detail="background work done",
                        source_id="evt-task",
                    ),
                ),
            )
        )
        payloads = tuple(event_to_dict(event) for event in events)
        shell_state = build_shell_state(events)

        runtime = next(
            payload for payload in payloads if payload["type"] == "runtime.object"
        )
        self.assertEqual(runtime["object_kind"], "task")
        self.assertEqual(runtime["object_id"], "task-1")
        self.assertEqual(tuple(row.task_id for row in shell_state.tasks), ("task-1",))
        self.assertEqual(shell_state.tasks[0].state, "completed")

    def test_replay_task_summaries_keep_same_display_id_per_session(self) -> None:
        first = OperatorSession(
            summary=SessionSummary(id="replay-one", source="replay"),
            tasks=(
                TaskOrWorkerSummary(
                    id="task-1",
                    label="first task",
                    state="completed",
                    kind="task",
                ),
            ),
        )
        second = OperatorSession(
            summary=SessionSummary(id="replay-two", source="replay"),
            tasks=(
                TaskOrWorkerSummary(
                    id="task-1",
                    label="second task",
                    state="running",
                    kind="task",
                ),
            ),
        )

        state = build_shell_state(
            (
                *replay_session_to_events(first, seq_start=1),
                *replay_session_to_events(second, seq_start=50),
            )
        )

        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in state.tasks),
            ("replay-one", "replay-two"),
        )
        self.assertNotEqual(state.tasks[0].object_key, state.tasks[1].object_key)
        self.assertIsNone(object_detail_for_id(state, "task-1"))

    def test_gateway_logs_do_not_enter_shell_transcript(self) -> None:
        session = OperatorSession(
            summary=SessionSummary(id="sess-log", source="replay"),
            timeline=(
                TimelineEvent(
                    id="runtime-1",
                    kind="runtime_event",
                    title="Runtime heartbeat",
                    detail="rpc heartbeat",
                ),
            ),
        )

        state = build_shell_state(replay_session_to_events(session))

        self.assertEqual(state.transcript, ())
        self.assertEqual(state.diagnostic_count, 1)
        self.assertIn("runtime_event: rpc heartbeat", state.inspector_lines)

    def test_export_summary_maps_safe_artifacts(self) -> None:
        events = export_summary_to_events(
            {
                "schema": "raygent_tui.session_export.v1",
                "type": "session",
                "session": {
                    "id": "sess-export",
                    "label": "Exported run",
                    "cwd": "/repo",
                    "mode": "default",
                },
                "artifacts": [
                    {
                        "id": "pytest-summary",
                        "kind": "test_result",
                        "description": "pytest summary",
                        "uri": "raygent://artifact/pytest",
                        "metadata": {
                            "passed": 9,
                            "failed": 1,
                            "output": "raw pytest output",
                        },
                    }
                ],
            },
            seq_start=30,
        )
        payloads = tuple(event_to_dict(event) for event in events)

        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertEqual(payloads[1]["type"], "session.info")
        self.assertEqual(payloads[1]["metadata"]["index_source"], "export.summary")
        self.assertEqual(payloads[1]["metadata"]["artifact_count"], 1)
        artifact = next(
            payload for payload in payloads if payload["type"] == "artifact.available"
        )
        self.assertEqual(artifact["artifact_id"], "pytest-summary")
        self.assertEqual(artifact["metadata"]["failed"], 1)
        self.assertNotIn("output", artifact["metadata"])

    def test_artifact_summary_rejects_raw_content_metadata(self) -> None:
        event = artifact_summary_to_event(
            {
                "id": "artifact-1",
                "kind": "task_output",
                "description": "task summary",
                "metadata": {
                    "status": "ready",
                    "body": "raw body",
                    "prompt": "hidden prompt",
                    "token": "hidden token",
                    "safe_count": 3,
                },
            },
            session_id="sess-export",
            seq=1,
        )

        self.assertIsNotNone(event)
        assert event is not None
        payload = event_to_dict(event)
        self.assertEqual(payload["metadata"], {"safe_count": 3, "status": "ready"})

    def test_task_output_artifacts_keep_task_and_artifact_keys_by_session(self) -> None:
        first = artifact_summary_to_event(
            {
                "id": "shared-output",
                "kind": "task_output",
                "description": "first task output",
                "metadata": {"task_id": "task-1", "line_count": 4},
            },
            session_id="session-one",
            seq=1,
        )
        second = artifact_summary_to_event(
            {
                "id": "shared-output",
                "kind": "task_output",
                "description": "second task output",
                "metadata": {"task_id": "task-1", "line_count": 8},
            },
            session_id="session-two",
            seq=10,
        )
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        assert first is not None
        assert second is not None

        state = build_shell_state((first, second))

        self.assertEqual(
            tuple(row.artifact_id for row in state.artifacts),
            ("shared-output", "shared-output"),
        )
        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1", "task-1"))
        self.assertEqual(
            tuple(row.session_id for row in state.tasks),
            ("session-one", "session-two"),
        )
        self.assertNotEqual(state.artifacts[0].object_key, state.artifacts[1].object_key)
        self.assertNotEqual(state.tasks[0].object_key, state.tasks[1].object_key)
        self.assertNotEqual(state.artifacts[0].object_key, state.tasks[0].object_key)
        self.assertIsNone(object_detail_for_id(state, "shared-output"))
        self.assertIsNone(object_detail_for_id(state, "task-1"))

    def test_task_output_reference_maps_safe_metadata_without_default_body(self) -> None:
        event = task_output_reference_to_event(
            SimpleNamespace(
                task_id="task-1",
                path="/repo/.raygent/tasks/session/tasks/task-1.output",
                store_kind="filesystem",
            ),
            session_id="sess-output",
            seq=50,
            read_result=SimpleNamespace(
                task_id="task-1",
                content=b"raw output body with secret-token",
                start_offset=20,
                bytes_read=64,
                bytes_total=256,
                next_offset=84,
                truncated_before=True,
                truncated_after=True,
            ),
        )

        self.assertIsNotNone(event)
        assert event is not None
        payload = event_to_dict(event)
        state = build_shell_state((event,))
        rendered = json.dumps(payload, sort_keys=True)

        self.assertEqual(payload["type"], "artifact.available")
        self.assertEqual(payload["kind"], "task_output")
        self.assertEqual(payload["artifact_id"], "task-output-task-1")
        self.assertEqual(payload["owner_id"], "task-1")
        self.assertEqual(payload["status"], "truncated")
        self.assertEqual(payload["metadata"]["task_id"], "task-1")
        self.assertEqual(payload["metadata"]["bytes_total"], 256)
        self.assertEqual(payload["metadata"]["truncated_before"], True)
        self.assertNotIn("preview", payload["metadata"])
        self.assertNotIn("raw output body", rendered)
        self.assertNotIn("secret-token", rendered)
        self.assertEqual(
            tuple(row.artifact_id for row in state.artifacts),
            ("task-output-task-1",),
        )
        self.assertEqual(tuple(row.task_id for row in state.tasks), ("task-1",))
        self.assertEqual(state.tasks[0].source_id, "task-output-task-1")

    def test_task_output_reference_preview_is_explicit_bounded_and_redacted(self) -> None:
        event = task_output_reference_to_event(
            SimpleNamespace(task_id="task-2", store_kind="filesystem"),
            session_id="sess-output",
            seq=51,
            read_result=SimpleNamespace(
                task_id="task-2",
                content=b"hello world " * 20,
                start_offset=0,
                bytes_read=240,
                bytes_total=240,
                next_offset=240,
                truncated_before=False,
                truncated_after=False,
            ),
            include_preview=True,
            max_preview_chars=30,
        )
        sensitive = task_output_reference_to_event(
            SimpleNamespace(task_id="task-3", store_kind="filesystem"),
            session_id="sess-output",
            seq=52,
            read_result=SimpleNamespace(
                task_id="task-3",
                content=b"api_key=secret-value",
                start_offset=0,
                bytes_read=20,
                bytes_total=20,
                next_offset=20,
                truncated_before=False,
                truncated_after=False,
            ),
            include_preview=True,
        )

        self.assertIsNotNone(event)
        self.assertIsNotNone(sensitive)
        assert event is not None
        assert sensitive is not None
        payload = event_to_dict(event)
        sensitive_payload = event_to_dict(sensitive)
        rendered_sensitive = json.dumps(sensitive_payload, sort_keys=True)

        self.assertLessEqual(len(payload["metadata"]["preview"]), 30)
        self.assertTrue(payload["metadata"]["preview_truncated"])
        self.assertFalse(payload["metadata"]["preview_redacted"])
        self.assertTrue(sensitive_payload["metadata"]["preview_redacted"])
        self.assertNotIn("preview", sensitive_payload["metadata"])
        self.assertNotIn("secret-value", rendered_sensitive)

    def test_transcript_search_result_maps_to_safe_activity_rows(self) -> None:
        result = SimpleNamespace(
            matches=(
                SimpleNamespace(
                    session_id="sess-search",
                    entry_id="entry-1",
                    role="assistant",
                    snippet="needle " + ("bounded text " * 80),
                    score=12,
                    order=1,
                    created_at=42.5,
                    runtime_session_id="runtime-1",
                    agent_id="agent-1",
                    is_sidechain=True,
                    source_path="/repo/.raygent/transcripts/sess-search.jsonl",
                    snippet_truncated=False,
                    raw_payload={"secret": "do not expose"},
                    message={"content": "full raw message"},
                ),
            ),
            warnings=("line 7: malformed transcript entry",),
            scopes_searched=(
                SimpleNamespace(
                    session_id="sess-search",
                    runtime_session_id="runtime-1",
                    agent_id="agent-1",
                    is_sidechain=True,
                ),
            ),
            scanned_entry_count=8,
            matched_entry_count=3,
            dropped_match_count=2,
            truncated=True,
            read_stats=(
                SimpleNamespace(
                    total_lines_scanned=12,
                    decoded_entries=10,
                    entries_retained=9,
                    entries_skipped_before_active_compact_boundary=1,
                    used_precompact_skip=True,
                    used_full_read_fallback=False,
                ),
            ),
        )

        events = transcript_search_result_to_events(result, seq_start=70)
        payloads = tuple(event_to_dict(event) for event in events)
        match = next(
            payload
            for payload in payloads
            if payload["type"] == "transcript.search.match"
        )
        state = build_shell_state(events)
        search = search_shell_state(state, "needle")

        self.assertEqual(payloads[0]["type"], "gateway.ready")
        self.assertIn("transcript.search", payloads[0]["capabilities"])
        self.assertEqual(match["session_id"], "sess-search")
        self.assertEqual(match["match_id"], "entry-1")
        self.assertEqual(match["runtime_session_id"], "runtime-1")
        self.assertEqual(match["agent_id"], "agent-1")
        self.assertTrue(match["is_sidechain"])
        self.assertTrue(match["snippet_truncated"])
        self.assertLessEqual(len(match["snippet"]), 320)
        self.assertEqual(tuple(row.text for row in state.transcript), ())
        self.assertIn("search: assistant", tuple(row.label for row in state.activity))
        self.assertIn(
            "transcript.search.warning.1",
            tuple(row.source for row in state.diagnostics),
        )
        self.assertGreaterEqual(search.match_count, 1)

        detail = object_detail_for_id(state, "entry-1")
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertIn("snippet: needle", "\n".join(detail.lines))
        rendered = json.dumps(payloads, sort_keys=True)
        self.assertNotIn("raw_payload", rendered)
        self.assertNotIn("full raw message", rendered)
        self.assertNotIn("do not expose", rendered)

    def test_transcript_search_result_without_matches_uses_scope_session(self) -> None:
        events = transcript_search_result_to_events(
            SimpleNamespace(
                matches=(),
                warnings=(),
                scopes_searched=(SimpleNamespace(session_id="sess-empty"),),
                scanned_entry_count=2,
                matched_entry_count=0,
                dropped_match_count=0,
                truncated=False,
                read_stats=(),
            )
        )
        state = build_shell_state(events)

        self.assertEqual(events[0].session_id, "sess-empty")
        self.assertEqual(state.transcript, ())
        self.assertIn("Transcript search complete", state.status)

    def test_session_discovery_maps_rows_without_reading_transcripts(self) -> None:
        events = session_discovery_to_events(
            SessionDiscovery(
                base_dir=Path("/repo/.raygent/transcripts"),
                sessions=(
                    DiscoveredSession(
                        summary=SessionSummary(
                            id="sess-1",
                            source="replay",
                            label="Session one",
                            cwd="/repo",
                            mode="default",
                        ),
                        transcript_path=Path("/repo/.raygent/transcripts/session.jsonl"),
                        warnings=("line 3: malformed JSON",),
                    ),
                ),
                warnings=("scan warning",),
            )
        )
        payloads = tuple(event_to_dict(event) for event in events)

        self.assertEqual(payloads[0]["session_id"], "session-index")
        session_info = next(
            payload for payload in payloads if payload["type"] == "session.info"
        )
        self.assertEqual(session_info["metadata"]["index_source"], "replay.discovery")
        self.assertEqual(
            session_info["metadata"]["transcript_path"],
            "/repo/.raygent/transcripts/session.jsonl",
        )
        self.assertEqual(session_info["metadata"]["warning_count"], 1)
        self.assertIn("gateway.log", tuple(payload["type"] for payload in payloads))
        self.assertIn(
            "/repo/.raygent/transcripts/session.jsonl",
            tuple(str(payload.get("detail", "")) for payload in payloads),
        )

    def test_replay_workspace_opens_selected_session(self) -> None:
        with tempfile_directory() as tmpdir:
            transcript_path = tmpdir / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    json.dumps(entry, sort_keys=True)
                    for entry in (
                        {
                            "type": "session_metadata",
                            "entry_id": "meta",
                            "session_id": "sess-open",
                            "created_at": 1.0,
                            "label": "Replay open",
                            "cwd": "/repo",
                            "mode": "default",
                        },
                        {
                            "type": "message",
                            "entry_id": "user",
                            "session_id": "sess-open",
                            "created_at": 2.0,
                            "message": {
                                "role": "user",
                                "content": "inspect this replay",
                            },
                        },
                        {
                            "type": "stream_event",
                            "entry_id": "artifact",
                            "session_id": "sess-open",
                            "created_at": 3.0,
                            "event": {
                                "type": "artifact_created",
                                "artifact_id": "artifact-1",
                                "kind": "diff",
                                "description": "planned diff",
                                "content": "raw diff body",
                                "metadata": {
                                    "line_count": 4,
                                    "api_key": "secret-token",
                                },
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )
            discovery = SessionDiscovery(
                base_dir=tmpdir,
                sessions=(
                    DiscoveredSession(
                        summary=SessionSummary(
                            id="sess-open",
                            source="replay",
                            label="Replay open",
                            cwd="/repo",
                            mode="default",
                        ),
                        transcript_path=transcript_path,
                    ),
                ),
            )

            events = replay_workspace_to_events(
                discovery,
                selected_session_id="sess-open",
            )

        state = build_shell_state(events)
        rendered = json.dumps(tuple(event_to_dict(event) for event in events))
        self.assertEqual(state.session_id, "sess-open")
        self.assertEqual(state.title, "Replay open")
        self.assertEqual(tuple(row.session_id for row in state.sessions), ("sess-open",))
        self.assertEqual(state.sessions[0].kind, "replay")
        self.assertEqual(state.sessions[0].status, "replay")
        self.assertEqual(tuple(row.text for row in state.transcript), ("inspect this replay",))
        self.assertIn("artifact: diff", tuple(row.label for row in state.activity))
        self.assertNotIn("raw diff body", rendered)
        self.assertNotIn("secret-token", rendered)

    def test_replay_workspace_missing_selection_is_safe_status(self) -> None:
        events = replay_workspace_to_events(
            SessionDiscovery(base_dir=Path("/missing")),
            selected_session_id="missing-session",
        )

        state = build_shell_state(events)

        self.assertEqual(state.session_id, "session-index")
        self.assertEqual(state.transcript, ())
        self.assertEqual(state.status, "Replay session not found")
        self.assertIn("replay.workspace", tuple(row.source for row in state.diagnostics))

    def test_replay_workspace_preserves_parser_warnings_as_diagnostics(self) -> None:
        with tempfile_directory() as tmpdir:
            transcript_path = tmpdir / "session.jsonl"
            transcript_path.write_text(
                "\n".join(
                    (
                        "{not json",
                        json.dumps(
                            {
                                "type": "message",
                                "entry_id": "user",
                                "session_id": "sess-warn",
                                "message": {
                                    "role": "user",
                                    "content": "still opens",
                                },
                            },
                            sort_keys=True,
                        ),
                    )
                ),
                encoding="utf-8",
            )
            discovery = SessionDiscovery(
                base_dir=tmpdir,
                sessions=(
                    DiscoveredSession(
                        summary=SessionSummary(id="sess-warn", source="replay"),
                        transcript_path=transcript_path,
                    ),
                ),
            )

            state = build_shell_state(
                replay_workspace_to_events(
                    discovery,
                    selected_session_id="sess-warn",
                )
            )

        self.assertEqual(tuple(row.text for row in state.transcript), ("still opens",))
        self.assertGreaterEqual(state.diagnostic_count, 1)
        self.assertIn("malformed JSON", "\n".join(state.inspector_lines))


class tempfile_directory:
    def __enter__(self) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        return Path(self._tmp.__enter__())

    def __exit__(self, *args: object) -> object:
        return self._tmp.__exit__(*args)


if __name__ == "__main__":
    unittest.main()
