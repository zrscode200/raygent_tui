# Raygent TUI Agent Instructions

This project is the operator surface for Raygent. Keep Raygent itself as the
headless harness/runtime and keep UI assumptions out of the kernel.

## Boundaries

- Do not vendor or copy `raygent_harness` source into this repo.
- Treat Raygent integration as an adapter/API boundary.
- Keep terminal rendering, keymaps, dialogs, navigation, and operator workflow in
  this project.
- Keep model calls, tools, permissions, memory, transcript replay, compaction,
  task lifecycle, and agent execution in the Raygent runtime.
- Prefer dependency-light code until the runtime API and UX shape settle.

## Verification

- Run `python3 -B -m unittest discover -s tests` for the current no-dependency
  foundation.
- Keep demo/runtime fixtures deterministic so CLI output is testable.

