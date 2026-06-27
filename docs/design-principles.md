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

- no Raygent-kernel catalog semantics hidden inside the product shell;
- no hidden provider/client construction;
- no credential storage;
- no TUI-owned tool execution;
- no permission-policy changes;
- no fake recovery semantics.

In-memory shell metadata such as current session title or active-list rows is
allowed when it helps the terminal shell operate, but it must be described as
process-local UI metadata. The TUI-owned workspace session catalog is product
state for selection and recovery UX; Raygent remains the owner of transcript,
runtime recovery, provider, tool, and permission truth.

## Prefer Proven Boundaries Over Cosmetic Parity

Hermes is the product-layer reference for layout and terminal interaction, but
Raygent remains the runtime backbone. Copying a visual pattern is not enough;
the adapted behavior must still respect Raygent ownership and be testable over
the gateway protocol.

## Keep Rich Runtime Surfaces Truthful

RTUIH-003 makes one bounded rich surface live: completed assistant messages,
compact-boundary/result status, and metadata-only/redacted kernel events can
render as Activity detail. This is not permission to invent runtime truth.
RTUIH-003P1 adds the transport requirement that prompt work must not block the
gateway reader: interrupt/abort control RPCs need to reach Raygent while a turn
is still running.

RTUIH-004 through RTUIH-008 add product-layer capability around that core:
composer safety, local completion/editor/queue controls, overlay focus, safe
model/session metadata, request-id-scoped approval prompts, the Ink launch
path, Raygent visual defaults, local `doctor` diagnostics, real provider attach
at session creation, and explicit new-session runtime profiles. These are still
presentation, gateway, and local-source-checkout affordances; they do not move
provider clients, tool execution, durable recovery, or permission policy into
the TUI.

Live assistant text deltas, reasoning availability, Raygent tool lifecycle
events, workspace catalog rows, and explicit catalog-row recovery now use
Raygent-owned public runtime facts. Live reasoning content/deltas,
provider/runtime rebuilds for already-live sessions, exact in-flight process
resurrection, mid-token resume, mid-tool-call resume, durable task-output/
tool-result browsing, and published install/release packaging remain staged.
They should not distort the current objective: a usable, quiet, multi-turn
Raygent chat shell with truthful capability labels.

Default rendering must avoid raw hidden reasoning, raw tool input/result
bodies, provider payloads, content-opt-in kernel data, and raw local paths.

## Test Through The Boundary

Important behavior should be proven at the smallest useful boundary:

- Python gateway unit tests for RPC/session behavior;
- Node-to-Python stdio tests for wire compatibility;
- UI event-handler tests for transcript/state mapping;
- broad typecheck/build/vitest/unittest at group closeout.
