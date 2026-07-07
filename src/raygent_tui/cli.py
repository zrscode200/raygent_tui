from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adapters.discovery import discover_transcript_sessions
from .adapters.replay import ReplayAdapter
from .control import (
    ControlSessionRow,
    control_export_artifact_from_session,
    control_export_session_summary,
)
from .render import render_session_list, render_session_review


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


def build_parser(*, prog: str = "raygent") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Raygent TUI operator launcher. Run without a command from the "
            "workspace you want Raygent to operate in."
        ),
        epilog=(
            "Examples: `raygent`, `raygent --cwd /path/to/workspace`, "
            "`raygent doctor`."
        ),
    )
    parser.add_argument(
        "--cwd",
        dest="global_cwd",
        help="Raygent workspace cwd for the Ink TUI when launching without a subcommand.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="[command]")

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

    return parser


def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    effective_argv = sys.argv[1:] if argv is None else argv
    effective_prog = prog or (Path(sys.argv[0]).name if argv is None else "raygent")
    parser = build_parser(prog=effective_prog)
    args = parser.parse_args(effective_argv)
    command = args.command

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

    if command is None:
        if not _terminal_available():
            print("The TUI requires a terminal.", file=sys.stderr)
            return 2
        from .ink_launcher import launch_ink_tui

        return launch_ink_tui(workspace_cwd=_workspace_arg(args))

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

if __name__ == "__main__":
    raise SystemExit(main())
