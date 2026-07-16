"""Request dispatch for the Raygent TUI gateway.

Answers gateway handshake requests, owns the Raygent SDK session lifecycle
needed by the core chat shell, and transports Raygent's public typed display
chronology without reclassifying or enriching it.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import os
import re
import shlex
import struct
import tempfile
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Optional

from tui_gateway import __version__ as GATEWAY_VERSION
from tui_gateway.display_protocol import (
    display_event_payload,
    kernel_event_to_ui_events,
    sdk_message_to_ui_events,
)
from tui_gateway.permissions import GatewayPermissionBridge
from tui_gateway.session import GatewaySessionBusyError, GatewaySessionManager
from tui_gateway.skins import SkinService
from tui_gateway.workspace_capabilities import (
    WorkspaceCapabilities,
    WorkspaceSkillSummary,
    render_workspace_skill_command,
    resolve_workspace_capabilities,
)

try:  # pragma: no cover - import guard for source checkout skew
    from raygent_harness.sdk import RaygentSessionBusyError
except Exception:  # pragma: no cover - environment guard
    RaygentSessionBusyError = None  # type: ignore[assignment]

try:  # pragma: no cover - import guard for source checkout skew
    from raygent_harness.core.query_engine import SessionBusyError as RaygentKernelSessionBusyError
except Exception:  # pragma: no cover - environment guard
    RaygentKernelSessionBusyError = None  # type: ignore[assignment]

GATEWAY_NAME = "raygent"
PROTOCOL_VERSION = "0"
GatewayEventSink = Callable[[dict[str, Any]], None]
GatewayResponseSink = Callable[[dict[str, Any]], object]
SESSION_BUSY_ERROR_CODE = -32020
SESSION_BUSY_ERROR_KIND = "session_busy"
CORE_CHAT_CAPABILITIES = [
    "session.lifecycle",
    "assistant.message_events",
    "core_chat.compatibility",
    "display.typed_v1",
    "kernel.metadata_activity",
    "permission.approval_bridge",
    "permission.saved_rules",
    "checkpoint.rollback",
    "session.usage",
    "session.compaction",
    "session.export_markdown",
    "session.last_assistant",
    "session.copy_text",
    "session.artifact_browser",
    "completion.slash",
    "input.drop_detection",
]
_LONG_HANDLER_METHODS = frozenset({"session.compress", "session.prompt", "prompt.submit"})
_MAX_PATH_COMPLETIONS = 30
_MAX_SLASH_COMPLETIONS = 30
_MAX_ERROR_MESSAGE_CHARS = 500
_MAX_DROP_NOTE_CHARS = 1000
_MAX_PASTE_COLLAPSE_BYTES = 4 * 1024 * 1024
_LOCAL_ERROR_PATH_RE = re.compile(
    r"(?ix)(?:"
    r"\"(?:~?/|/)(?:[^\"\\]|\\.)+\""
    r"|'(?:~?/|/)[^']+'"
    r"|(?<![\w:/])(?:~?/|/)(?!/)[^\s'\"<>;,]+"
    r"|(?<![A-Z0-9])[A-Z]:[\\/][^\s'\"<>;,]+"
    r")"
)
_AUTHORIZATION_ERROR_RE = re.compile(
    r"(?i)\bauthorization\s*[:=]\s*(?:"
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|(?:bearer\s+)?[^\s,;]+)"
)
_BEARER_ERROR_RE = re.compile(r"(?i)\bbearer\s+[^\s,;]+")
_SECRET_ERROR_RE = re.compile(
    r"(?i)\b([a-z0-9_-]*(?:api[_-]?key|credential|password|secret|token)[a-z0-9_-]*)"
    r"\s*[:=]\s*(?:\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|[^\s,;]+)"
)
_SUPPORTED_IMAGE_MEDIA = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SESSION_BUSY_ERROR_TYPES = tuple(
    exc_type
    for exc_type in (
        GatewaySessionBusyError,
        RaygentSessionBusyError,
        RaygentKernelSessionBusyError,
    )
    if exc_type is not None
)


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


def _default_workspace_cwd() -> str:
    for key in ("RAYGENT_TUI_WORKSPACE_CWD", "RAYGENT_CWD"):
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    return os.getcwd()


def ready_event(*, skin_service: SkinService | None = None) -> dict[str, Any]:
    """The first frame the gateway emits, mirroring the UI's expected shape."""
    service = skin_service or SkinService(_default_workspace_cwd())
    return event_frame(
        "gateway.ready",
        {
            "gateway": GATEWAY_NAME,
            "protocol": PROTOCOL_VERSION,
            "version": GATEWAY_VERSION,
            "capabilities": CORE_CHAT_CAPABILITIES,
            "skin": service.descriptor(),
        },
    )


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def _error(
    req_id: Any,
    code: int,
    message: str,
    *,
    data: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": _bounded_error_message(message)}
    if data is not None:
        error["data"] = dict(data)
    return {"jsonrpc": "2.0", "error": error, "id": req_id}


def _bounded_error_message(message: object, *, fallback: str = "request failed") -> str:
    text = str(message or fallback).replace("\x00", "").strip() or fallback
    text = _AUTHORIZATION_ERROR_RE.sub("Authorization=[redacted]", text)
    text = _BEARER_ERROR_RE.sub("Bearer [redacted]", text)
    text = _SECRET_ERROR_RE.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _LOCAL_ERROR_PATH_RE.sub("[path]", text)
    return text if len(text) <= _MAX_ERROR_MESSAGE_CHARS else f"{text[: _MAX_ERROR_MESSAGE_CHARS - 1]}…"


def _session_busy_error(req_id: Any, exc: BaseException) -> dict[str, Any]:
    return _error(
        req_id,
        SESSION_BUSY_ERROR_CODE,
        _bounded_error_message(str(exc), fallback="session busy"),
        data={
            "kind": SESSION_BUSY_ERROR_KIND,
            "retryable": True,
        },
    )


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


def _complete_slash(params: Mapping[str, Any]) -> dict[str, Any]:
    raw = params.get("word", params.get("input", ""))
    if not isinstance(raw, str):
        raw = ""
    word = raw[1:] if raw.startswith("/") else raw
    if any(ch.isspace() for ch in word):
        return {"items": []}

    query = word.lower()
    caps = resolve_workspace_capabilities(_workspace_cwd(params))
    hits: list[tuple[int, str, str]] = []
    for skill, command, description in _workspace_skill_rows(caps):
        aliases = tuple(f"/{alias}" for alias in skill.aliases)
        rank = _slash_completion_rank(query, command, aliases)
        if rank is None:
            continue
        hits.append((rank, command, description))

    hits.sort(key=lambda item: (item[0], item[1].lower()))
    return {
        "items": [
            {"display": command, "meta": description, "text": command.removeprefix("/")}
            for _, command, description in hits[:_MAX_SLASH_COMPLETIONS]
        ]
    }


def _slash_completion_rank(query: str, command: str, aliases: tuple[str, ...]) -> int | None:
    name = command.removeprefix("/").lower()
    alias_names = tuple(alias.removeprefix("/").lower() for alias in aliases)
    if not query:
        return 0
    if name.startswith(query):
        return 1
    if any(alias.startswith(query) for alias in alias_names):
        return 2
    if query in name or any(query in alias for alias in alias_names):
        return 3
    return None


def _input_detect_drop(params: Mapping[str, Any]) -> dict[str, Any]:
    match = _detect_local_file(params.get("text"), cwd=_completion_cwd(params))
    if match is None:
        return {"matched": False}

    path, remainder = match
    return _drop_payload(path, cwd=_completion_cwd(params), remainder=remainder, matched=True)


def _image_attach(params: Mapping[str, Any]) -> dict[str, Any]:
    match = _detect_local_file(params.get("path"), cwd=_completion_cwd(params))
    if match is None:
        raise ValueError("image path is required")

    path, remainder = match
    if not _is_supported_image(path):
        raise ValueError(f"unsupported image file: {path.name}")

    payload = _drop_payload(path, cwd=_completion_cwd(params), remainder=remainder, matched=False)
    result = {
        key: value
        for key, value in payload.items()
        if key in {"height", "name", "token_estimate", "width"}
    }
    result["remainder"] = payload["text"]
    return result


def _clipboard_paste(params: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "attached": False,
        "message": (
            "clipboard image paste is not supported by this gateway yet; "
            "paste or drop a local image file path instead"
        ),
    }


def _paste_collapse(params: Mapping[str, Any]) -> dict[str, Any]:
    raw = params.get("text")
    if not isinstance(raw, str) or not raw:
        return {}
    encoded = raw.encode("utf-8")
    if len(encoded) > _MAX_PASTE_COLLAPSE_BYTES:
        raise ValueError("paste is too large to collapse")

    root = Path(os.environ.get("RAYGENT_TUI_PASTE_DIR") or tempfile.gettempdir()) / "raygent-tui-pastes"
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(encoded).hexdigest()[:16]
    with tempfile.NamedTemporaryFile(
        "w",
        delete=False,
        dir=root,
        encoding="utf-8",
        prefix=f"paste-{digest}-",
        suffix=".txt",
    ) as handle:
        handle.write(raw)
        return {"path": handle.name}


def _detect_local_file(raw: object, *, cwd: str) -> tuple[Path, str] | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or "\n" in text:
        return None

    for candidate, remainder in _drop_candidates(text):
        path = _coerce_local_path(candidate, cwd=cwd)
        if path is None:
            continue
        try:
            if path.is_file():
                return path, remainder.strip()
        except OSError:
            continue
    return None


def _drop_candidates(text: str) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = [(text, "")]
    try:
        tokens = shlex.split(text)
    except ValueError:
        return candidates

    for end in range(1, min(len(tokens), 8) + 1):
        candidates.append((" ".join(tokens[:end]), " ".join(tokens[end:])))

    deduped: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped


def _coerce_local_path(raw: str, *, cwd: str) -> Path | None:
    value = raw.strip().strip("\"'")
    if not value:
        return None

    if value.startswith("file://"):
        parsed = urllib.parse.urlparse(value)
        if parsed.netloc and parsed.netloc not in {"localhost", "127.0.0.1"}:
            return None
        value = urllib.parse.unquote(parsed.path)

    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(cwd) / path
    return path.resolve(strict=False)


def _drop_payload(path: Path, *, cwd: str, remainder: str, matched: bool) -> dict[str, Any]:
    is_image = _is_supported_image(path)
    display_path = _display_path(path, cwd=cwd)
    kind = "image path" if is_image else "file path"
    text = f"Attached {kind}: {display_path}"
    if is_image:
        text += "\n\nImage content is not embedded by the TUI; inspect the local path if tools allow."
    note = _bounded_drop_note(remainder)
    if note:
        text += f"\n\nOperator note: {note}"

    payload: dict[str, Any] = {
        "is_image": is_image,
        "matched": matched,
        "name": path.name,
        "text": text,
    }
    dimensions = _image_dimensions(path) if is_image else None
    if dimensions is not None:
        payload["width"], payload["height"] = dimensions
    estimate = _image_token_estimate(path) if is_image else None
    if estimate is not None:
        payload["token_estimate"] = estimate
    return payload


def _bounded_drop_note(value: str) -> str:
    note = " ".join(value.split())
    if len(note) <= _MAX_DROP_NOTE_CHARS:
        return note
    return f"{note[:_MAX_DROP_NOTE_CHARS]}... [truncated]"


def _display_path(path: Path, *, cwd: str) -> str:
    try:
        return str(path.relative_to(Path(cwd).resolve(strict=False)))
    except ValueError:
        return str(path)


def _is_supported_image(path: Path) -> bool:
    return _image_media_type(path) is not None


def _image_media_type(path: Path) -> str | None:
    suffix_type = _SUPPORTED_IMAGE_MEDIA.get(path.suffix.lower())
    try:
        with path.open("rb") as handle:
            header = handle.read(16)
    except OSError:
        return suffix_type

    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if header[:6] in {b"GIF87a", b"GIF89a"}:
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    return suffix_type


def _image_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as handle:
            header = handle.read(64 * 1024)
    except OSError:
        return None

    if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
        return struct.unpack(">II", header[16:24])
    if header[:6] in {b"GIF87a", b"GIF89a"} and len(header) >= 10:
        return struct.unpack("<HH", header[6:10])
    if header.startswith(b"\xff\xd8"):
        return _jpeg_dimensions(header)
    return None


def _jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    idx = 2
    while idx + 9 < len(data):
        if data[idx] != 0xFF:
            idx += 1
            continue
        marker = data[idx + 1]
        idx += 2
        if marker in {0xD8, 0xD9}:
            continue
        if idx + 2 > len(data):
            return None
        length = int.from_bytes(data[idx : idx + 2], "big")
        if length < 2 or idx + length > len(data):
            return None
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            height = int.from_bytes(data[idx + 3 : idx + 5], "big")
            width = int.from_bytes(data[idx + 5 : idx + 7], "big")
            return width, height
        idx += length
    return None


def _image_token_estimate(path: Path) -> int | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    return max(1, (size + 767) // 768)


class GatewayServer:
    """Stateful gateway request dispatcher."""

    def __init__(
        self,
        *,
        event_sink: GatewayEventSink | None = None,
        response_sink: GatewayResponseSink | None = None,
        permission_bridge: GatewayPermissionBridge | None = None,
        session_manager: GatewaySessionManager | None = None,
        skin_service: SkinService | None = None,
        async_long_handlers: bool = False,
        executor: concurrent.futures.Executor | None = None,
    ) -> None:
        self._event_sink = event_sink
        self._response_sink = response_sink
        self._permission_bridge = permission_bridge or GatewayPermissionBridge(
            self._emit_permission_event
        )
        self._session_manager = session_manager or GatewaySessionManager(
            permission_handler=self._permission_bridge,
        )
        set_display_callbacks = getattr(self._session_manager, "set_display_callbacks", None)
        if self._event_sink is not None and callable(set_display_callbacks):
            set_display_callbacks(
                on_diagnostic=self._handle_display_diagnostic,
                on_event=self._handle_display_event,
            )
        self._skin_service = skin_service or SkinService(_default_workspace_cwd())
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

    def ready_event(self) -> dict[str, Any]:
        return ready_event(skin_service=self._skin_service)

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

        close_all = getattr(self._session_manager, "close_all", None)
        if callable(close_all):
            close_all()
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
        except _SESSION_BUSY_ERROR_TYPES as exc:
            return None if is_notification else _session_busy_error(req_id, exc)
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
            }

        if method == "setup.status":
            return self._session_manager.setup_status()

        if method == "config.get":
            if params.get("key") == "skin":
                return self._skin_service.get()
            return _config_get(params)

        if method == "config.set":
            key = params.get("key")
            if key == "model":
                return self._session_manager.set_model(params)
            if key == "skin":
                response = self._skin_service.set_selection(params.get("value"))
                self._emit("skin.changed", response["skin"])
                return response
            return _config_set(params)

        if method == "commands.catalog":
            return _commands_catalog(params)

        if method == "command.dispatch":
            return _command_dispatch(params)

        if method == "complete.slash":
            return _complete_slash(params)

        if method == "complete.path":
            return _complete_path(params)

        if method == "clipboard.paste":
            return _clipboard_paste(params)

        if method == "image.attach":
            return _image_attach(params)

        if method == "paste.collapse":
            return _paste_collapse(params)

        if method == "input.detect_drop":
            return _input_detect_drop(params)

        if method == "terminal.resize":
            return {"ok": True}

        if method == "session.create":
            record = self._session_manager.create_session(params)
            payload = record.info.payload()
            self._refresh_profile_skin(payload, session_id=record.session_id)
            self._emit("session.info", payload, session_id=record.session_id)
            response: dict[str, Any] = {"session_id": record.session_id, "info": payload}
            if record.catalog_warnings:
                response["catalog_warnings"] = list(record.catalog_warnings)
            return response

        if method == "session.close":
            return self._session_manager.close(params)

        if method == "session.active_list":
            return self._with_pending_approval_counts(
                self._session_manager.active_list(params)
            )

        if method == "session.activate":
            response = self._with_pending_approvals(
                self._session_manager.activate(params)
            )
            self._refresh_profile_skin(
                response.get("info"),
                session_id=str(response.get("session_id") or ""),
            )
            return response

        if method == "session.list":
            return self._session_manager.list_sessions(params)

        if method == "session.activity":
            return self._session_manager.activity(params)

        if method == "session.most_recent":
            return self._session_manager.most_recent(params)

        if method == "session.resume":
            response = self._with_pending_approvals(
                self._session_manager.resume(params)
            )
            self._refresh_profile_skin(
                response.get("info"),
                session_id=str(response.get("session_id") or ""),
            )
            return response

        if method == "session.delete":
            return self._session_manager.delete(params)

        if method == "session.title":
            return self._session_manager.title(params)

        if method == "session.usage":
            return self._session_manager.usage(params)

        if method == "session.compress":
            return self._session_manager.compress(params)

        if method == "session.save":
            return self._session_manager.save(params)

        if method == "session.last_assistant":
            return self._session_manager.last_assistant(params)

        if method == "session.copy_text":
            return self._session_manager.copy_text(params)

        if method == "artifact.list":
            return self._session_manager.artifact_list(params)

        if method == "artifact.open":
            return self._session_manager.artifact_open(params)

        if method == "model.options":
            return self._session_manager.model_options(params)

        if method == "preset.options":
            return self._session_manager.preset_options(params)

        if method == "permission.rules":
            return self._session_manager.permission_rules(params)

        if method == "permission.rule.revoke":
            return self._session_manager.permission_revoke(params)

        if method == "reload.mcp":
            return self._session_manager.reload_mcp(params)

        if method == "tools.configure":
            return self._session_manager.tools_configure(params)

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
            target_session_id = self._session_manager.resolve_target_session_id(params)
            prompt_params = {**params, "session_id": target_session_id}
            self._emit(
                "status.update",
                {"kind": "busy", "text": "running"},
                session_id=target_session_id,
            )
            busy_rejected = False
            try:
                response = self._session_manager.prompt(
                    prompt_params,
                    on_message=self._handle_sdk_message,
                    on_kernel_event=self._handle_kernel_event,
                )
                usage = response.get("usage")
                if isinstance(usage, Mapping):
                    self._emit(
                        "usage.update",
                        usage,
                        session_id=str(response.get("session_id") or ""),
                    )
                return response
            except _SESSION_BUSY_ERROR_TYPES as exc:
                busy_rejected = True
                self._emit(
                    "error",
                    {"message": _bounded_error_message(exc)},
                    session_id=target_session_id,
                )
                raise
            except Exception as exc:
                self._emit(
                    "error",
                    {"message": _bounded_error_message(exc)},
                    session_id=target_session_id,
                )
                raise
            finally:
                if not busy_rejected:
                    self._emit(
                        "status.update",
                        {"kind": "idle", "text": "ready"},
                        session_id=target_session_id,
                    )

        if method in {"session.abort", "session.interrupt"}:
            return self._session_manager.abort(params)

        if method == "delegation.status":
            return self._session_manager.delegation_status(params)

        if method == "delegation.pause":
            return self._session_manager.delegation_pause(params)

        if method == "subagent.interrupt":
            return self._session_manager.subagent_interrupt(params)

        if method == "spawn_tree.save":
            return self._session_manager.spawn_tree_save(params)

        if method == "spawn_tree.list":
            return self._session_manager.spawn_tree_list(params)

        if method == "spawn_tree.load":
            return self._session_manager.spawn_tree_load(params)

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

    def _refresh_profile_skin(self, info: object, *, session_id: str) -> None:
        if not isinstance(info, Mapping):
            return
        runtime_profile = info.get("runtime_profile")
        preset = (
            runtime_profile.get("preset")
            if isinstance(runtime_profile, Mapping)
            else None
        )
        descriptor = self._skin_service.set_preset(preset)
        if descriptor is not None:
            self._emit("skin.changed", descriptor, session_id=session_id or None)

    def _with_pending_approvals(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        response = dict(payload)
        session_id = str(response.get("session_id") or "")
        revision, pending = self._permission_bridge.pending_snapshot(session_id)
        response["approval_revision"] = revision
        response["pending_approvals"] = list(pending)
        if pending:
            response["status"] = "waiting"
        return response

    def _with_pending_approval_counts(
        self,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        response = dict(payload)
        sessions = response.get("sessions")
        if not isinstance(sessions, list):
            return response
        rows: list[object] = []
        for item in sessions:
            if not isinstance(item, Mapping):
                rows.append(item)
                continue
            row = dict(item)
            session_id = str(row.get("id") or "")
            pending_count = self._permission_bridge.pending_count_for_session(session_id)
            if pending_count:
                row["pending_approval_count"] = pending_count
                row["status"] = "waiting"
            rows.append(row)
        response["sessions"] = rows
        return response

    def _emit_permission_event(
        self,
        event_type: str,
        payload: Mapping[str, Any],
        session_id: str | None,
    ) -> None:
        self._emit(event_type, payload, session_id=session_id)

    def _handle_sdk_message(self, message: object) -> None:
        for event in sdk_message_to_ui_events(message):
            if event.type == "message.complete":
                self._session_manager.record_assistant_message(
                    event.session_id,
                    event.payload.get("text") if event.payload else None,
                )
            self._emit(event.type, event.payload, session_id=event.session_id)

    def _handle_kernel_event(self, event: object) -> None:
        tool_catalog = self._session_manager.record_tool_catalog_event(event)
        if tool_catalog is not None:
            session_id, payload = tool_catalog
            self._emit("session.info", payload, session_id=session_id)
        context_usage = self._session_manager.record_context_usage_event(event)
        if context_usage is not None:
            session_id, payload = context_usage
            self._emit("usage.update", payload, session_id=session_id)
        for mapped in kernel_event_to_ui_events(event):
            self._emit(mapped.type, mapped.payload, session_id=mapped.session_id)

    def _handle_display_event(self, session_id: str, event: object) -> None:
        self._emit(
            "display.event",
            display_event_payload(event),
            session_id=session_id,
        )

    def _handle_display_diagnostic(self, session_id: str, code: str) -> None:
        try:
            self._emit(
                "display.diagnostic",
                {"code": code},
                session_id=session_id,
            )
        except Exception:
            pass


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
    return _default_workspace_cwd()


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
