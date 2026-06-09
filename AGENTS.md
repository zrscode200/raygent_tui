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

- Use the repo-local Python 3.12 environment:
  `.venv/bin/python -B -m unittest discover -s tests`.
- If the environment needs refresh, run `uv sync --python .venv/bin/python`
  from the repo root.
- For real local Raygent SDK smoke tests, run
  `uv sync --group sdk-smoke --python .venv/bin/python` first, then
  `.venv/bin/python -B -m unittest tests.test_sdk_integration`.
- Keep demo/runtime fixtures deterministic so CLI output is testable.
