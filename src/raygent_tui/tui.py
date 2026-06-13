from __future__ import annotations

import sys

from raygent_tui.product.shell import run_renewed_product_shell


_RENEWED_PRODUCT_MESSAGE = (
    "The renewed Raygent TUI product layer is under construction on "
    "epic/renewed. The old interactive Textual UI has been removed; use "
    "status, events, review, sessions, and export while RTUIR-001 rebuilds "
    "the product surface."
)


def run_tui(base_dir: str) -> int:
    return run_renewed_product_shell()


def run_live() -> int:
    return _renewed_product_unavailable("live")


def run_control(
    base_dir: str = ".raygent/transcripts",
    *,
    state_path: str | None = None,
) -> int:
    return _renewed_product_unavailable("control")


def run_live_sdk(
    attached: object,
    prompt: str,
    *,
    label: str | None = None,
    session_id: str | None = None,
    permission_controller: object | None = None,
) -> int:
    return _renewed_product_unavailable("live-sdk")


def run_decisions() -> int:
    return _renewed_product_unavailable("decisions")


def _renewed_product_unavailable(command: str) -> int:
    print(f"{command}: {_RENEWED_PRODUCT_MESSAGE}", file=sys.stderr)
    return 2
