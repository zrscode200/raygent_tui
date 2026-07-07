from __future__ import annotations

import sys

_RETIRED_PRODUCT_MESSAGE = (
    "The legacy Raygent Rich/Textual product shell has been retired. The active "
    "Raygent Ink TUI is available through `raygent`."
)


def run_tui(base_dir: str) -> int:
    return _legacy_product_unavailable("tui")


def run_live() -> int:
    return _legacy_product_unavailable("live")


def run_control(
    base_dir: str = ".raygent/transcripts",
    *,
    state_path: str | None = None,
    session_id: str | None = None,
) -> int:
    return _legacy_product_unavailable("control")


def run_live_sdk(
    attached: object,
    prompt: str,
    *,
    label: str | None = None,
    session_id: str | None = None,
    permission_controller: object | None = None,
) -> int:
    return _legacy_product_unavailable("live-sdk")


def run_decisions() -> int:
    return _legacy_product_unavailable("decisions")


def _legacy_product_unavailable(command: str) -> int:
    print(f"{command}: {_RETIRED_PRODUCT_MESSAGE}", file=sys.stderr)
    return 2


__all__ = [
    "run_control",
    "run_decisions",
    "run_live",
    "run_live_sdk",
    "run_tui",
]
