"""TUI-owned MCP configuration, status, and stdio client helpers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import signal
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tui_gateway.workspace_profile import PROFILE_RELATIVE_PATH, WorkspaceProfile

_MAX_ERROR_CHARS = 180
_MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_DEFAULT_REQUEST_TIMEOUT_S = 8.0
MCP_MAX_MESSAGE_BYTES = 8 * 1024 * 1024
MCP_PROCESS_CLOSE_GRACE_S = 1.0
MCP_MAX_REQUEST_TIMEOUT_S = 60.0
_LOCAL_PATH_RE = re.compile(
    r"(?ix)(?:"
    r"\"(?:~?/|/)(?:[^\"\\]|\\.)+\""
    r"|'(?:~?/|/)[^']+'"
    r"|(?<![\w:/])(?:~?/|/)(?!/)[^\s'\"<>;,]+"
    r"|(?<![A-Z0-9])[A-Z]:[\\/][^\s'\"<>;,]+"
    r")"
)
_AUTHORIZATION_SECRET_RE = re.compile(
    r"(?i)\bauthorization\s*[:=]\s*(?:"
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|(?:bearer\s+)?[^\s,;]+)"
)
_BEARER_SECRET_RE = re.compile(r"(?i)\bbearer\s+[^\s,;]+")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b([a-z0-9_-]*(?:api[_-]?key|credential|password|secret|token)[a-z0-9_-]*)"
    r"\s*[:=]\s*(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\s,;]+)"
)
_MCP_SAFE_ENV_KEYS = frozenset(
    {
        "HOME",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "PATH",
        "SHELL",
        "SYSTEMROOT",
        "TERM",
        "TMPDIR",
        "WINDIR",
    }
)


@dataclass(frozen=True)
class McpGatewayStatus:
    name: str
    transport: str = "stdio"
    connected: bool = False
    disabled: bool = False
    status: str = "configured"
    tools: int = 0
    warning: str | None = None

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "connected": self.connected,
            "disabled": self.disabled,
            "name": self.name,
            "status": self.status,
            "tools": self.tools,
            "transport": self.transport,
        }
        if self.warning:
            payload["warning"] = self.warning
        return payload


@dataclass(frozen=True)
class McpGatewayServerConfig:
    name: str
    command: str
    args: tuple[str, ...] = ()
    enabled: bool = True
    request_timeout_s: float | None = None
    transport: str = "stdio"


class StdioMcpGatewayClient:
    """Short-lived stdio MCP client implementing Raygent's McpClient protocol."""

    def __init__(
        self,
        configs: Sequence[McpGatewayServerConfig],
        *,
        workspace_root: str | Path,
    ) -> None:
        self._configs = tuple(configs)
        self._workspace_root = Path(workspace_root)

    async def registry_snapshot(self) -> object:
        from raygent_harness.services.mcp import (
            McpRegistrySnapshot,
            McpServerConfig,
            McpServerState,
            allocate_mcp_server_identities,
            allocate_mcp_tool_schemas,
            mcp_state_after_refresh_failure,
            mcp_state_after_refresh_success,
        )

        server_configs = tuple(
            McpServerConfig(
                name=config.name,
                enabled=config.enabled,
                source="workspace",
                request_timeout_s=config.request_timeout_s,
                metadata={"transport": config.transport},
            )
            for config in self._configs
        )
        identities = allocate_mcp_server_identities(server_configs)
        states: list[object] = []
        for config, server_config, identity in zip(
            self._configs,
            server_configs,
            identities,
            strict=True,
        ):
            base = McpServerState(
                identity=identity,
                status="disabled" if not config.enabled else "pending",
                config=server_config,
                capabilities=("tools",),
                availability_cache_status="disabled" if not config.enabled else None,
                metadata={"transport": config.transport},
            )
            if not config.enabled:
                states.append(base)
                continue
            try:
                tools = await _stdio_list_tools(config, cwd=self._workspace_root)
            except Exception as exc:
                states.append(
                    mcp_state_after_refresh_failure(
                        base,
                        refreshed_at=asyncio.get_running_loop().time(),
                        error=exc,
                    )
                )
                continue
            schemas = allocate_mcp_tool_schemas(
                identity,
                tuple(_tool_descriptor_for_raygent(tool) for tool in tools),
            )
            states.append(
                mcp_state_after_refresh_success(
                    base,
                    refreshed_at=asyncio.get_running_loop().time(),
                    tools=schemas,
                )
            )
        return McpRegistrySnapshot(servers=tuple(states))

    async def call_tool(self, request: object, context: object, /) -> object:
        from raygent_harness.services.mcp import McpClientError, McpToolCallResult

        server_name = str(getattr(request, "server_name", ""))
        config = next(
            (
                item
                for item in self._configs
                if item.name == server_name and item.enabled
            ),
            None,
        )
        if config is None:
            raise McpClientError(
                f"MCP server is not configured: {server_name}",
                kind="server_not_found",
            )
        result = await _stdio_call_tool(
            config,
            tool_name=str(getattr(request, "tool_name", "")),
            arguments=getattr(request, "arguments", {}) or {},
            context=context,
            cwd=self._workspace_root,
        )
        return McpToolCallResult(
            content=result.get("content", ""),
            is_error=bool(result.get("isError", False)),
            structured_content=result.get("structuredContent"),
            metadata={
                "server_name": server_name,
                "tool_name": str(getattr(request, "tool_name", "")),
            },
        )


def build_mcp_gateway_client(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
    trusted_config_digest: str | None = None,
    require_trust: bool = False,
) -> StdioMcpGatewayClient | None:
    configs = load_mcp_server_configs(cwd, profile=profile)
    if not configs:
        return None
    enabled_configs = tuple(config for config in configs if config.enabled)
    if require_trust and enabled_configs:
        expected = _mcp_config_digest(enabled_configs)
        if trusted_config_digest != expected:
            names = ", ".join(config.name for config in enabled_configs)
            raise PermissionError(
                "MCP process trust is required for the current session"
                + (f" and configured servers: {names}" if names else "")
            )
    workspace_root = Path(profile.workspace_root) if profile is not None else Path(cwd)
    return StdioMcpGatewayClient(configs, workspace_root=workspace_root)


def mcp_trust_payload(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> dict[str, object] | None:
    """Describe the exact executable MCP config a current session may trust."""

    configs = tuple(
        config
        for config in load_mcp_server_configs(cwd, profile=profile)
        if config.enabled
    )
    if not configs:
        return None
    return {
        "config_digest": _mcp_config_digest(configs),
        "servers": [config.name for config in configs],
    }


def mcp_status_payload_from_snapshot(snapshot: object) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for server in tuple(getattr(snapshot, "servers", ()) or ()):
        status = str(getattr(server, "status", "failed") or "failed")
        metadata = getattr(server, "metadata", {}) or {}
        transport = (
            str(metadata.get("transport"))
            if isinstance(metadata, Mapping) and metadata.get("transport")
            else "stdio"
        )
        raw_warning = getattr(server, "error", None) or getattr(
            server,
            "refresh_error_message",
            None,
        )
        warning = _bounded_warning(raw_warning)
        row = McpGatewayStatus(
            name=str(getattr(server, "name", "") or "unnamed"),
            transport=transport,
            connected=status == "connected",
            disabled=status == "disabled",
            status=_status_for_ui(status, has_warning=warning is not None),
            tools=len(tuple(getattr(server, "tools", ()) or ())),
            warning=warning,
        ).payload()
        rows.append(row)
    return rows


def merge_mcp_status_rows(
    static_rows: Sequence[Mapping[str, object]],
    live_rows: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    merged: dict[str, dict[str, object]] = {
        str(row.get("name")): dict(row)
        for row in static_rows
        if isinstance(row.get("name"), str)
    }
    for row in live_rows:
        name = row.get("name")
        if isinstance(name, str):
            merged[name] = dict(row)
    return list(merged.values())


def mcp_registry_names(snapshot: object) -> tuple[set[str], set[str]]:
    servers: set[str] = set()
    tools: set[str] = set()
    for server in tuple(getattr(snapshot, "servers", ()) or ()):
        server_name = str(getattr(server, "normalized_name", "") or getattr(server, "name", ""))
        if server_name:
            servers.add(server_name)
        for tool in tuple(getattr(server, "tools", ()) or ()):
            raygent_name = str(getattr(tool, "raygent_name", "") or "")
            if raygent_name:
                tools.add(raygent_name)
            identity = getattr(tool, "identity", None)
            tool_name = str(getattr(identity, "tool_name", "") or "")
            if server_name and tool_name:
                tools.add(f"{server_name}:{tool_name}")
    return servers, tools


def load_mcp_server_configs(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> tuple[McpGatewayServerConfig, ...]:
    mcp = _raw_mcp_config(cwd, profile=profile)
    if not isinstance(mcp, Mapping) or mcp.get("enabled") is False:
        return ()
    configs: list[McpGatewayServerConfig] = []
    servers = mcp.get("servers")
    workspace_root = _workspace_root(cwd, profile=profile)
    for fallback_name, item in _server_items(servers):
        if not isinstance(item, Mapping):
            continue
        config = _server_config_from_mapping(
            item,
            fallback_name=fallback_name,
            workspace_root=workspace_root,
        )
        if config is not None:
            configs.append(config)
    return tuple(configs)


def resolve_mcp_gateway_status(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> list[dict[str, object]]:
    """Return bounded MCP server status rows for a workspace."""

    mcp = _raw_mcp_config(cwd, profile=profile)
    if not isinstance(mcp, Mapping):
        return []
    if mcp.get("enabled") is False:
        return []
    workspace_root = _workspace_root(cwd, profile=profile)
    return [status.payload() for status in _status_rows(mcp, workspace_root=workspace_root)]


def known_mcp_server_names(cwd: str | Path) -> set[str]:
    return {
        str(row["name"])
        for row in resolve_mcp_gateway_status(cwd)
        if isinstance(row.get("name"), str)
    }


def _status_rows(
    mcp: Mapping[object, object],
    *,
    workspace_root: Path,
) -> tuple[McpGatewayStatus, ...]:
    servers = mcp.get("servers")
    rows: list[McpGatewayStatus] = []
    for fallback_name, item in _server_items(servers):
        if isinstance(item, Mapping):
            rows.append(
                _row_from_config(
                    item,
                    fallback_name=fallback_name,
                    workspace_root=workspace_root,
                )
            )
    return tuple(rows)


def _row_from_config(
    item: Mapping[object, object],
    *,
    fallback_name: str,
    workspace_root: Path,
) -> McpGatewayStatus:
    name = _safe_name(item.get("name")) or _safe_name(fallback_name) or "unnamed"
    enabled = item.get("enabled")
    transport = _safe_transport(item.get("transport"))
    command = _safe_command(item.get("command"), workspace_root=workspace_root)
    args_valid = _args_valid(item.get("args"))
    if enabled is False:
        return McpGatewayStatus(
            name=name,
            transport=transport,
            disabled=True,
            status="disabled",
        )
    if transport != "stdio":
        return McpGatewayStatus(
            name=name,
            transport=transport,
            status="failed",
            warning="only stdio MCP transport is supported in this gateway",
        )
    if command is None:
        return McpGatewayStatus(
            name=name,
            transport=transport,
            status="failed",
            warning="stdio MCP server command is missing or unsafe",
        )
    if not args_valid:
        return McpGatewayStatus(
            name=name,
            transport=transport,
            status="failed",
            warning="stdio MCP server args must be strings",
        )
    return McpGatewayStatus(name=name, transport=transport, status="configured")


def _server_config_from_mapping(
    item: Mapping[object, object],
    *,
    fallback_name: str,
    workspace_root: Path,
) -> McpGatewayServerConfig | None:
    name = _safe_name(item.get("name")) or _safe_name(fallback_name) or "unnamed"
    enabled = item.get("enabled") is not False
    transport = _safe_transport(item.get("transport"))
    command = _safe_command(item.get("command"), workspace_root=workspace_root)
    args = _safe_args(item.get("args"))
    timeout = _safe_timeout(item.get("request_timeout_s"))
    if transport != "stdio" or command is None or args is None:
        return None
    return McpGatewayServerConfig(
        name=name,
        command=command,
        args=args,
        enabled=enabled,
        request_timeout_s=timeout,
        transport=transport,
    )


def _raw_mcp_config(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None,
) -> Mapping[str, object] | None:
    workspace_root = _workspace_root(cwd, profile=profile)
    config_path = workspace_root / PROFILE_RELATIVE_PATH
    if not config_path.is_file():
        return None
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    mcp = raw.get("mcp")
    return mcp if isinstance(mcp, Mapping) else None


def _workspace_root(cwd: str | Path, *, profile: WorkspaceProfile | None) -> Path:
    return (
        Path(profile.workspace_root)
        if profile is not None
        else Path(cwd).expanduser().resolve()
    )


def _server_items(value: object) -> tuple[tuple[str, object], ...]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple((f"server-{index + 1}", item) for index, item in enumerate(value))
    if isinstance(value, Mapping):
        return tuple((str(key), item) for key, item in value.items())
    return ()


def _safe_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    return cleaned[:64]


def _safe_transport(value: object) -> str:
    if not isinstance(value, str):
        return "stdio"
    return (value.strip() or "stdio")[:32]


def _safe_command(value: object, *, workspace_root: Path) -> str | None:
    if not isinstance(value, str):
        return None
    command = value.strip()
    if not command or "\x00" in command:
        return None
    if os.path.isabs(command):
        return None
    if "/" in command or "\\" in command:
        try:
            (workspace_root / command).resolve().relative_to(workspace_root.resolve())
        except ValueError:
            return None
    return command[:_MAX_ERROR_CHARS]


def _args_valid(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, list):
        return False
    return all(isinstance(item, str) and "\x00" not in item for item in value)


def _safe_args(value: object) -> tuple[str, ...] | None:
    if value is None:
        return ()
    if not _args_valid(value):
        return None
    return tuple(str(item) for item in value)


def _safe_timeout(value: object) -> float | None:
    if isinstance(value, int | float) and value > 0:
        return float(min(value, MCP_MAX_REQUEST_TIMEOUT_S))
    return None


def _status_for_ui(status: str, *, has_warning: bool = False) -> str:
    if status in {"connected", "disabled", "failed"}:
        return status
    if has_warning:
        return "failed"
    if status == "pending":
        return "connecting"
    return "failed"


def _bounded_warning(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\x00", "").strip()
    if not text:
        return None
    text = _AUTHORIZATION_SECRET_RE.sub(_redact_authorization, text)
    text = _BEARER_SECRET_RE.sub(
        lambda match: f"{match.group(0).split()[0]} [redacted]",
        text,
    )
    text = _SECRET_ASSIGNMENT_RE.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _LOCAL_PATH_RE.sub("[path]", text)
    return text[:_MAX_ERROR_CHARS]


def _redact_authorization(match: re.Match[str]) -> str:
    key = match.group(0).split(":", 1)[0].split("=", 1)[0]
    return f"{key}=[redacted]"


def _mcp_request_timeout(timeout: float) -> TimeoutError:
    return TimeoutError(f"MCP request timed out after {timeout:g}s")


def _mcp_config_digest(configs: Sequence[McpGatewayServerConfig]) -> str:
    payload = [
        {
            "args": list(config.args),
            "command": config.command,
            "enabled": config.enabled,
            "name": config.name,
            "request_timeout_s": config.request_timeout_s,
            "transport": config.transport,
        }
        for config in configs
        if config.enabled
    ]
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _mcp_subprocess_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() in _MCP_SAFE_ENV_KEYS
    }


def _json_safe(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_json_safe(item) for item in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


def _tool_descriptor_for_raygent(tool: Mapping[str, object]) -> dict[str, object]:
    descriptor: dict[str, object] = {
        "name": tool.get("name") or "unnamed",
        "description": tool.get("description") or "",
    }
    input_schema = tool.get("inputSchema")
    if input_schema is None:
        input_schema = tool.get("input_schema")
    if input_schema is not None:
        descriptor["input_schema"] = input_schema
    annotations = tool.get("annotations")
    if annotations is not None:
        descriptor["annotations"] = annotations
    return descriptor


async def _stdio_list_tools(
    config: McpGatewayServerConfig,
    *,
    cwd: Path,
) -> tuple[Mapping[str, object], ...]:
    session = await _StdioMcpSession.start(config, cwd=cwd)
    try:
        await session.initialize()
        response = await session.request("tools/list", {})
        tools = response.get("tools") if isinstance(response, Mapping) else None
        if not isinstance(tools, list):
            return ()
        return tuple(tool for tool in tools if isinstance(tool, Mapping))
    finally:
        await session.close()


async def _stdio_call_tool(
    config: McpGatewayServerConfig,
    *,
    tool_name: str,
    arguments: object,
    context: object,
    cwd: Path,
) -> Mapping[str, object]:
    session = await _StdioMcpSession.start(config, cwd=cwd)
    request_task: asyncio.Task[Mapping[str, object]] | None = None
    abort_task: asyncio.Task[object] | None = None
    try:
        await session.initialize()
        abort_event = getattr(context, "abort_event", None)
        safe_arguments = _json_safe(arguments)
        request_task = asyncio.create_task(
            session.request(
                "tools/call",
                {
                    "name": tool_name,
                    "arguments": safe_arguments if isinstance(safe_arguments, Mapping) else {},
                },
            )
        )
        abort_task = (
            asyncio.create_task(abort_event.wait())
            if abort_event is not None and callable(getattr(abort_event, "wait", None))
            else None
        )
        if abort_task is None:
            return await request_task
        done, pending = await asyncio.wait(
            {request_task, abort_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        if abort_task in done:
            request_task.cancel()
            raise asyncio.CancelledError()
        return await request_task
    finally:
        tasks = tuple(task for task in (request_task, abort_task) if task is not None)
        for task in tasks:
            if not task.done():
                task.cancel()
        try:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            await session.close()


class _StdioMcpSession:
    def __init__(
        self,
        config: McpGatewayServerConfig,
        process: asyncio.subprocess.Process,
        *,
        deadline: float,
        operation_deadline: float,
        timeout: float,
    ) -> None:
        self._config = config
        self._process = process
        self._deadline = deadline
        self._operation_deadline = operation_deadline
        self._process_group_id = process.pid
        self._timeout = timeout
        self._next_id = 1

    @classmethod
    async def start(
        cls,
        config: McpGatewayServerConfig,
        *,
        cwd: Path,
    ) -> _StdioMcpSession:
        if os.name == "nt":
            raise RuntimeError(
                "MCP stdio process launch is unavailable on Windows until "
                "job-object process-tree cleanup is supported"
            )
        timeout = config.request_timeout_s or MCP_DEFAULT_REQUEST_TIMEOUT_S
        deadline = asyncio.get_running_loop().time() + timeout
        close_budget = min(MCP_PROCESS_CLOSE_GRACE_S, timeout / 2)
        operation_deadline = deadline - close_budget
        process_options: dict[str, object] = {"start_new_session": True}
        try:
            process = await asyncio.wait_for(
                asyncio.create_subprocess_exec(
                    config.command,
                    *config.args,
                    cwd=str(cwd),
                    env=_mcp_subprocess_env(),
                    limit=MCP_MAX_MESSAGE_BYTES + 2,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    **process_options,
                ),
                timeout=max(0.001, operation_deadline - asyncio.get_running_loop().time()),
            )
        except TimeoutError as exc:
            raise _mcp_request_timeout(timeout) from exc
        return cls(
            config,
            process,
            deadline=deadline,
            operation_deadline=operation_deadline,
            timeout=timeout,
        )

    async def initialize(self) -> None:
        await self.request(
            "initialize",
            {
                "protocolVersion": _MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "raygent-tui", "version": "0"},
            },
        )
        await self.notify("notifications/initialized", {})

    async def request(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        request_id = self._next_id
        self._next_id += 1
        await self._within_deadline(
            self._write(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)}
            )
        )
        while True:
            message = await self._within_deadline(self._read())
            if message.get("id") != request_id:
                continue
            error = message.get("error")
            if isinstance(error, Mapping):
                raise RuntimeError(str(error.get("message") or "MCP request failed"))
            result = message.get("result")
            return result if isinstance(result, Mapping) else {}

    async def notify(self, method: str, params: Mapping[str, object]) -> None:
        await self._within_deadline(
            self._write({"jsonrpc": "2.0", "method": method, "params": dict(params)})
        )

    async def close(self) -> None:
        group_exists = self._signal_process_group(signal.SIGTERM)
        if not group_exists:
            return
        remaining = max(0.0, self._deadline - asyncio.get_running_loop().time())
        grace = min(MCP_PROCESS_CLOSE_GRACE_S, remaining)
        if grace > 0:
            if await self._wait_for_posix_group_exit(grace):
                await self._reap_parent_within_deadline()
                return
        self._signal_process_group(signal.SIGKILL)
        await self._reap_parent_within_deadline()

    async def _write(self, payload: Mapping[str, object]) -> None:
        if self._process.stdin is None:
            raise RuntimeError("MCP process stdin is closed")
        encoded = json.dumps(dict(payload), separators=(",", ":")).encode("utf-8")
        if len(encoded) > MCP_MAX_MESSAGE_BYTES:
            raise RuntimeError("MCP request exceeds the maximum message size")
        self._process.stdin.write(encoded + b"\n")
        await self._within_deadline(self._process.stdin.drain())

    async def _read(self) -> Mapping[str, object]:
        if self._process.stdout is None:
            raise RuntimeError("MCP process stdout is closed")
        try:
            raw = await self._within_deadline(self._process.stdout.readuntil(b"\n"))
        except asyncio.LimitOverrunError as exc:
            raise RuntimeError("MCP response exceeds the maximum message size") from exc
        except asyncio.IncompleteReadError as exc:
            if exc.partial:
                raise RuntimeError("MCP response is not newline-delimited") from exc
            raise RuntimeError("MCP process closed stdout") from exc
        payload = raw[:-1]
        if payload.endswith(b"\r"):
            payload = payload[:-1]
        if len(payload) > MCP_MAX_MESSAGE_BYTES:
            raise RuntimeError("MCP response exceeds the maximum message size")
        if not payload:
            raise RuntimeError("MCP response must be a non-empty JSON line")
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("MCP response must be valid UTF-8 JSON") from exc
        if not isinstance(decoded, Mapping):
            raise RuntimeError("MCP response must be an object")
        return decoded

    async def _within_deadline(self, awaitable: Any) -> Any:
        deadline = getattr(self, "_operation_deadline", self._deadline)
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            if hasattr(awaitable, "close"):
                awaitable.close()
            raise _mcp_request_timeout(self._timeout)
        try:
            return await asyncio.wait_for(awaitable, timeout=remaining)
        except TimeoutError as exc:
            raise _mcp_request_timeout(self._timeout) from exc

    def _signal_process_group(self, sig: signal.Signals) -> bool:
        try:
            os.killpg(self._process_group_id, sig)
        except ProcessLookupError:
            return False
        return True

    def _posix_group_exists(self) -> bool:
        try:
            os.killpg(self._process_group_id, 0)
        except ProcessLookupError:
            return False
        return True

    async def _wait_for_posix_group_exit(self, timeout: float) -> bool:
        deadline = asyncio.get_running_loop().time() + timeout
        while self._posix_group_exists():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(0.01, remaining))
        return True

    async def _reap_parent_within_deadline(self) -> None:
        if self._process.returncode is not None:
            return
        remaining = self._deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            return
        try:
            await asyncio.wait_for(self._process.wait(), timeout=remaining)
        except TimeoutError:
            return

__all__ = [
    "McpGatewayStatus",
    "McpGatewayServerConfig",
    "StdioMcpGatewayClient",
    "build_mcp_gateway_client",
    "known_mcp_server_names",
    "load_mcp_server_configs",
    "mcp_trust_payload",
    "mcp_registry_names",
    "mcp_status_payload_from_snapshot",
    "merge_mcp_status_rows",
    "resolve_mcp_gateway_status",
]
