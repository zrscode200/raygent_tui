"""TUI-owned MCP configuration and status helpers.

This module intentionally stops at safe workspace config parsing and bounded
status rows. Live MCP stdio process management is a separate adapter layer.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from tui_gateway.workspace_profile import PROFILE_RELATIVE_PATH, WorkspaceProfile

_MAX_ERROR_CHARS = 180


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


def resolve_mcp_gateway_status(
    cwd: str | Path,
    *,
    profile: WorkspaceProfile | None = None,
) -> list[dict[str, object]]:
    """Return bounded MCP server status rows for a workspace."""

    workspace_root = (
        Path(profile.workspace_root)
        if profile is not None
        else Path(cwd).expanduser().resolve()
    )
    config_path = workspace_root / PROFILE_RELATIVE_PATH
    if not config_path.is_file():
        return []
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    mcp = raw.get("mcp")
    if not isinstance(mcp, Mapping):
        return []
    if mcp.get("enabled") is False:
        return []
    return [status.payload() for status in _status_rows(mcp)]


def known_mcp_server_names(cwd: str | Path) -> set[str]:
    return {
        str(row["name"])
        for row in resolve_mcp_gateway_status(cwd)
        if isinstance(row.get("name"), str)
    }


def _status_rows(mcp: Mapping[object, object]) -> tuple[McpGatewayStatus, ...]:
    servers = mcp.get("servers")
    rows: list[McpGatewayStatus] = []
    if isinstance(servers, Sequence) and not isinstance(servers, (str, bytes, bytearray)):
        for index, item in enumerate(servers):
            if isinstance(item, Mapping):
                rows.append(_row_from_config(item, fallback_name=f"server-{index + 1}"))
        return tuple(rows)
    if isinstance(servers, Mapping):
        for key, item in servers.items():
            if isinstance(item, Mapping):
                rows.append(_row_from_config(item, fallback_name=str(key)))
        return tuple(rows)
    return ()


def _row_from_config(
    item: Mapping[object, object],
    *,
    fallback_name: str,
) -> McpGatewayStatus:
    name = _safe_name(item.get("name")) or _safe_name(fallback_name) or "unnamed"
    enabled = item.get("enabled")
    transport = _safe_transport(item.get("transport"))
    command = _safe_command(item.get("command"))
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


def _safe_command(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    command = value.strip()
    if not command or "\x00" in command:
        return None
    if os.path.isabs(command):
        return None
    return command[:_MAX_ERROR_CHARS]


def _args_valid(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, list):
        return False
    return all(isinstance(item, str) and "\x00" not in item for item in value)


__all__ = [
    "McpGatewayStatus",
    "known_mcp_server_names",
    "resolve_mcp_gateway_status",
]
