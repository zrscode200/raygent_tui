from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .adapters.discovery import discover_transcript_sessions
from .adapters.replay import ReplayAdapter
from .control import (
    ControlSessionRow,
    control_export_artifact_from_session,
    control_export_session_summary,
)
from .demo import DemoRuntimeClient
from .profiles import provider_profile_choices
from .render import render_session_list, render_session_review, render_snapshot
from .runtime import RuntimeCommand


_STAGED_PRODUCT_MESSAGE = (
    "The active Raygent Ink TUI is available through `raygent` or "
    "`raygent-tui tui`. This command remains staged for a later product surface."
)


def _use_rich() -> bool:
    if not sys.stdout.isatty():
        return False
    try:
        from rich.console import Console  # noqa: F401

        return True
    except ImportError:
        return False


def _terminal_available() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def build_parser(*, prog: str = "raygent-tui") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog)
    parser.add_argument(
        "--runtime-url",
        help="Future attach target for a Raygent runtime daemon. Omit to use demo runtime.",
    )
    parser.add_argument(
        "--cwd",
        dest="global_cwd",
        help="Raygent workspace cwd for the Ink TUI when launching without a subcommand.",
    )
    subparsers = parser.add_subparsers(dest="command")

    status = subparsers.add_parser("status", help="render the current operator snapshot")
    status.add_argument("--width", type=int, default=100)

    doctor = subparsers.add_parser(
        "doctor",
        help="check local Ink TUI launch prerequisites without starting the TUI",
    )
    doctor.add_argument(
        "--repo-root",
        help="override the Raygent TUI source checkout for diagnostics",
    )
    doctor.add_argument(
        "--cwd",
        dest="command_cwd",
        help="Raygent workspace cwd to validate in diagnostics",
    )

    tui = subparsers.add_parser(
        "tui",
        help="open the Hermes-adapted Ink Raygent TUI",
    )
    tui.add_argument(
        "base_dir",
        nargs="?",
        default=".raygent/transcripts",
        help="legacy Raygent transcript base directory; ignored by the Ink launcher",
    )
    tui.add_argument(
        "--cwd",
        dest="command_cwd",
        help="Raygent workspace cwd for new gateway sessions",
    )

    events = subparsers.add_parser("events", help="print recent runtime events")
    events.add_argument("--after-id")
    events.add_argument("--json", action="store_true", help="emit newline-delimited JSON")

    review = subparsers.add_parser("review", help="render a replay transcript session")
    review.add_argument("path", help="Raygent transcript JSONL path")
    review.add_argument(
        "--session-id",
        help="session id to render when the file contains multiple sessions",
    )
    review.add_argument("--width", type=int, default=100)
    review.add_argument(
        "--debug",
        action="store_true",
        help="include source entry ids in timeline output",
    )

    sessions = subparsers.add_parser(
        "sessions",
        help="list replay transcripts in a Raygent directory",
    )
    sessions.add_argument("base_dir", help="Raygent transcript base directory")
    sessions.add_argument("--width", type=int, default=100)

    export = subparsers.add_parser(
        "export",
        help="export a replay session or artifact summary as JSON",
    )
    export.add_argument("path", help="Raygent transcript JSONL path")
    export.add_argument(
        "--session-id",
        help="session id to export when the file contains multiple sessions",
    )
    export.add_argument(
        "--artifact-id",
        help="export one artifact summary from the selected session",
    )
    export.add_argument(
        "--output",
        help="optional path to write JSON output instead of stdout",
    )

    command = subparsers.add_parser("command", help="send a demo operator command")
    command.add_argument("name")
    command.add_argument("--target-id")

    live = subparsers.add_parser(
        "live",
        help="report staged live product layer status",
    )

    control = subparsers.add_parser(
        "control",
        help="open the Hermes-adapted Ink Raygent TUI",
    )
    control.add_argument(
        "--base-dir",
        default=".raygent/transcripts",
        help="Raygent transcript base directory for replay discovery",
    )
    control.add_argument(
        "--state-path",
        help="legacy local JSON path for control-console UI state; ignored by the Ink launcher",
    )
    control.add_argument(
        "--session-id",
        help="legacy replay session id; ignored by the Ink launcher",
    )
    control.add_argument(
        "--cwd",
        dest="command_cwd",
        help="Raygent workspace cwd for new gateway sessions",
    )

    live_sdk = subparsers.add_parser(
        "live-sdk",
        help="open the legacy live SDK product shell",
    )
    live_sdk.add_argument(
        "--provider",
        help=(
            "module:factory/object returning a Raygent ModelProvider; optional "
            "when --provider-profile has a default factory"
        ),
    )
    live_sdk.add_argument("--model", help="Raygent model name")
    live_sdk.add_argument(
        "--provider-profile",
        choices=provider_profile_choices(),
        default="custom",
        help=(
            "operator profile metadata; provider import still owns SDK, "
            "credentials, and network policy"
        ),
    )
    live_sdk.add_argument("--prompt", help="initial prompt for the legacy live shell")
    live_sdk.add_argument("--cwd", help="Raygent session cwd")
    live_sdk.add_argument("--session-id", help="optional Raygent session id")
    live_sdk.add_argument(
        "--context",
        choices=("none", "environment", "project"),
        default="none",
        help="Raygent SDK context profile",
    )
    live_sdk.add_argument(
        "--tools",
        choices=("none", "file", "project"),
        default="none",
        help="Raygent SDK-owned tool profile",
    )
    live_sdk.add_argument(
        "--enable-bash",
        action="store_true",
        help="enable Raygent's restricted Bash tool; requires --tools project",
    )
    live_sdk.add_argument(
        "--permission-mode",
        choices=("default", "acceptEdits", "dontAsk", "plan"),
        default="default",
        help="Raygent permission mode for live SDK tools; bypassPermissions is not exposed",
    )
    live_sdk.add_argument(
        "--enable-goal-runtime",
        action="store_true",
        help="attach Raygent's opt-in GoalRuntime handle to the live SDK session",
    )
    live_sdk.add_argument(
        "--goal-runtime-install-on-create",
        action="store_true",
        help="install goal tools/context when the GoalRuntime handle is attached",
    )

    decisions = subparsers.add_parser(
        "decisions",
        help="report staged operator-decision product layer status",
    )

    return parser


def _client(runtime_url: str | None) -> DemoRuntimeClient:
    if runtime_url:
        raise SystemExit("runtime attach is planned but not implemented in this foundation slice")
    return DemoRuntimeClient()


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    effective_argv = sys.argv[1:] if argv is None else argv
    effective_prog = prog or (Path(sys.argv[0]).name if argv is None else "raygent-tui")
    parser = build_parser(prog=effective_prog)
    args = parser.parse_args(effective_argv)
    command = args.command or ("tui" if _is_raygent_command(effective_prog) else "status")

    use_rich = _use_rich()

    if command == "doctor":
        from .ink_launcher import diagnose_ink_environment, format_ink_diagnostics

        checks = diagnose_ink_environment(
            repo_root=Path(args.repo_root) if args.repo_root else None,
            workspace_cwd=_workspace_arg(args),
        )
        print(format_ink_diagnostics(checks))
        return 0 if all(check.ok for check in checks) else 2

    if command == "review":
        try:
            adapter = ReplayAdapter.from_path(args.path)
        except OSError as exc:
            print(f"could not read transcript: {exc}", file=sys.stderr)
            return 2
        session_id = _resolve_review_session_id(adapter, args.session_id)
        if session_id is None:
            return 2
        session = adapter.get_session(session_id)
        if use_rich:
            from .rich_render import rich_render_session_review
            from rich.console import Console

            Console().print(
                rich_render_session_review(
                    session,
                    width=args.width,
                    show_debug=args.debug,
                )
            )
        else:
            print(
                render_session_review(
                    session,
                    width=args.width,
                    show_debug=args.debug,
                )
            )
        return 0

    if command == "sessions":
        discovery = discover_transcript_sessions(args.base_dir)
        if use_rich:
            from .rich_render import rich_render_session_list
            from rich.console import Console

            Console().print(
                rich_render_session_list(discovery, width=args.width)
            )
        else:
            print(render_session_list(discovery, width=args.width))
        return 0

    if command == "export":
        try:
            adapter = ReplayAdapter.from_path(args.path)
        except OSError as exc:
            print(f"could not read transcript: {exc}", file=sys.stderr)
            return 2
        session_id = _resolve_review_session_id(adapter, args.session_id)
        if session_id is None:
            return 2
        session = adapter.get_session(session_id)
        row = _control_row_for_export(args.path, session.summary)
        if args.artifact_id:
            payload = control_export_artifact_from_session(
                row,
                session,
                args.artifact_id,
            )
            if payload is None:
                print(f"unknown artifact id: {args.artifact_id}", file=sys.stderr)
                return 2
        else:
            payload = control_export_session_summary(row, session)
        return _emit_json_payload(payload, output_path=args.output)

    if command == "tui":
        if not _terminal_available():
            print("The TUI requires a terminal.", file=sys.stderr)
            return 2
        from .ink_launcher import launch_ink_tui

        return launch_ink_tui(workspace_cwd=_workspace_arg(args))

    if command == "live":
        return _renewed_product_unavailable("live")

    if command == "control":
        if not _terminal_available():
            print("The TUI requires a terminal.", file=sys.stderr)
            return 2
        from .ink_launcher import launch_ink_tui

        return launch_ink_tui(workspace_cwd=_workspace_arg(args))

    if command == "live-sdk":
        if not _terminal_available():
            print("The TUI requires a terminal.", file=sys.stderr)
            return 2
        from .live_sdk import (
            LivePermissionController,
            LiveSDKLaunchConfig,
            ProviderLoadError,
            create_live_sdk_session,
        )
        from .tui import run_live_sdk

        config = LiveSDKLaunchConfig(
            provider=args.provider,
            model=args.model,
            prompt=args.prompt or "",
            cwd=args.cwd or ".",
            session_id=args.session_id,
            context=args.context,
            tools=args.tools,
            enable_bash=args.enable_bash,
            permission_mode=args.permission_mode,
            provider_profile=args.provider_profile,
            enable_goal_runtime=args.enable_goal_runtime,
            goal_runtime_install_on_create=args.goal_runtime_install_on_create,
        )
        permission_controller = (
            LivePermissionController() if args.tools != "none" else None
        )
        try:
            attached = create_live_sdk_session(
                config,
                permission_responder=(
                    permission_controller.respond
                    if permission_controller is not None
                    else None
                ),
            )
        except (ProviderLoadError, ValueError) as exc:
            print(f"could not create live SDK session: {exc}", file=sys.stderr)
            return 2
        return run_live_sdk(
            attached,
            config.prompt,
            label=f"Raygent SDK: {attached.model or config.model}",
            session_id=args.session_id,
            permission_controller=permission_controller,
        )

    if command == "decisions":
        return _renewed_product_unavailable("decisions")

    client = _client(args.runtime_url)

    if command == "status":
        snapshot = client.snapshot()
        if use_rich:
            from .rich_render import rich_render_snapshot
            from rich.console import Console

            Console().print(rich_render_snapshot(snapshot, width=args.width))
        else:
            print(render_snapshot(snapshot, width=args.width))
        return 0

    if command == "events":
        for event in client.events(after_id=args.after_id):
            if args.json:
                print(json.dumps(asdict(event), sort_keys=True))
            else:
                detail = f" - {event.detail}" if event.detail else ""
                print(f"{event.id} {event.kind}: {event.title}{detail}")
        return 0

    if command == "command":
        receipt = client.dispatch(RuntimeCommand(name=args.name, target_id=args.target_id))
        print(json.dumps(asdict(receipt), sort_keys=True))
        return 0

    parser.print_help(sys.stderr)
    return 2


def _resolve_review_session_id(
    adapter: ReplayAdapter,
    requested: str | None,
) -> str | None:
    summaries = adapter.list_sessions()
    available = tuple(summary.id for summary in summaries)
    if requested:
        if requested in available:
            return requested
        print(f"unknown session id: {requested}", file=sys.stderr)
        if available:
            print(f"available sessions: {', '.join(available)}", file=sys.stderr)
        return None
    if len(available) == 1:
        return available[0]
    if not available:
        print("no sessions found in transcript", file=sys.stderr)
        return None
    print("multiple sessions found; pass --session-id", file=sys.stderr)
    print(f"available sessions: {', '.join(available)}", file=sys.stderr)
    return None


def _is_raygent_command(prog: str) -> bool:
    return Path(prog).name == "raygent"


def _workspace_arg(args: argparse.Namespace) -> str | None:
    return getattr(args, "command_cwd", None) or getattr(args, "global_cwd", None)


def _control_row_for_export(path: str, summary: object) -> ControlSessionRow:
    cwd = getattr(summary, "cwd", None)
    repo = str(cwd) if cwd else "(unknown repo)"
    repo_label = Path(repo).name if cwd else "(unknown repo)"
    updated_at = getattr(summary, "updated_at", None)
    return ControlSessionRow(
        repo=repo,
        repo_label=repo_label or repo,
        session_id=str(getattr(summary, "id", "")),
        title=getattr(summary, "label", None) or str(getattr(summary, "id", "")),
        last_prompt="",
        status="replay",
        provider_model=getattr(summary, "mode", None) or "unknown",
        last_used=str(updated_at) if updated_at is not None else "-",
        updated_at=updated_at,
        transcript_path=Path(path),
    )


def _emit_json_payload(
    payload: dict[str, object],
    *,
    output_path: str | None,
) -> int:
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if output_path is None:
        print(rendered, end="")
        return 0
    try:
        Path(output_path).write_text(rendered, encoding="utf-8")
    except OSError as exc:
        print(f"could not write export: {exc}", file=sys.stderr)
        return 2
    return 0


def _renewed_product_unavailable(command: str) -> int:
    print(f"{command}: {_STAGED_PRODUCT_MESSAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
