"""Workspace-scoped Raygent TUI session catalog.

The catalog is TUI-owned product state. It records bounded facts about sessions
created from a workspace so `/sessions` can show previous rows after restart.
It is not a Raygent runtime, recovery service, transcript store, or authority
handle.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Any, BinaryIO, Iterator

from tui_gateway.state_paths import (
    legacy_session_catalog_path,
    session_catalog_path,
)

CATALOG_SCHEMA_VERSION = 1
CATALOG_RELATIVE_PATH = Path(".raygent") / "tui" / "session-catalog.json"
MAX_CATALOG_RECORD_CHARS = 20_000
MAX_CATALOG_STRING_CHARS = 2_000
MAX_CATALOG_ITEMS = 200
CATALOG_LOCK_TIMEOUT_S = 5.0
_CATALOG_LOCK_POLL_S = 0.01

_STATUSES = frozenset({"cataloged", "closed", "deleted", "live", "recovery_staged"})
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|apikey|credential|password|secret|token)", re.I)
_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*=|token\s*=|password\s*=|secret\s*=)",
    re.I,
)
_ABSOLUTE_PATH_RE = re.compile(r"^(?:~(?:/|$)|/|[A-Za-z]:\\)")
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[Path, threading.RLock] = {}

JsonPrimitive = str | int | float | bool | None
JsonValue = JsonPrimitive | list["JsonValue"] | dict[str, "JsonValue"]


class SessionCatalogError(ValueError):
    """Raised when catalog input violates the bounded safe-data contract."""


@dataclass(frozen=True)
class SessionCatalogRecord:
    """Bounded product record for one Raygent TUI session."""

    session_id: str
    created_at: float
    last_active_at: float
    status: str = "cataloged"
    title: str = ""
    preview: str = ""
    message_count: int = 0
    model: str | None = None
    provider_profile: str | None = None
    runtime_profile: Mapping[str, Any] = field(default_factory=dict)
    workspace_profile: Mapping[str, Any] = field(default_factory=dict)
    workspace_profile_hash: str | None = None
    runtime_identity: Mapping[str, Any] = field(default_factory=dict)
    closed_at: float | None = None
    source: str = "raygent_tui"

    def __post_init__(self) -> None:
        session_id = _non_empty_safe_string(self.session_id, "session_id")
        _require_timestamp(self.created_at, "created_at")
        _require_timestamp(self.last_active_at, "last_active_at")
        _require_status(self.status)
        _require_non_negative_int(self.message_count, "message_count")
        _require_optional_timestamp(self.closed_at, "closed_at")
        model = _optional_safe_string(self.model, "model")
        provider_profile = _optional_safe_string(self.provider_profile, "provider_profile")
        title = _safe_string(self.title, "title")
        preview = _safe_string(self.preview, "preview")
        source = _safe_string(self.source, "source")
        _require_optional_hash(self.workspace_profile_hash, "workspace_profile_hash")

        runtime_profile = _safe_mapping(self.runtime_profile, "runtime_profile")
        workspace_profile = _safe_mapping(self.workspace_profile, "workspace_profile")
        runtime_identity = _safe_mapping(self.runtime_identity, "runtime_identity")
        profile_hash = self.workspace_profile_hash or (
            workspace_profile_fingerprint(workspace_profile) if workspace_profile else None
        )

        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(self, "model", model)
        object.__setattr__(self, "provider_profile", provider_profile)
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "preview", preview)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "runtime_profile", runtime_profile)
        object.__setattr__(self, "workspace_profile", workspace_profile)
        object.__setattr__(self, "runtime_identity", runtime_identity)
        object.__setattr__(self, "workspace_profile_hash", profile_hash)

        _require_record_bound(to_json_dict(self), "session catalog record")

    def with_updates(self, **updates: Any) -> SessionCatalogRecord:
        """Return a validated copy with changed fields."""

        return replace(self, **updates)


@dataclass(frozen=True)
class SessionCatalogReadResult:
    records: tuple[SessionCatalogRecord, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionCatalogWriteResult:
    ok: bool
    warnings: tuple[str, ...] = ()


class SessionCatalogStore:
    """Small JSON catalog store rooted inside one workspace."""

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        catalog_path: str | Path | None = None,
    ) -> None:
        self.workspace_root = _resolve_workspace_root(workspace_root)
        self.path = catalog_path_for_workspace(
            self.workspace_root,
            catalog_path=catalog_path,
        )
        self.legacy_path = legacy_catalog_path_for_workspace(self.workspace_root)

    def list_records(
        self,
        *,
        include_deleted: bool = False,
        limit: int = MAX_CATALOG_ITEMS,
    ) -> SessionCatalogReadResult:
        result = self._read_all()
        records = [
            record
            for record in result.records
            if include_deleted or record.status != "deleted"
        ]
        records = sorted(
            records,
            key=lambda record: (
                -record.last_active_at,
                -record.created_at,
                record.session_id,
            ),
        )
        bounded_limit = max(0, min(limit, MAX_CATALOG_ITEMS))
        return SessionCatalogReadResult(
            records=tuple(records[:bounded_limit]),
            warnings=result.warnings,
        )

    def get(self, session_id: str) -> SessionCatalogRecord | None:
        session_id = _non_empty_safe_string(session_id, "session_id")
        for record in self._read_all().records:
            if record.session_id == session_id and record.status != "deleted":
                return record
        return None

    def upsert(self, record: SessionCatalogRecord) -> SessionCatalogWriteResult:
        with _catalog_mutation_lock(self.path):
            current = self._read_all()
            records = {existing.session_id: existing for existing in current.records}
            existing = records.get(record.session_id)
            if (
                existing is not None
                and existing.status == "deleted"
                and record.status != "deleted"
            ):
                return SessionCatalogWriteResult(
                    ok=False,
                    warnings=(
                        *current.warnings,
                        "session catalog tombstone preserved; use an explicit "
                        "migration before reusing the deleted session id",
                    ),
                )
            records[record.session_id] = record
            self._write_all(tuple(records.values()))
            return SessionCatalogWriteResult(ok=True, warnings=current.warnings)

    def delete(
        self,
        session_id: str,
        *,
        tombstone: bool = False,
    ) -> SessionCatalogWriteResult:
        session_id = _non_empty_safe_string(session_id, "session_id")
        with _catalog_mutation_lock(self.path):
            current = self._read_all()
            next_records: list[SessionCatalogRecord] = []
            found = False
            for record in current.records:
                if record.session_id != session_id:
                    next_records.append(record)
                    continue
                found = True
                if tombstone:
                    next_records.append(
                        record.with_updates(
                            status="deleted",
                            closed_at=record.closed_at or time.time(),
                            last_active_at=time.time(),
                        )
                    )
            if found:
                self._write_all(tuple(next_records))
            return SessionCatalogWriteResult(ok=found, warnings=current.warnings)

    def _read_all(self) -> SessionCatalogReadResult:
        paths = [self.legacy_path, self.path] if self.legacy_path != self.path else [self.path]
        merged: dict[str, SessionCatalogRecord] = {}
        warnings: list[str] = []
        for path in paths:
            result = self._read_path(path)
            warnings.extend(result.warnings)
            for record in result.records:
                merged[record.session_id] = record
        return SessionCatalogReadResult(
            records=tuple(merged.values()),
            warnings=tuple(warnings),
        )

    def _read_path(self, path: Path) -> SessionCatalogReadResult:
        if not path.exists():
            return SessionCatalogReadResult(records=())
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return SessionCatalogReadResult(
                records=(),
                warnings=(f"session catalog unreadable: {_bounded(str(exc))}",),
            )
        if not isinstance(raw, Mapping):
            return SessionCatalogReadResult(
                records=(),
                warnings=("session catalog root is not an object",),
            )
        if raw.get("schema_version") != CATALOG_SCHEMA_VERSION:
            return SessionCatalogReadResult(
                records=(),
                warnings=("session catalog schema version is unsupported",),
            )
        raw_records = raw.get("sessions", [])
        if not isinstance(raw_records, Sequence) or isinstance(raw_records, (str, bytes)):
            return SessionCatalogReadResult(
                records=(),
                warnings=("session catalog sessions field is invalid",),
            )
        records: list[SessionCatalogRecord] = []
        warnings: list[str] = []
        for index, raw_record in enumerate(raw_records):
            if not isinstance(raw_record, Mapping):
                warnings.append(f"session catalog row {index} is invalid")
                continue
            try:
                records.append(record_from_json_dict(raw_record))
            except SessionCatalogError as exc:
                warnings.append(f"session catalog row {index} skipped: {_bounded(str(exc))}")
        return SessionCatalogReadResult(records=tuple(records), warnings=tuple(warnings))

    def _write_all(self, records: tuple[SessionCatalogRecord, ...]) -> None:
        payload = {
            "schema_version": CATALOG_SCHEMA_VERSION,
            "sessions": [to_json_dict(record) for record in records],
        }
        _require_record_bound(payload, "session catalog")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp.replace(self.path)


def _thread_lock_for(path: Path) -> threading.RLock:
    key = path.expanduser().resolve()
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def _catalog_mutation_lock(path: Path) -> Iterator[None]:
    thread_lock = _thread_lock_for(path)
    deadline = time.monotonic() + CATALOG_LOCK_TIMEOUT_S
    if not thread_lock.acquire(timeout=_remaining_lock_time(deadline)):
        raise SessionCatalogError("timed out waiting for session catalog thread lock")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(f".{path.name}.lock")
        with lock_path.open("a+b") as handle:
            _prepare_lock_file(handle)
            _acquire_file_lock(handle, deadline=deadline)
            try:
                yield
            finally:
                _release_file_lock(handle)
    finally:
        thread_lock.release()


def _prepare_lock_file(handle: BinaryIO) -> None:
    handle.seek(0, os.SEEK_END)
    if handle.tell() == 0:
        handle.write(b"\0")
        handle.flush()
    handle.seek(0)


def _remaining_lock_time(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


def _acquire_file_lock(handle: BinaryIO, *, deadline: float) -> None:
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except (BlockingIOError, OSError):
            if time.monotonic() >= deadline:
                raise SessionCatalogError(
                    "timed out waiting for session catalog process lock"
                ) from None
            time.sleep(_CATALOG_LOCK_POLL_S)


def _release_file_lock(handle: BinaryIO) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def catalog_path_for_workspace(
    workspace_root: str | Path,
    *,
    catalog_path: str | Path | None = None,
) -> Path:
    """Return the primary catalog path for one workspace."""

    root = _resolve_workspace_root(workspace_root)
    if catalog_path is None:
        return session_catalog_path(root)
    path = Path(catalog_path).expanduser().resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise SessionCatalogError("session catalog path must stay under workspace") from exc
    return path


def legacy_catalog_path_for_workspace(workspace_root: str | Path) -> Path:
    return legacy_session_catalog_path(_resolve_workspace_root(workspace_root))


def new_catalog_record(
    *,
    session_id: str,
    created_at: float | None = None,
    last_active_at: float | None = None,
    status: str = "cataloged",
    title: str = "",
    preview: str = "",
    message_count: int = 0,
    model: str | None = None,
    provider_profile: str | None = None,
    runtime_profile: Mapping[str, Any] | None = None,
    workspace_profile: Mapping[str, Any] | None = None,
    runtime_identity: Mapping[str, Any] | None = None,
    closed_at: float | None = None,
    source: str = "raygent_tui",
) -> SessionCatalogRecord:
    now = time.time()
    return SessionCatalogRecord(
        session_id=session_id,
        created_at=now if created_at is None else created_at,
        last_active_at=now if last_active_at is None else last_active_at,
        status=status,
        title=title,
        preview=preview,
        message_count=message_count,
        model=model,
        provider_profile=provider_profile,
        runtime_profile=runtime_profile or {},
        workspace_profile=workspace_profile or {},
        runtime_identity=runtime_identity or {},
        closed_at=closed_at,
        source=source,
    )


def record_from_json_dict(raw: Mapping[str, Any]) -> SessionCatalogRecord:
    return SessionCatalogRecord(
        session_id=_field_str(raw, "session_id"),
        created_at=_field_float(raw, "created_at"),
        last_active_at=_field_float(raw, "last_active_at"),
        status=_field_str(raw, "status", default="cataloged"),
        title=_field_str(raw, "title", default=""),
        preview=_field_str(raw, "preview", default=""),
        message_count=_field_int(raw, "message_count", default=0),
        model=_field_optional_str(raw, "model"),
        provider_profile=_field_optional_str(raw, "provider_profile"),
        runtime_profile=_field_mapping(raw, "runtime_profile"),
        workspace_profile=_field_mapping(raw, "workspace_profile"),
        workspace_profile_hash=_field_optional_str(raw, "workspace_profile_hash"),
        runtime_identity=_field_mapping(raw, "runtime_identity"),
        closed_at=_field_optional_float(raw, "closed_at"),
        source=_field_str(raw, "source", default="raygent_tui"),
    )


def to_json_dict(record: SessionCatalogRecord) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "created_at": record.created_at,
        "last_active_at": record.last_active_at,
        "message_count": record.message_count,
        "session_id": record.session_id,
        "source": record.source,
        "status": record.status,
        "title": record.title,
    }
    if record.preview:
        payload["preview"] = record.preview
    if record.model:
        payload["model"] = record.model
    if record.provider_profile:
        payload["provider_profile"] = record.provider_profile
    if record.runtime_profile:
        payload["runtime_profile"] = dict(record.runtime_profile)
    if record.workspace_profile:
        payload["workspace_profile"] = dict(record.workspace_profile)
    if record.workspace_profile_hash:
        payload["workspace_profile_hash"] = record.workspace_profile_hash
    if record.runtime_identity:
        payload["runtime_identity"] = dict(record.runtime_identity)
    if record.closed_at is not None:
        payload["closed_at"] = record.closed_at
    return payload


def workspace_profile_fingerprint(profile: Mapping[str, Any]) -> str:
    safe = _safe_mapping(profile, "workspace_profile")
    encoded = json.dumps(safe, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


def _resolve_workspace_root(value: str | Path) -> Path:
    root = Path(value).expanduser().resolve()
    if root.name == "":
        raise SessionCatalogError("workspace_root is required")
    return root


def _safe_mapping(value: Mapping[str, Any], field: str) -> dict[str, JsonValue]:
    if not isinstance(value, Mapping):
        raise SessionCatalogError(f"{field} must be an object")
    safe = _safe_json_value(value, field)
    if not isinstance(safe, dict):
        raise SessionCatalogError(f"{field} must be an object")
    return safe


def _safe_json_value(value: Any, field: str) -> JsonValue:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise SessionCatalogError(f"{field} must be finite")
        return value
    if isinstance(value, str):
        return _safe_string(value, field)
    if isinstance(value, Mapping):
        safe: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise SessionCatalogError(f"{field} keys must be non-empty strings")
            key = key.strip()
            if _SECRET_KEY_RE.search(key):
                raise SessionCatalogError(f"{field}.{key} looks like a secret field")
            safe[key] = _safe_json_value(item, f"{field}.{key}")
        return safe
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        return [
            _safe_json_value(item, f"{field}[]")
            for item in value[:MAX_CATALOG_ITEMS]
        ]
    raise SessionCatalogError(f"{field} must be JSON-compatible")


def _safe_string(value: str, field: str) -> str:
    text = value.strip()
    if _SECRET_VALUE_RE.search(text):
        raise SessionCatalogError(f"{field} looks like a secret value")
    if _ABSOLUTE_PATH_RE.search(text):
        raise SessionCatalogError(f"{field} looks like a raw local path")
    return _bounded(text)


def _bounded(value: str, max_chars: int = MAX_CATALOG_STRING_CHARS) -> str:
    if len(value) <= max_chars:
        return value
    return value[: max_chars - 1].rstrip() + "…"


def _require_record_bound(value: Mapping[str, Any], field: str) -> None:
    try:
        encoded = json.dumps(value, sort_keys=True)
    except TypeError as exc:
        raise SessionCatalogError(f"{field} must be JSON-compatible") from exc
    if len(encoded) > MAX_CATALOG_RECORD_CHARS:
        raise SessionCatalogError(f"{field} is too large")


def _non_empty_safe_string(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SessionCatalogError(f"{field} is required")
    return _safe_string(value, field)


def _require_status(value: str) -> None:
    if value not in _STATUSES:
        raise SessionCatalogError(f"status must be one of {sorted(_STATUSES)}")


def _require_timestamp(value: float, field: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise SessionCatalogError(f"{field} must be a non-negative timestamp")
    numeric = float(value)
    if numeric != numeric or numeric in (float("inf"), float("-inf")) or numeric < 0:
        raise SessionCatalogError(f"{field} must be a non-negative timestamp")


def _require_optional_timestamp(value: float | None, field: str) -> None:
    if value is not None:
        _require_timestamp(value, field)


def _require_non_negative_int(value: int, field: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SessionCatalogError(f"{field} must be a non-negative integer")


def _optional_safe_string(value: str | None, field: str) -> str | None:
    if value is not None:
        return _safe_string(value, field)
    return None


def _require_optional_hash(value: str | None, field: str) -> None:
    if value is None:
        return
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise SessionCatalogError(f"{field} must be a sha256 hex digest")


def _field_str(raw: Mapping[str, Any], key: str, *, default: str | None = None) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str):
        raise SessionCatalogError(f"{key} must be a string")
    return _safe_string(value, key)


def _field_optional_str(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise SessionCatalogError(f"{key} must be a string")
    return _safe_string(value, key)


def _field_float(raw: Mapping[str, Any], key: str) -> float:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise SessionCatalogError(f"{key} must be a number")
    numeric = float(value)
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        raise SessionCatalogError(f"{key} must be finite")
    return numeric


def _field_optional_float(raw: Mapping[str, Any], key: str) -> float | None:
    value = raw.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise SessionCatalogError(f"{key} must be a number")
    numeric = float(value)
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        raise SessionCatalogError(f"{key} must be finite")
    return numeric


def _field_int(raw: Mapping[str, Any], key: str, *, default: int = 0) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise SessionCatalogError(f"{key} must be an integer")
    return value


def _field_mapping(raw: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = raw.get(key, {})
    if not isinstance(value, Mapping):
        raise SessionCatalogError(f"{key} must be an object")
    return value


__all__ = [
    "CATALOG_RELATIVE_PATH",
    "CATALOG_SCHEMA_VERSION",
    "SessionCatalogError",
    "SessionCatalogReadResult",
    "SessionCatalogRecord",
    "SessionCatalogStore",
    "SessionCatalogWriteResult",
    "catalog_path_for_workspace",
    "new_catalog_record",
    "record_from_json_dict",
    "to_json_dict",
    "workspace_profile_fingerprint",
]
