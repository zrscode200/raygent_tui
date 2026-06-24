# Raygent SDK feedback: a public, display-safe stream surface for embedders

**From:** Raygent TUI (operator terminal UI that embeds Raygent via the SDK)
**To:** Raygent SDK / kernel team
**Status:** feature request / dependency — blocks the TUI's live rendering, nothing else
**TL;DR:** The public SDK callbacks currently deliver only *completed* assistant
messages plus metadata-only kernel events. The fine-grained stream (token
deltas, tool start/progress/complete, reasoning) is absorbed inside the kernel
before embedders can see it. Please expose an **opt-in, redaction-aware
streaming surface** so embedders can render live token streaming, a live
thinking indicator, and live tool progress — without weakening the current
safe-by-default posture.

---

## 1. Context — who we are and how we use Raygent

The Raygent TUI is a separate operator front end: a TypeScript/Ink terminal UI
talking to a thin Python gateway over JSON-RPC. The gateway is a **pure
embedder of the public Raygent SDK** — it does not touch kernel internals. The
data path is:

```
Ink UI ──JSON-RPC──▶ Python gateway ──▶ raygent_harness.sdk.create_raygent(...)
                                          └─▶ RaygentSession.run_until_result(
                                                  prompt,
                                                  callbacks=RaygentRunCallbacks(
                                                      on_message=...,
                                                      on_result=...,
                                                      on_kernel_event=...,
                                                  ),
                                              )
```

We deliberately stay on the **public** SDK boundary: no private query-engine
events, no transcript/task-output store reads, no kernel monkey-patching. The
gateway translates whatever the public callbacks hand it into UI events.

## 2. What works today (and is genuinely good)

Using the public callbacks, the TUI already renders:

- **Completed assistant messages** — `on_message` delivers public `SDKMessage`
  values (we see `SDKSystemInit`, `SDKAssistantMessage`, `SDKUserMessage`,
  `SDKCompactBoundary`, `SDKResult`). We map a finished assistant message to the
  transcript (markdown-rendered), and `SDKResult` / `SDKCompactBoundary` to
  status/error/compact rows.
- **Metadata-only kernel activity** — `on_kernel_event` delivers `KernelEvent`
  values with a metadata-only/redacted content policy (e.g. `query.turn.*`).
  We surface these as bounded, content-free activity/status rows.

This is enough for a correct, multi-turn chat experience with real providers and
(as of recently) a configurable `tools` profile. **The safety story is exactly
what we want:** the SDK never hands us hidden reasoning, raw tool input/result
bodies, or provider payloads, so we cannot accidentally leak them.

## 3. The gap

What the public callbacks **do not** expose, even though the kernel clearly has
it internally:

| Live signal | Internal carrier (kernel) | Reaches embedder? |
| --- | --- | --- |
| Token-by-token assistant text | `ModelStreamEventMessage` (model stream) | **No — absorbed** |
| Tool start / progress / result | tool-progress query events / `ToolProgressEvent`, `ToolResultMessage` | **No — absorbed / redacted** |
| Reasoning / thinking | model stream + thinking content | **No — redacted** |

Per the kernel's own behavior, `ModelStreamEventMessage` and the tool-progress
query events are **recorded by `QueryEngine` for replay/adapter reconstruction
but absorbed before public SDK callbacks see them** (the model-visible
transcript receives only the final assembled assistant message). `KernelEvent`
stream observability is metadata-only/redacted for model-stream text, tool
input/result content, and thinking content.

We understand this is **intentional** — it's a sound safe-by-default boundary,
and it keeps embedders honest. We are not asking to remove it. We are asking for
an **opt-in** way through it.

## 4. Why it matters (impact)

The TUI is modeled on a streaming agent terminal. The defining operator feel is:

- assistant text **types in live**, token by token;
- a **thinking indicator** shows the model is reasoning (without exposing raw
  chain-of-thought);
- when the agent calls a tool, the operator **watches it run** (start →
  progress → result).

Today, because the gateway only sees completed messages, a turn renders as a
**single block that appears all at once when finished** — and with tools enabled,
tools execute **invisibly**. The shell, layout, markdown, and even the thinking
and tool-progress UI components all exist and are ready; they are simply starved
of data. Our gateway already advertises this truthfully via a capability map:

```python
# tui_gateway/rendering_events.py  (today)
RICH_STREAM_CAPABILITY_STATUS = {
    "assistant_complete": True,  "compact_boundary": True,
    "result_status": True,       "kernel_metadata_activity": True,
    "message_delta": False,      "reasoning_delta": False,
    "tool_start": False,         "tool_progress": False,  "tool_complete": False,
}
```

Flipping those `False`s to `True` is gated entirely on the SDK exposing the
events — it is not a TUI-side limitation.

## 5. What we're asking for

A **public, opt-in, redaction-aware streaming surface** on the run callbacks
(or a sibling callback object), defaulting **off** so existing embedders are
unaffected. Concretely, three event families:

### 5a. Assistant text deltas (highest value)
- A callback (e.g. `on_text_delta`) or a streamed message variant carrying the
  **incremental display text** for the in-flight assistant message, plus a
  stable message/turn id to associate deltas with the eventual completed
  message.
- Display text only — no provider payloads, no signatures, no raw chunk objects.

### 5b. Tool lifecycle
- `tool_start { tool_use_id, tool_name }`
- `tool_progress { tool_use_id, message }` — bounded, human-readable progress
  string; **no raw tool input/result bodies** by default.
- `tool_complete { tool_use_id, status }` — status only (ok / error /
  interrupted); not the result payload.
- A **stable `tool_use_id`** is the key request: our UI already routes progress
  by id (so concurrent same-name tools don't cross-update). Name-only is not
  enough.

### 5c. Reasoning / thinking (most safety-sensitive)
- We are **not** asking for raw hidden chain-of-thought.
- A minimal `reasoning_available { active: bool }` (or a model-provided **safe
  summary** string when Raygent chooses to expose one) is enough to drive a live
  "thinking…" indicator. Whatever Raygent already considers display-safe is fine;
  redacted-availability alone is useful.

## 6. Safety constraints we want preserved

These should make this easy to accept without compromising the kernel's posture:

- **Opt-in, default off.** No change to current embedders.
- **No raw bodies by default.** Tool input/result bodies, provider payloads,
  thinking signatures, and raw local paths stay redacted unless a separate,
  explicit content opt-in is requested.
- **Bounded.** Progress/summary strings can be length-capped by the kernel.
- **Stable ids** for tool events (`tool_use_id`) and for associating text deltas
  with their final message.
- Reasoning defaults to availability/summary only — never raw CoT.

## 7. What's already done on our side (so the ask is narrow)

- The gateway's mapper (`tui_gateway/rendering_events.py`) is a pure, duck-typed
  translator that already whitelists safe fields and drops unsupported
  internal stream types. Adding three new event mappings is small.
- The UI already implements and tests handlers for `message.delta`,
  `reasoning.delta` / `reasoning.available`, and `tool.start` / `tool.progress`
  / `tool.complete` (the components are cloned from a streaming agent terminal),
  including `tool_use_id`-safe progress routing.
- The capability map and docs already distinguish "live now" from "staged",
  so turning these on is a flag flip plus the new mappings.

In short: **the consumer is built and waiting.** The blocking change is a narrow,
opt-in addition to the SDK's public callback surface.

## 8. Reference symbols

- `raygent_harness.sdk.create_raygent(...)`, `RaygentSession.run_until_result(...)`
- `RaygentRunCallbacks(on_message, on_result, on_kernel_event)`
- Public `SDKMessage`: `SDKSystemInit`, `SDKAssistantMessage`, `SDKUserMessage`,
  `SDKCompactBoundary`, `SDKResult`
- Internal carriers (currently absorbed): `ModelStreamEventMessage`,
  `ToolProgressEvent`, `ToolResultMessage` (in `raygent_harness.core.query`)
- `KernelEvent` (metadata-only/redacted) via the run-scoped `KernelEventBus`

Happy to prototype the embedder side against any shape you propose, or to adjust
this request to fit a design you already have in mind.
