from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class InkLaunchPlan:
    node: str
    entry: Path
    cwd: Path

    @property
    def argv(self) -> list[str]:
        return [self.node, str(self.entry)]


class InkLaunchError(RuntimeError):
    pass


def launch_ink_tui(*, env: Mapping[str, str] | None = None) -> int:
    launch_env = dict(os.environ if env is None else env)
    try:
        plan = create_ink_launch_plan(env=launch_env)
    except InkLaunchError as exc:
        print(f"could not launch Raygent Ink TUI: {exc}", file=sys.stderr)
        return 2

    try:
        return subprocess.call(plan.argv, cwd=str(plan.cwd), env=launch_env)
    except OSError as exc:
        print(
            f"could not launch Raygent Ink TUI: failed to start node executable "
            f"{plan.node!r}: {exc}",
            file=sys.stderr,
        )
        return 2


def create_ink_launch_plan(
    *,
    env: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
) -> InkLaunchPlan:
    launch_env = os.environ if env is None else env
    root = _repo_root(launch_env, repo_root)
    node = _resolve_node(launch_env)
    entry = _resolve_entry(launch_env, root)

    return InkLaunchPlan(node=node, entry=entry, cwd=root)


def _repo_root(env: Mapping[str, str], repo_root: Path | None) -> Path:
    if repo_root is not None:
        return repo_root.expanduser().resolve()

    configured = env.get("RAYGENT_TUI_REPO_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()

    return Path(__file__).resolve().parents[2]


def _resolve_node(env: Mapping[str, str]) -> str:
    configured = env.get("RAYGENT_TUI_NODE", "").strip()
    if configured:
        return configured

    node = shutil.which("node", path=env.get("PATH"))
    if node:
        return node

    raise InkLaunchError(
        "Node.js is required. Install Node 20+ or set RAYGENT_TUI_NODE to a node executable."
    )


def _resolve_entry(env: Mapping[str, str], root: Path) -> Path:
    configured = env.get("RAYGENT_TUI_INK_ENTRY", "").strip()
    entry = (
        Path(configured).expanduser().resolve()
        if configured
        else root / "ui-tui" / "dist" / "entry.js"
    )
    if entry.is_file():
        return entry

    raise InkLaunchError(
        f"Ink bundle not found at {entry}. Run `cd ui-tui && npm run build` from {root}."
    )


__all__ = ["InkLaunchError", "InkLaunchPlan", "create_ink_launch_plan", "launch_ink_tui"]
