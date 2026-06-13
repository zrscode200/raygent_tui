# Design Principles

## Keep The Runtime Headless

The TUI should never become the place where core agent semantics live. If a
behavior changes model-visible state, task lifecycle, transcript persistence,
tool permissions, compaction, memory, or recovery, it belongs in Raygent or in a
Raygent adapter service.

## Make Long-Term Work First-Class

Coding agents center the repo, diff, and active prompt. This console should
center long-lived work:

- objective;
- thread;
- task or milestone;
- worker;
- pending question;
- artifact;
- decision;
- memory;
- checkpoint;
- evidence.

## Event Log Over UI State

The TUI can keep local view state, but durable truth should come from runtime
snapshots and events. Reconnecting after a day should not depend on what a
terminal process had in memory.

## Adapter Before Framework

OpenCode is the better structural reference for process boundaries: a client
surface talks to a runtime through transport and events. The reference harness
is the better cautionary reference for long-session details: compaction,
backgrounding, resume, and render cost.

Pick a richer UI framework only after the runtime contract is stable enough to
avoid baking framework-shaped assumptions into the API.

## Product Events Before Screens

The renewed branch uses typed product events and commands as the layer between
Raygent-shaped runtime/read-model facts and Textual screens. Live snapshots,
replay sessions, discovery rows, permission decisions, artifacts, and gateway
diagnostics should first map into that product contract, then screens can render
them. That keeps old view layouts from becoming compatibility constraints.

## Safe Artifact Summaries Only

Artifacts are operator objects, but the TUI should treat artifact content as a
runtime-owned or file-owned resource. Product events may carry ids, kinds,
status, counts, safe scalar metadata, and path/URI references. They should not
read artifact files, dereference artifact URIs, or surface raw bodies, prompts,
inputs, outputs, payloads, credentials, tokens, or API keys.
