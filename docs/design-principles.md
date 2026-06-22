# Design Principles

## Keep Raygent Headless

Raygent TUI is a product shell over Raygent, not a place to move Raygent kernel
semantics. Runtime behavior that changes model-visible state, tool execution,
permission policy, transcript persistence, task output, recovery, goals, or
provider behavior belongs in Raygent or in a deliberately owned adapter layer.

## Make The Chat Surface Work First

The active RTUIH path is Hermes-style and chat-forward. The first product bar
is a quiet core-chat shell:

- cold launch creates a Raygent gateway session;
- Enter submits a prompt;
- user and assistant turns render in order;
- protocol/setup/catalog diagnostics stay out of the main transcript;
- advanced runtime details stay staged until the core loop is reliable.

## Gateway As Translator

The Python gateway may translate Raygent SDK sessions and callback messages into
UI protocol events. It should stay low authority:

- no durable product catalog;
- no hidden provider/client construction;
- no credential storage;
- no TUI-owned tool execution;
- no permission-policy changes;
- no fake recovery semantics.

In-memory shell metadata such as current session title or active-list rows is
allowed when it helps the terminal shell operate, but it must be described as
process-local UI metadata.

## Prefer Proven Boundaries Over Cosmetic Parity

Hermes is the product-layer reference for layout and terminal interaction, but
Raygent remains the runtime backbone. Copying a visual pattern is not enough;
the adapted behavior must still respect Raygent ownership and be testable over
the gateway protocol.

## Keep Rich Runtime Surfaces Staged

Token deltas, reasoning panes, tool progress, permission prompts, model/session
overlays, completion, paste/path handling, `$EDITOR`, launcher, and packaging
are important later groups. They should not distort RTUIH-002's core objective:
a usable, quiet, multi-turn Raygent chat shell.

## Test Through The Boundary

Important behavior should be proven at the smallest useful boundary:

- Python gateway unit tests for RPC/session behavior;
- Node-to-Python stdio tests for wire compatibility;
- UI event-handler tests for transcript/state mapping;
- broad typecheck/build/vitest/unittest at group closeout.
