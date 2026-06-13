from __future__ import annotations

import json
import unittest
from pathlib import Path

from raygent_tui.adapters.discovery import DiscoveredSession, SessionDiscovery
from raygent_tui.domain import (
    DecisionSummary,
    OperatorSession,
    SessionSummary,
    TimelineEvent,
)
from raygent_tui.product import (
    artifact_summary_to_event,
    build_shell_state,
    event_to_dict,
    export_summary_to_events,
    replay_session_to_events,
    session_discovery_to_events,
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
        self.assertIn("session.info", tuple(payload["type"] for payload in payloads))
        self.assertIn("gateway.log", tuple(payload["type"] for payload in payloads))
        self.assertIn(
            "/repo/.raygent/transcripts/session.jsonl",
            tuple(str(payload.get("detail", "")) for payload in payloads),
        )


if __name__ == "__main__":
    unittest.main()
