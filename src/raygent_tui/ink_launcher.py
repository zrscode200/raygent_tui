from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_PROBE_TIMEOUT_SECONDS = 10
_MAX_PROBE_TEXT = 500


@dataclass(frozen=True)
class InkLaunchPlan:
    node: str
    entry: Path
    app_root: Path
    workspace_cwd: Path

    @property
    def argv(self) -> list[str]:
        return [self.node, str(self.entry)]

    @property
    def cwd(self) -> Path:
        return self.app_root

    @property
    def env(self) -> dict[str, str]:
        workspace = str(self.workspace_cwd)
        return {
            "RAYGENT_TUI_APP_ROOT": str(self.app_root),
            "RAYGENT_TUI_WORKSPACE_CWD": workspace,
            # Legacy compatibility for the current GatewayClient and older dev shells.
            "RAYGENT_CWD": workspace,
        }


class InkLaunchError(RuntimeError):
    pass


@dataclass(frozen=True)
class InkDiagnosticCheck:
    name: str
    ok: bool
    detail: str
    remedy: str = ""


def launch_ink_tui(
    *,
    env: Mapping[str, str] | None = None,
    workspace_cwd: Path | str | None = None,
    invocation_cwd: Path | None = None,
) -> int:
    launch_env = dict(os.environ if env is None else env)
    try:
        plan = create_ink_launch_plan(
            env=launch_env,
            workspace_cwd=workspace_cwd,
            invocation_cwd=invocation_cwd,
        )
    except InkLaunchError as exc:
        print(f"could not launch Raygent Ink TUI: {exc}", file=sys.stderr)
        return 2

    try:
        launch_env.update(_gateway_launch_env(plan, launch_env))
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
    workspace_cwd: Path | str | None = None,
    invocation_cwd: Path | None = None,
) -> InkLaunchPlan:
    launch_env = os.environ if env is None else env
    root = _repo_root(launch_env, repo_root)
    workspace = _workspace_cwd(workspace_cwd, invocation_cwd=invocation_cwd)
    node = _resolve_node(launch_env)
    entry = _resolve_entry(launch_env, root)

    return InkLaunchPlan(node=node, entry=entry, app_root=root, workspace_cwd=workspace)


def _repo_root(env: Mapping[str, str], repo_root: Path | None) -> Path:
    if repo_root is not None:
        return repo_root.expanduser().resolve()

    configured = env.get("RAYGENT_TUI_REPO_ROOT", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()

    source_root = _source_checkout_root()
    if source_root is not None:
        return source_root

    return _installed_app_root()


def _source_checkout_root() -> Path | None:
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").is_file() and (candidate / "ui-tui").is_dir():
        return candidate
    return None


def _installed_app_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _workspace_cwd(
    workspace_cwd: Path | str | None,
    *,
    invocation_cwd: Path | None = None,
) -> Path:
    base = (invocation_cwd or Path.cwd()).expanduser().resolve()
    raw = Path(workspace_cwd).expanduser() if workspace_cwd is not None else base
    candidate = raw if raw.is_absolute() else base / raw
    resolved = candidate.resolve()

    if not resolved.exists():
        raise InkLaunchError(f"workspace cwd does not exist: {resolved}")
    if not resolved.is_dir():
        raise InkLaunchError(f"workspace cwd is not a directory: {resolved}")
    if not os.access(resolved, os.R_OK | os.X_OK):
        raise InkLaunchError(f"workspace cwd is not readable: {resolved}")

    return resolved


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
    entry = _entry_path(env, root)
    if entry.is_file():
        return entry

    raise InkLaunchError(_missing_entry_message(entry, root))


def _entry_path(env: Mapping[str, str], root: Path) -> Path:
    configured = env.get("RAYGENT_TUI_INK_ENTRY", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()

    source_entry = root / "ui-tui" / "dist" / "entry.js"
    if source_entry.is_file():
        return source_entry
    if (root / "ui-tui").is_dir():
        return source_entry

    packaged_entry = _packaged_entry_path(root)
    if packaged_entry.is_file():
        return packaged_entry

    return packaged_entry


def _packaged_entry_path(root: Path) -> Path:
    root_packaged = root / "raygent_tui" / "ink_bundle" / "entry.js"
    if root_packaged.is_file() or not (root / "ui-tui").is_dir():
        return root_packaged
    return Path(__file__).resolve().parent / "ink_bundle" / "entry.js"


def _missing_entry_message(entry: Path, root: Path) -> str:
    if (root / "ui-tui").is_dir():
        return f"Ink bundle not found at {entry}. Run `cd ui-tui && npm run build` from {root}."
    return (
        f"Ink bundle not found at {entry}. Reinstall raygent-tui from a wheel built after "
        "`npm run build`, or set RAYGENT_TUI_INK_ENTRY to a built entry.js."
    )


def _resolve_gateway_python(env: Mapping[str, str], root: Path) -> str:
    configured = env.get("RAYGENT_PYTHON", "").strip() or env.get("PYTHON", "").strip()
    if configured:
        return configured

    venv = env.get("VIRTUAL_ENV", "").strip()
    candidates = [
        Path(venv, "bin", "python") if venv else None,
        Path(venv, "Scripts", "python.exe") if venv else None,
        root / ".venv" / "bin" / "python",
        root / ".venv" / "bin" / "python3",
        root / "venv" / "bin" / "python",
        root / "venv" / "bin" / "python3",
    ]

    for candidate in candidates:
        if candidate is not None and candidate.exists():
            return str(candidate)

    return sys.executable


def _gateway_launch_env(plan: InkLaunchPlan, env: Mapping[str, str]) -> dict[str, str]:
    values = plan.env
    if not env.get("RAYGENT_PYTHON", "").strip() and not env.get("PYTHON", "").strip():
        values["RAYGENT_PYTHON"] = _resolve_gateway_python(env, plan.app_root)
    if env.get("RAYGENT_TUI_ENV_FILE", "").strip():
        return values

    env_file = plan.app_root / ".env"
    if env_file.is_file():
        values["RAYGENT_TUI_ENV_FILE"] = str(env_file)

    return values


def diagnose_ink_environment(
    *,
    env: Mapping[str, str] | None = None,
    repo_root: Path | None = None,
    workspace_cwd: Path | str | None = None,
    invocation_cwd: Path | None = None,
) -> list[InkDiagnosticCheck]:
    launch_env = os.environ if env is None else env
    root = _repo_root(launch_env, repo_root)
    checks: list[InkDiagnosticCheck] = []

    checks.append(_check_app_root(root))
    checks.append(_check_workspace_cwd(workspace_cwd, invocation_cwd=invocation_cwd))

    try:
        node = _resolve_node(launch_env)
    except InkLaunchError as exc:
        checks.append(
            InkDiagnosticCheck(
                name="node",
                ok=False,
                detail=str(exc),
                remedy="Install Node 20+ or set RAYGENT_TUI_NODE to a node executable.",
            )
        )
    else:
        checks.append(_check_node_version([node, "--version"]))

    entry = _entry_path(launch_env, root)
    checks.append(
        InkDiagnosticCheck(
            name="ink bundle",
            ok=entry.is_file(),
            detail=str(entry) if entry.is_file() else f"missing at {entry}",
            remedy="" if entry.is_file() else f"Run `cd ui-tui && npm run build` from {root}.",
        )
    )

    gateway_python = _resolve_gateway_python(launch_env, root)
    python_check = _check_version("gateway python", [gateway_python, "--version"])
    checks.append(python_check)

    if python_check.ok:
        checks.append(_check_python_import(gateway_python, root, launch_env, "tui_gateway"))
        checks.append(_check_python_import(gateway_python, root, launch_env, "raygent_harness"))
    else:
        checks.append(
            InkDiagnosticCheck(
                name="tui_gateway",
                ok=False,
                detail="skipped because gateway python is unavailable",
                remedy="Fix the gateway python check first.",
            )
        )
        checks.append(
            InkDiagnosticCheck(
                name="raygent_harness",
                ok=False,
                detail="skipped because gateway python is unavailable",
                remedy="Fix the gateway python check first.",
            )
        )

    return checks


def format_ink_diagnostics(checks: list[InkDiagnosticCheck]) -> str:
    lines = ["Raygent Ink TUI diagnostics"]

    for check in checks:
        status = "OK" if check.ok else "FAIL"
        lines.append(f"{status} {check.name}: {_bounded(check.detail)}")
        if not check.ok and check.remedy:
            lines.append(f"  fix: {_bounded(check.remedy)}")

    return "\n".join(lines)


def _check_app_root(root: Path) -> InkDiagnosticCheck:
    if root.exists():
        return InkDiagnosticCheck(name="app root", ok=True, detail=str(root))

    return InkDiagnosticCheck(
        name="app root",
        ok=False,
        detail=f"missing at {root}",
        remedy="Set RAYGENT_TUI_REPO_ROOT to the raygent_TUI source checkout.",
    )


def _check_workspace_cwd(
    workspace_cwd: Path | str | None,
    *,
    invocation_cwd: Path | None = None,
) -> InkDiagnosticCheck:
    try:
        resolved = _workspace_cwd(workspace_cwd, invocation_cwd=invocation_cwd)
    except InkLaunchError as exc:
        return InkDiagnosticCheck(
            name="workspace cwd",
            ok=False,
            detail=str(exc),
            remedy="Pass --cwd with an existing readable project directory.",
        )

    return InkDiagnosticCheck(name="workspace cwd", ok=True, detail=str(resolved))


def _check_node_version(argv: list[str]) -> InkDiagnosticCheck:
    result = _run_probe(argv)
    detail = result[1] or result[2]

    if result[0] != 0:
        return InkDiagnosticCheck(
            name="node",
            ok=False,
            detail=detail or f"{argv[0]!r} failed",
            remedy="Set RAYGENT_TUI_NODE to a working Node.js 20+ executable.",
        )

    major_text = detail.removeprefix("v").split(".", 1)[0]
    major = int(major_text) if major_text.isdigit() else 0

    if major < 20:
        return InkDiagnosticCheck(
            name="node",
            ok=False,
            detail=f"{argv[0]} reported {detail or 'unknown version'}; Node 20+ is required",
            remedy="Install Node 20+ or set RAYGENT_TUI_NODE to a Node.js 20+ executable.",
        )

    return InkDiagnosticCheck(name="node", ok=True, detail=f"{argv[0]} ({detail})")


def _check_version(name: str, argv: list[str]) -> InkDiagnosticCheck:
    result = _run_probe(argv)
    detail = result[1] or result[2]

    if result[0] != 0:
        return InkDiagnosticCheck(
            name=name,
            ok=False,
            detail=detail or f"{argv[0]!r} failed",
            remedy=f"Set {('RAYGENT_TUI_NODE' if name == 'node' else 'RAYGENT_PYTHON')} to a working executable.",
        )

    return InkDiagnosticCheck(name=name, ok=True, detail=f"{argv[0]} ({detail or 'version unknown'})")


def _check_python_import(
    python: str,
    root: Path,
    env: Mapping[str, str],
    module_name: str,
) -> InkDiagnosticCheck:
    probe_env = dict(env)
    py_path = probe_env.get("PYTHONPATH", "").strip()
    probe_env["PYTHONPATH"] = f"{root}{os.pathsep}{py_path}" if py_path else str(root)
    code = (
        "import importlib.util, sys; "
        f"name = {module_name!r}; "
        "spec = importlib.util.find_spec(name); "
        "print('ok' if spec else 'missing'); "
        "raise SystemExit(0 if spec else 1)"
    )
    rc, stdout, stderr = _run_probe([python, "-c", code], cwd=root, env=probe_env)

    if rc == 0:
        return InkDiagnosticCheck(name=module_name, ok=True, detail="import ok")

    remedy = (
        "Ensure the gateway package is importable from the installed package or source checkout."
        if module_name == "tui_gateway"
        else "Set RAYGENT_PYTHON to a Python environment with raygent_harness installed or refresh the approved sdk-smoke venv."
    )

    return InkDiagnosticCheck(
        name=module_name,
        ok=False,
        detail=stderr or stdout or f"could not import {module_name}",
        remedy=remedy,
    )


def _run_probe(
    argv: list[str],
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            cwd=str(cwd) if cwd is not None else None,
            env=dict(env) if env is not None else None,
            text=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]!r} timed out"
    except OSError as exc:
        return 127, "", str(exc)

    return proc.returncode, _bounded(proc.stdout.strip()), _bounded(proc.stderr.strip())


def _bounded(text: str) -> str:
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= _MAX_PROBE_TEXT:
        return collapsed

    return f"{collapsed[:_MAX_PROBE_TEXT]}... [truncated]"


__all__ = [
    "InkDiagnosticCheck",
    "InkLaunchError",
    "InkLaunchPlan",
    "create_ink_launch_plan",
    "diagnose_ink_environment",
    "format_ink_diagnostics",
    "launch_ink_tui",
]
