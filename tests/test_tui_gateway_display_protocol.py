"""Typed Raygent display-protocol bridge tests for Group F.2."""

from __future__ import annotations

import asyncio
import unittest
from typing import cast

from raygent_harness.services.display import (
    DisplayCapability,
    DisplayCapabilities,
    DisplayReplay,
    DisplayReplayChronologyEntry,
    DisplayReplayWarning,
    DisplayScope,
    DisplayStreamGapPayload,
    DisplayToolSettledPayload,
    DisplayTranscriptAnchor,
    create_display_event,
)

from tui_gateway.async_runtime import GatewayAsyncRuntime
from tui_gateway.display_protocol import (
    display_capabilities_payload,
    display_event_payload,
    display_replay_payload,
)


class GatewayAsyncRuntimeTests(unittest.TestCase):
    def test_reuses_one_running_event_loop(self) -> None:
        runtime = GatewayAsyncRuntime(thread_name="display-protocol-test")
        self.addCleanup(runtime.close)

        async def loop_identity() -> int:
            return id(asyncio.get_running_loop())

        first_loop = runtime.run(loop_identity())
        second_loop = runtime.run(loop_identity())

        self.assertEqual(first_loop, second_loop)


class DisplayProtocolPayloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scope = DisplayScope(
            root_session_id="session-1",
            runtime_session_id="runtime-1",
            turn_id="turn-1",
        )

    def test_event_payload_is_the_strict_public_serializer_output(self) -> None:
        event = create_display_event(
            DisplayToolSettledPayload(
                tool_use_id="tool-1",
                tool_name="Read",
                status="completed",
                duration_ms=25,
            ),
            event_id="event-1",
            sequence=3,
            occurred_at=2.5,
            scope=self.scope,
        )

        payload = display_event_payload(event)

        self.assertEqual(payload["type"], "tool.settled")
        self.assertEqual(payload["sequence"], 3)
        self.assertEqual(payload["scope"]["root_session_id"], "session-1")
        self.assertEqual(payload["payload"]["tool_use_id"], "tool-1")
        self.assertNotIn("raw_input", str(payload))

    def test_event_payload_rejects_non_protocol_objects(self) -> None:
        with self.assertRaises(TypeError):
            display_event_payload({"type": "tool.settled", "payload": "raw"})

    def test_capabilities_keep_named_descriptor_reasons(self) -> None:
        capabilities = DisplayCapabilities.wave_7_3(
            settled_replay=DisplayCapability(
                supported=True,
                available=False,
                enabled=False,
                reason="store_unavailable",
            )
        )

        payload = display_capabilities_payload(capabilities)

        self.assertTrue(payload["tool_previews"]["enabled"])
        self.assertTrue(payload["live_reasoning"]["enabled"])
        self.assertFalse(payload["reasoning_persistence"]["enabled"])
        self.assertEqual(payload["reasoning_persistence"]["reason"], "disabled")
        self.assertEqual(payload["settled_replay"]["reason"], "store_unavailable")

    def test_replay_payload_preserves_typed_chronology_and_bounds_metadata(self) -> None:
        settled = cast(DisplayReplayChronologyEntry, create_display_event(
            DisplayToolSettledPayload(
                tool_use_id="tool-1",
                tool_name="Read",
                status="completed",
            ),
            event_id="event-1",
            sequence=1,
            occurred_at=1.0,
            scope=self.scope,
        ))
        anchor = DisplayTranscriptAnchor(
            anchor_id="anchor-1",
            scope=self.scope,
            entry_id="entry-1",
            role="assistant",
            after_sequence=1,
            occurred_at=2.0,
        )
        replay = DisplayReplay(
            root_session_id="session-1",
            chronology=(settled, anchor),
            complete=False,
            warnings=(DisplayReplayWarning(code="replay_truncated", record_index=4),),
            high_watermark=1,
            record_count=4,
        )

        payload = display_replay_payload(replay)

        self.assertFalse(payload["complete"])
        self.assertEqual(payload["high_watermark"], 1)
        self.assertEqual(payload["chronology"][0]["kind"], "event")
        self.assertEqual(payload["chronology"][1]["kind"], "anchor")
        self.assertEqual(payload["chronology"][1]["anchor"]["entry_id"], "entry-1")
        self.assertEqual(payload["warnings"], [{"code": "replay_truncated", "record_index": 4}])

    def test_replay_payload_keeps_explicit_stream_gap(self) -> None:
        gap = cast(DisplayReplayChronologyEntry, create_display_event(
            DisplayStreamGapPayload(
                from_sequence=1,
                to_sequence=2,
                reason="publication_unavailable",
                dropped_event_types=("assistant.delta",),
            ),
            event_id="gap-1",
            sequence=3,
            occurred_at=3.0,
            scope=self.scope,
        ))
        replay = DisplayReplay(
            root_session_id="session-1",
            chronology=(gap,),
            complete=True,
            warnings=(),
            high_watermark=3,
            record_count=1,
        )

        payload = display_replay_payload(replay)

        self.assertEqual(payload["chronology"][0]["event"]["type"], "stream.gap")


if __name__ == "__main__":
    unittest.main()
