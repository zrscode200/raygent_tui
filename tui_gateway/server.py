"""Request dispatch for the Raygent TUI gateway.

Answers gateway handshake requests, owns the Raygent SDK session lifecycle
needed by the core chat shell, and bridges public Raygent SDK callback facts
into bounded UI events. Raygent's opt-in display-safe SDK stream surface is
forwarded as assistant text deltas, reasoning availability, and tool lifecycle
events; hidden reasoning content remains gated upstream.
"""

from __future__ import annotations

import concurrent.futures
import os
from collections.abc import Callable, Mapping
from typing import Any, Optional

from tui_gateway import __version__ as GATEWAY_VERSION
from tui_gateway.rendering_events import (
    kernel_event_to_ui_events,
    rendering_capabilities_payload,
    sdk_message_to_ui_events,
    stream_event_to_ui_events,
)
from tui_gateway.permissions import GatewayPermissionBridge
from tui_gateway.session import GatewaySessionManager
from tui_gateway.workspace_capabilities import (
    WorkspaceCapabilities,
    WorkspaceSkillSummary,
    render_workspace_skill_command,
    resolve_workspace_capabilities,
)

GATEWAY_NAME = "raygent"
PROTOCOL_VERSION = "0"
GatewayEventSink = Callable[[dict[str, Any]], None]
GatewayResponseSink = Callable[[dict[str, Any]], object]
CORE_CHAT_CAPABILITIES = [
    "session.lifecycle",
    "assistant.message_events",
    "core_chat.compatibility",
    "kernel.metadata_activity",
    "permission.approval_bridge",
    "permission.saved_rules",
    "checkpoint.rollback",
    "session.usage",
]
_LONG_HANDLER_METHODS = frozenset({"session.prompt", "prompt.submit"})
_MAX_PATH_COMPLETIONS = 30


def _rpc_pool_workers() -> int:
    raw = os.environ.get("RAYGENT_TUI_RPC_POOL_WORKERS")
    try:
        return max(2, int(raw or "4"))
    except (TypeError, ValueError):
        return 4


def event_frame(
    event_type: str,
    payload: Mapping[str, Any] | None = None,
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"type": event_type}
    if payload is not None:
        params["payload"] = dict(payload)
    if session_id:
        params["session_id"] = session_id
    return {"jsonrpc": "2.0", "method": "event", "params": params}


def ready_event() -> dict[str, Any]:
    """The first frame the gateway emits, mirroring the UI's expected shape."""
    return event_frame(
        "gateway.ready",
        {
            "gateway": GATEWAY_NAME,
            "protocol": PROTOCOL_VERSION,
            "version": GATEWAY_VERSION,
            "capabilities": CORE_CHAT_CAPABILITIES,
            "rendering": rendering_capabilities_payload(),
        },
    )


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": req_id}


def _completion_cwd(params: Mapping[str, Any]) -> str:
    raw = params.get("cwd")
    cwd = raw if isinstance(raw, str) and raw else os.getcwd()
    return cwd if os.path.isdir(cwd) else os.getcwd()


def _split_completion_word(word: str) -> tuple[str, str]:
    if word.endswith(("/", os.sep)):
        return word, ""

    normalized = word.replace("\\", "/")
    slash = normalized.rfind("/")
    if slash < 0:
        return "", word

    return word[: slash + 1], word[slash + 1 :]


def _completion_search_dir(cwd: str, typed_dir: str) -> str:
    if not typed_dir:
        return cwd
    if typed_dir.startswith("~"):
        return os.path.expanduser(typed_dir)
    if os.path.isabs(typed_dir):
        return typed_dir
    return os.path.abspath(os.path.join(cwd, typed_dir))


def _complete_path(params: Mapping[str, Any]) -> dict[str, Any]:
    raw = params.get("word", "")
    if not isinstance(raw, str) or not raw or raw.startswith("@"):
        return {"items": []}

    cwd = _completion_cwd(params)
    typed_dir, match = _split_completion_word(raw)
    search_dir = _completion_search_dir(cwd, typed_dir)

    if not os.path.isdir(search_dir):
        return {"items": []}

    items: list[dict[str, str]] = []
    match_lower = match.lower()
    show_hidden = match.startswith(".")

    try:
        entries = sorted(os.listdir(search_dir))
    except OSError:
        return {"items": []}

    for entry in entries:
        if entry.startswith(".") and not show_hidden:
            continue
        if match and not entry.lower().startswith(match_lower):
            continue

        full = os.path.join(search_dir, entry)
        is_dir = os.path.isdir(full)
        suffix = "/" if is_dir else ""
        items.append(
            {
                "display": f"{entry}{suffix}",
                "meta": "dir" if is_dir else "",
                "text": f"{typed_dir}{entry}{suffix}",
            }
        )

        if len(items) >= _MAX_PATH_COMPLETIONS:
            break

    return {"items": items}


class GatewayServer:
    """Stateful gateway request dispatcher."""

    def __init__(
        self,
        *,
        event_sink: GatewayEventSink | None = None,
        response_sink: GatewayResponseSink | None = None,
        permission_bridge: GatewayPermissionBridge | None = None,
        session_manager: GatewaySessionManager | None = None,
        async_long_handlers: bool = False,
        executor: concurrent.futures.Executor | None = None,
    ) -> None:
        self._event_sink = event_sink
        self._response_sink = response_sink
        self._permission_bridge = permission_bridge or GatewayPermissionBridge(self._emit)
        self._session_manager = session_manager or GatewaySessionManager(
            permission_handler=self._permission_bridge,
        )
        self._async_long_handlers = async_long_handlers
        self._executor = (
            executor
            if executor is not None
            else concurrent.futures.ThreadPoolExecutor(
                max_workers=_rpc_pool_workers(),
                thread_name_prefix="raygent-tui-rpc",
            )
            if async_long_handlers
            else None
        )
        self._owns_executor = executor is None and self._executor is not None

    def dispatch(self, req: Any) -> Optional[dict[str, Any]]:
        """Handle one parsed JSON-RPC request.

        Returns a response dict, or None for notifications (requests without
        `id`), which by JSON-RPC must not be answered.
        """
        if not isinstance(req, dict):
            return _error(None, -32600, "invalid request")

        method = req.get("method")
        req_id = req.get("id")
        is_notification = "id" not in req
        if self._should_dispatch_async(method):
            assert self._executor is not None
            self._executor.submit(self._dispatch_and_emit_response, req)
            return None

        try:
            params = _params(req)
        except ValueError as exc:
            return None if is_notification else _error(req_id, -32602, str(exc))
        return self._dispatch_sync(method, params, req_id, is_notification)

    def close(self) -> None:
        """Release owned background dispatch resources without waiting on runs."""

        self._permission_bridge.close()
        if self._owns_executor and self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def _should_dispatch_async(self, method: object) -> bool:
        return (
            self._async_long_handlers
            and self._response_sink is not None
            and method in _LONG_HANDLER_METHODS
            and self._executor is not None
        )

    def _dispatch_and_emit_response(self, req: dict[str, Any]) -> None:
        method = req.get("method")
        req_id = req.get("id")
        is_notification = "id" not in req
        try:
            params = _params(req)
        except ValueError as exc:
            resp = None if is_notification else _error(req_id, -32602, str(exc))
        else:
            resp = self._dispatch_sync(method, params, req_id, is_notification)
        if resp is not None and self._response_sink is not None:
            self._response_sink(resp)

    def _dispatch_sync(
        self,
        method: object,
        params: Mapping[str, Any],
        req_id: Any,
        is_notification: bool,
    ) -> Optional[dict[str, Any]]:
        try:
            response = self._dispatch_method(method, params)
        except ValueError as exc:
            return None if is_notification else _error(req_id, -32602, str(exc))
        except LookupError as exc:
            return None if is_notification else _error(req_id, -32004, str(exc))
        except Exception as exc:
            return None if is_notification else _error(req_id, -32000, str(exc))

        if response is None:
            if is_notification:
                return None
            return _error(req_id, -32601, f"method not found: {method!r}")
        if is_notification:
            return None
        return _result(req_id, response)

    def _dispatch_method(
        self,
        method: object,
        params: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        if method == "gateway.ping":
            return {"pong": True, "gateway": GATEWAY_NAME}

        if method == "gateway.info":
            return {
                "gateway": GATEWAY_NAME,
                "protocol": PROTOCOL_VERSION,
                "version": GATEWAY_VERSION,
                "attached": self._session_manager.has_active_session,
                "capabilities": CORE_CHAT_CAPABILITIES,
                "rendering": rendering_capabilities_payload(),
            }

        if method == "setup.status":
            return self._session_manager.setup_status()

        if method == "config.get":
            return _config_get(params)

        if method == "config.set":
            key = params.get("key")
            if key == "model":
                return self._session_manager.set_model(params)
            return _config_set(params)

        if method == "commands.catalog":
            return _commands_catalog(params)

        if method == "command.dispatch":
            return _command_dispatch(params)

        if method == "complete.path":
            return _complete_path(params)

        if method == "input.detect_drop":
            return {"matched": False}

        if method == "terminal.resize":
            return {"ok": True}

        if method == "session.create":
            record = self._session_manager.create_session(params)
            payload = record.info.payload()
            self._emit("session.info", payload, session_id=record.session_id)
            response: dict[str, Any] = {"session_id": record.session_id, "info": payload}
            if record.catalog_warnings:
                response["catalog_warnings"] = list(record.catalog_warnings)
            return response

        if method == "session.close":
            return self._session_manager.close(params)

        if method == "session.active_list":
            return self._session_manager.active_list(params)

        if method == "session.activate":
            return self._session_manager.activate(params)

        if method == "session.list":
            return self._session_manager.list_sessions(params)

        if method == "session.most_recent":
            return self._session_manager.most_recent(params)

        if method == "session.resume":
            return self._session_manager.resume(params)

        if method == "session.delete":
            return self._session_manager.delete(params)

        if method == "session.title":
            return self._session_manager.title(params)

        if method == "session.usage":
            return self._session_manager.usage(params)

        if method == "model.options":
            return self._session_manager.model_options(params)

        if method == "preset.options":
            return self._session_manager.preset_options(params)

        if method == "permission.rules":
            return self._session_manager.permission_rules(params)

        if method == "permission.rule.revoke":
            return self._session_manager.permission_revoke(params)

        if method == "rollback.list":
            return self._session_manager.rollback_list(params)

        if method == "rollback.diff":
            return self._session_manager.rollback_diff(params)

        if method == "rollback.restore":
            return self._session_manager.rollback_restore(params)

        if method == "rollback.undo":
            return self._session_manager.rollback_undo(params)

        if method in {"model.save_key", "model.disconnect"}:
            raise PermissionError(
                "credential changes are not supported by the Raygent TUI gateway; "
                "configure provider API keys outside the picker"
            )

        if method == "approval.respond":
            return self._permission_bridge.respond(params)

        if method in {"session.prompt", "prompt.submit"}:
            self._emit("status.update", {"kind": "busy", "text": "running"})
            try:
                response = self._session_manager.prompt(
                    params,
                    on_message=self._handle_sdk_message,
                    on_kernel_event=self._handle_kernel_event,
                    on_stream_event=self._handle_stream_event,
                )
                usage = response.get("usage")
                if isinstance(usage, Mapping):
                    self._emit(
                        "usage.update",
                        usage,
                        session_id=str(response.get("session_id") or ""),
                    )
                return response
            except Exception as exc:
                self._emit("error", {"message": str(exc)})
                raise
            finally:
                self._emit("status.update", {"kind": "idle", "text": "ready"})

        if method in {"session.abort", "session.interrupt"}:
            return self._session_manager.abort(params)

        return None

    def _emit(
        self,
        event_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        session_id: str | None = None,
    ) -> None:
        if self._event_sink is not None:
            self._event_sink(event_frame(event_type, payload, session_id=session_id))

    def _handle_sdk_message(self, message: object) -> None:
        for event in sdk_message_to_ui_events(message):
            if event.type == "message.complete":
                self._session_manager.record_assistant_message(
                    event.session_id,
                    event.payload.get("text") if event.payload else None,
                )
            self._emit(event.type, event.payload, session_id=event.session_id)

    def _handle_kernel_event(self, event: object) -> None:
        for mapped in kernel_event_to_ui_events(event):
            self._emit(mapped.type, mapped.payload, session_id=mapped.session_id)

    def _handle_stream_event(self, event: object) -> None:
        for mapped in stream_event_to_ui_events(event):
            self._emit(mapped.type, mapped.payload, session_id=mapped.session_id)


_DEFAULT_SERVER = GatewayServer()


def _params(req: Mapping[str, Any]) -> Mapping[str, Any]:
    params = req.get("params", {})
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise ValueError("params must be an object")
    return params


def _config_get(params: Mapping[str, Any]) -> dict[str, Any]:
    key = params.get("key")
    if key == "full":
        return {
            "config": {
                "display": {
                    "bell_on_complete": False,
                    "busy_input_mode": "queue",
                    "details_mode": "auto",
                    "inline_diffs": False,
                    "mouse_tracking": True,
                    "show_cost": False,
                    "show_reasoning": False,
                    "streaming": True,
                    "thinking_mode": "hidden",
                    "tui_agents_nudge": False,
                    "tui_auto_resume_recent": False,
                    "tui_compact": True,
                    "tui_mouse": True,
                    "tui_status_indicator": "dots",
                    "tui_statusbar": "bottom",
                },
                "paste_collapse_char_threshold": 4000,
                "paste_collapse_threshold": 8,
                "voice": {},
            }
        }
    if key == "mtime":
        return {"mtime": 0}

    value_map = {
        "busy": "queue",
        "details_mode": "auto",
        "fast": "off",
        "indicator": "dots",
        "reasoning": "off",
        "skin": "default",
    }
    value = value_map.get(key, "")
    return {"display": value, "value": value}


def _config_set(params: Mapping[str, Any]) -> dict[str, Any]:
    key = params.get("key")
    value = params.get("value")
    if not isinstance(key, str) or not key:
        raise ValueError("config key is required")
    if not isinstance(value, str):
        value = "" if value is None else str(value)
    return {
        "value": value,
        "warning": f"config key {key!r} is local display metadata only in this gateway",
    }


def _workspace_cwd(params: Mapping[str, Any]) -> str:
    raw = params.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    for key in ("RAYGENT_TUI_WORKSPACE_CWD", "RAYGENT_CWD"):
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    return os.getcwd()


def _commands_catalog(params: Mapping[str, Any]) -> dict[str, Any]:
    caps = resolve_workspace_capabilities(_workspace_cwd(params))
    rows = _workspace_skill_rows(caps)
    canon: dict[str, str] = {}
    pairs: list[list[str]] = []
    sub: dict[str, list[str]] = {}
    for skill, command, description in rows:
        pairs.append([command, description])
        canon[command] = command
        aliases: list[str] = []
        for alias in skill.aliases:
            alias_command = f"/{alias}"
            canon[alias_command] = command
            aliases.append(alias_command)
        if aliases:
            sub[command] = aliases

    categories: list[dict[str, object]] = []
    if pairs:
        categories.append({"name": "Workspace Skills", "pairs": pairs})

    response: dict[str, Any] = {
        "canon": canon,
        "categories": categories,
        "pairs": pairs,
        "skill_count": len(pairs),
        "sub": sub,
    }
    warning = _capability_warning(caps)
    if warning:
        response["warning"] = warning
    return response


def _command_dispatch(params: Mapping[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("command name is required")
    arg = params.get("arg")
    session_id = params.get("session_id")
    command = render_workspace_skill_command(
        _workspace_cwd(params),
        arg=arg if isinstance(arg, str) else "",
        name=name.strip(),
        session_id=session_id if isinstance(session_id, str) else None,
    )
    return command.payload()


def _workspace_skill_rows(
    caps: WorkspaceCapabilities,
) -> list[tuple[WorkspaceSkillSummary, str, str]]:
    if not caps.skills_enabled or caps.errors:
        return []
    rows: list[tuple[WorkspaceSkillSummary, str, str]] = []
    for skill in caps.skills:
        if skill.disabled_reason or not skill.user_invocable:
            continue
        command = f"/{skill.name}"
        description = skill.description or "Workspace skill"
        rows.append((skill, command, description))
    return rows


def _capability_warning(caps: WorkspaceCapabilities) -> str | None:
    messages = [*caps.errors[:3], *caps.warnings[:3]]
    if not messages:
        return None
    return "; ".join(messages)


def dispatch(req: Any) -> Optional[dict[str, Any]]:
    """Compatibility wrapper over the process-global gateway server."""

    return _DEFAULT_SERVER.dispatch(req)


__all__ = ["GatewayServer", "dispatch", "event_frame", "ready_event"]
