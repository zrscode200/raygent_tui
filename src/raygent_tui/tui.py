from __future__ import annotations

import sys

from raygent_tui.adapters.discovery import discover_transcript_sessions
from raygent_tui.product.replay_gateway import replay_workspace_to_events
from raygent_tui.product.shell import run_renewed_product_shell


_RENEWED_PRODUCT_MESSAGE = (
    "The renewed Raygent TUI live control console is being rebuilt on "
    "epic/renewed. Use live-sdk for local Raygent SDK attach, or control for "
    "the replay workspace; this command remains staged."
)


def run_tui(base_dir: str) -> int:
    return run_renewed_product_shell(mode_label="tui fake gateway")


def run_live() -> int:
    return _renewed_product_unavailable("live")


def run_control(
    base_dir: str = ".raygent/transcripts",
    *,
    state_path: str | None = None,
    session_id: str | None = None,
) -> int:
    discovery = discover_transcript_sessions(base_dir)
    return run_renewed_product_shell(
        events=replay_workspace_to_events(
            discovery,
            selected_session_id=session_id,
        ),
        mode_label=(
            "control replay session"
            if session_id is not None
            else "control replay discovery"
        ),
    )


def run_live_sdk(
    attached: object,
    prompt: str,
    *,
    label: str | None = None,
    session_id: str | None = None,
    permission_controller: object | None = None,
) -> int:
    from raygent_tui.live_control import LiveSDKController
    from raygent_tui.product.live_gateway import ProductLiveGateway

    controller = LiveSDKController(
        attached,  # type: ignore[arg-type]
        prompt,
        label=label,
        session_id=session_id,
        permission_controller=permission_controller,  # type: ignore[arg-type]
    )
    gateway = ProductLiveGateway(controller)
    return run_renewed_product_shell(
        events=gateway.snapshot_events(),
        gateway=gateway,
        mode_label="live sdk",
    )


def run_decisions() -> int:
    return _renewed_product_unavailable("decisions")


def _renewed_product_unavailable(command: str) -> int:
    print(f"{command}: {_RENEWED_PRODUCT_MESSAGE}", file=sys.stderr)
    return 2
