from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from raygent_tui.adapters.discovery import discover_transcript_sessions
from raygent_tui.adapters.replay import (
    read_raygent_task_output_range,
    read_raygent_task_output_tail,
    search_raygent_transcripts,
)
from raygent_tui.render import render_session_list


def _write_jsonl(path: Path, entries: tuple[dict[str, object], ...]) -> None:
    path.write_text(
        "\n".join(json.dumps(entry, sort_keys=True) for entry in entries),
        encoding="utf-8",
    )


class SessionDiscoveryTests(unittest.TestCase):
    def test_scans_top_level_parent_transcripts_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "parent.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-parent",
                        "created_at": 1.0,
                        "label": "Parent run",
                        "cwd": "/repo",
                        "mode": "default",
                    },
                    {
                        "type": "message",
                        "entry_id": "parent-msg",
                        "session_id": "sess-parent",
                        "created_at": 2.0,
                        "message": {"role": "assistant", "content": "working"},
                    },
                ),
            )
            sidechain = root / "parent" / "subagents"
            sidechain.mkdir(parents=True)
            _write_jsonl(
                sidechain / "agent-agent-a.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "side-msg",
                        "session_id": "sess-sidechain",
                        "agent_id": "agent-a",
                        "created_at": 3.0,
                        "message": {"role": "assistant", "content": "nested"},
                    },
                ),
            )

            discovery = discover_transcript_sessions(root)

        self.assertEqual([item.summary.id for item in discovery.sessions], ["sess-parent"])
        self.assertEqual(discovery.sessions[0].summary.sidechain_agent_ids, ("agent-a",))
        self.assertEqual(discovery.warnings, ())

    def test_falls_back_to_sidechain_filename_when_agent_id_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "parent.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "parent-msg",
                        "session_id": "sess-parent",
                        "created_at": 1.0,
                        "message": {"role": "user", "content": "parent"},
                    },
                ),
            )
            sidechain = root / "parent" / "subagents"
            sidechain.mkdir(parents=True)
            (sidechain / "agent-safe-agent.jsonl").write_text("not-json\n", encoding="utf-8")

            discovery = discover_transcript_sessions(root)

        self.assertEqual(discovery.sessions[0].summary.sidechain_agent_ids, ("safe-agent",))

    def test_orders_sessions_by_updated_time_descending_then_session_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "late.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "late",
                        "session_id": "sess-late",
                        "created_at": 10.0,
                        "message": {"role": "user", "content": "late"},
                    },
                ),
            )
            _write_jsonl(
                root / "same-b.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "b",
                        "session_id": "sess-b",
                        "created_at": 5.0,
                        "message": {"role": "user", "content": "b"},
                    },
                ),
            )
            _write_jsonl(
                root / "same-a.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "a",
                        "session_id": "sess-a",
                        "created_at": 5.0,
                        "message": {"role": "user", "content": "a"},
                    },
                ),
            )

            discovery = discover_transcript_sessions(root)

        self.assertEqual(
            [item.summary.id for item in discovery.sessions],
            ["sess-late", "sess-a", "sess-b"],
        )

    def test_handles_missing_empty_and_malformed_transcript_dirs_without_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            missing = discover_transcript_sessions(root / "missing")
            self.assertEqual(missing.sessions, ())
            self.assertEqual(missing.warnings, ())

            (root / "empty.jsonl").write_text("", encoding="utf-8")
            (root / "malformed.jsonl").write_text("not-json\n", encoding="utf-8")
            _write_jsonl(
                root / "valid-with-warning.jsonl",
                (
                    {
                        "type": "message",
                        "entry_id": "valid",
                        "session_id": "sess-valid",
                        "created_at": 1.0,
                        "message": {"role": "user", "content": "valid"},
                    },
                ),
            )
            with (root / "valid-with-warning.jsonl").open("a", encoding="utf-8") as stream:
                stream.write("\nnot-json\n")

            discovery = discover_transcript_sessions(root)

        self.assertEqual([item.summary.id for item in discovery.sessions], ["sess-valid"])
        self.assertEqual(discovery.sessions[0].summary.warning_count, 1)
        self.assertIn("empty.jsonl: no sessions found", discovery.warnings)
        self.assertIn("malformed.jsonl: no sessions found", discovery.warnings)

    def test_handles_scan_errors_without_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with patch.object(Path, "iterdir", side_effect=OSError("permission denied")):
                discovery = discover_transcript_sessions(root)

        self.assertEqual(discovery.sessions, ())
        self.assertEqual(
            discovery.warnings,
            ("could not scan transcript directory: permission denied",),
        )

    def test_renders_compact_workspace_session_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_jsonl(
                root / "session.jsonl",
                (
                    {
                        "type": "session_metadata",
                        "entry_id": "meta",
                        "session_id": "sess-1",
                        "created_at": 1.0,
                        "label": "Operator run",
                        "cwd": "/repo",
                        "mode": "debug",
                    },
                    {
                        "type": "message",
                        "entry_id": "msg",
                        "session_id": "sess-1",
                        "created_at": 2.0,
                        "message": {"role": "user", "content": "start"},
                    },
                ),
            )

            output = render_session_list(discover_transcript_sessions(root), width=120)

        self.assertIn("RAYGENT SESSIONS", output)
        self.assertIn("Session: Operator run [sess-1]", output)
        self.assertIn("Context: mode=debug, cwd=/repo", output)
        self.assertIn("Times: started=1, updated=2", output)
        self.assertIn("Counts: 1 messages, 0 compactions, 0 stream events, 0 warnings", output)
        self.assertIn("Path:", output)

    def test_lazy_raygent_transcript_search_adapter_builds_bounded_request(self) -> None:
        transcript_module = ModuleType("raygent_harness.services.transcript")
        requests: list[object] = []

        class FakeTranscriptSearchScope:
            def __init__(self, **kwargs: object) -> None:
                self.__dict__.update(kwargs)

        class FakeTranscriptSearchRequest:
            def __init__(self, **kwargs: object) -> None:
                self.__dict__.update(kwargs)

        class FakeTranscriptSearchService:
            def __init__(self, store: object) -> None:
                self.store = store

            async def search(self, request: object) -> object:
                requests.append(request)
                return SimpleNamespace(matches=())

        transcript_module.TranscriptSearchScope = FakeTranscriptSearchScope
        transcript_module.TranscriptSearchRequest = FakeTranscriptSearchRequest
        transcript_module.TranscriptSearchService = FakeTranscriptSearchService

        with patch.dict(
            sys.modules,
            {
                "raygent_harness": ModuleType("raygent_harness"),
                "raygent_harness.services": ModuleType("raygent_harness.services"),
                "raygent_harness.services.transcript": transcript_module,
            },
        ):
            result = asyncio.run(
                search_raygent_transcripts(
                    object(),
                    query="needle",
                    transcript_scope=SimpleNamespace(
                        session_id="sess-search",
                        runtime_session_id="runtime-1",
                        agent_id="agent-1",
                        is_sidechain=True,
                    ),
                    max_results=2,
                    max_snippet_chars=80,
                    max_total_snippet_chars=400,
                )
            )

        self.assertEqual(result.matches, ())
        self.assertEqual(len(requests), 1)
        request = requests[0]
        self.assertEqual(request.query, "needle")
        self.assertEqual(request.max_results, 2)
        self.assertEqual(request.max_snippet_chars, 80)
        self.assertEqual(request.max_total_snippet_chars, 400)
        self.assertEqual(request.scope.session_id, "sess-search")
        self.assertEqual(request.scope.runtime_session_id, "runtime-1")
        self.assertFalse(request.scope.include_main)
        self.assertEqual(request.scope.sidechain_agent_ids, ("agent-1",))

    def test_task_output_read_helpers_call_supplied_store_with_bounds(self) -> None:
        calls: list[tuple[str, str, int, int | None]] = []

        class FakeTaskOutputStore:
            async def read_tail(self, task_id: str, *, max_bytes: int) -> object:
                calls.append(("tail", task_id, max_bytes, None))
                return SimpleNamespace(task_id=task_id, bytes_read=max_bytes)

            async def read_range(
                self,
                task_id: str,
                *,
                offset: int,
                max_bytes: int,
            ) -> object:
                calls.append(("range", task_id, max_bytes, offset))
                return SimpleNamespace(
                    task_id=task_id,
                    bytes_read=max_bytes,
                    start_offset=offset,
                )

        store = FakeTaskOutputStore()
        tail = asyncio.run(
            read_raygent_task_output_tail(store, "task-1", max_bytes=32)
        )
        ranged = asyncio.run(
            read_raygent_task_output_range(
                store,
                "task-1",
                offset=16,
                max_bytes=64,
            )
        )

        self.assertEqual(tail.bytes_read, 32)
        self.assertEqual(ranged.start_offset, 16)
        self.assertEqual(
            tuple(calls),
            (
                ("tail", "task-1", 32, None),
                ("range", "task-1", 64, 16),
            ),
        )


if __name__ == "__main__":
    unittest.main()
