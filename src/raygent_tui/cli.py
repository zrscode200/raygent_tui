from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .demo import DemoRuntimeClient
from .render import render_snapshot
from .runtime import RuntimeCommand
from .tui import run_tui


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="raygent-tui")
    parser.add_argument(
        "--runtime-url",
        help="Future attach target for a Raygent runtime daemon. Omit to use demo runtime.",
    )
    subparsers = parser.add_subparsers(dest="command")

    status = subparsers.add_parser("status", help="render the current operator snapshot")
    status.add_argument("--width", type=int, default=100)

    tui = subparsers.add_parser("tui", help="open the terminal operator console")
    tui.add_argument("--width", type=int)

    events = subparsers.add_parser("events", help="print recent runtime events")
    events.add_argument("--after-id")
    events.add_argument("--json", action="store_true", help="emit newline-delimited JSON")

    command = subparsers.add_parser("command", help="send a demo operator command")
    command.add_argument("name")
    command.add_argument("--target-id")

    return parser


def _client(runtime_url: str | None) -> DemoRuntimeClient:
    if runtime_url:
        raise SystemExit("runtime attach is planned but not implemented in this foundation slice")
    return DemoRuntimeClient()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "status"
    client = _client(args.runtime_url)

    if command == "status":
        print(render_snapshot(client.snapshot(), width=args.width))
        return 0

    if command == "tui":
        return run_tui(client, width=args.width)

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

