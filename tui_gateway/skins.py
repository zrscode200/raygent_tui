"""Curated Raygent TUI skins and external selector persistence."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tui_gateway.state_paths import tui_state_dir

SKIN_SCHEMA_VERSION = 1
SKIN_SELECTIONS = (
    "auto",
    "raygent_dark",
    "raygent_light",
    "high_contrast",
    "profile",
    "iris",
)

_SKIN_LABELS = {
    "auto": "Auto",
    "raygent_dark": "Raygent Dark",
    "raygent_light": "Raygent Light",
    "high_contrast": "High Contrast",
    "profile": "Profile",
    "iris": "Iris",
}

_PROFILE_ACCENTS = {
    "minimal": {"dark": "#B8C0CC", "light": "#515B69"},
    "chat": {"dark": "#8CE7D1", "light": "#006B5E"},
    "durable_session": {"dark": "#7AA2F7", "light": "#315AA8"},
    "developer": {"dark": "#E5B85C", "light": "#8A5B00"},
    "full_agent": {"dark": "#C49AF2", "light": "#6D3AA8"},
}

_DARK_COLORS = {
    "primary": "#8CE7D1",
    "accent": "#7AA2F7",
    "border": "#C6A15B",
    "text": "#F4F7FA",
    "muted": "#94A3B8",
    "completionBg": "#101214",
    "completionCurrentBg": "#242A31",
    "completionMetaBg": "#101214",
    "completionMetaCurrentBg": "#242A31",
    "label": "#D9B86C",
    "ok": "#4ADE80",
    "error": "#FB7185",
    "warn": "#FBBF24",
    "prompt": "#8CE7D1",
    "sessionLabel": "#94A3B8",
    "sessionBorder": "#94A3B8",
    "statusBg": "#101214",
    "statusFg": "#E5E7EB",
    "statusGood": "#86EFAC",
    "statusWarn": "#FACC15",
    "statusBad": "#FB923C",
    "statusCritical": "#F87171",
    "selectionBg": "#263036",
    "diffAdded": "rgb(220,255,220)",
    "diffRemoved": "rgb(255,220,220)",
    "diffAddedWord": "rgb(36,138,61)",
    "diffRemovedWord": "rgb(207,34,46)",
    "shellDollar": "#4DABF7",
}

_LIGHT_COLORS = {
    "primary": "#006B5E",
    "accent": "#315AA8",
    "border": "#8A6A20",
    "text": "#17202A",
    "muted": "#546579",
    "completionBg": "#F7F9FC",
    "completionCurrentBg": "#D8E7F8",
    "completionMetaBg": "#F7F9FC",
    "completionMetaCurrentBg": "#D8E7F8",
    "label": "#745B16",
    "ok": "#1B7F4A",
    "error": "#B4233A",
    "warn": "#A15C00",
    "prompt": "#006B5E",
    "sessionLabel": "#546579",
    "sessionBorder": "#546579",
    "statusBg": "#F7F9FC",
    "statusFg": "#27313D",
    "statusGood": "#1B7F4A",
    "statusWarn": "#8A6A20",
    "statusBad": "#B65A1E",
    "statusCritical": "#A61B35",
    "selectionBg": "#D8E7F8",
    "diffAdded": "rgb(200,240,200)",
    "diffRemoved": "rgb(240,200,200)",
    "diffAddedWord": "rgb(27,94,32)",
    "diffRemovedWord": "rgb(183,28,28)",
    "shellDollar": "#1565C0",
}

_HIGH_CONTRAST_DARK = {
    **_DARK_COLORS,
    "primary": "#00FFD1",
    "accent": "#70A7FF",
    "border": "#FFFFFF",
    "text": "#FFFFFF",
    "muted": "#D0D7E2",
    "completionBg": "#000000",
    "completionCurrentBg": "#174E45",
    "completionMetaBg": "#000000",
    "completionMetaCurrentBg": "#174E45",
    "label": "#FFE066",
    "ok": "#00E676",
    "error": "#FF5C7A",
    "warn": "#FFD600",
    "prompt": "#00FFD1",
    "sessionLabel": "#D0D7E2",
    "sessionBorder": "#FFFFFF",
    "statusBg": "#000000",
    "statusFg": "#FFFFFF",
    "selectionBg": "#205C52",
}

_HIGH_CONTRAST_LIGHT = {
    **_LIGHT_COLORS,
    "primary": "#005A4C",
    "accent": "#003F9E",
    "border": "#000000",
    "text": "#000000",
    "muted": "#3D4652",
    "completionBg": "#FFFFFF",
    "completionCurrentBg": "#C7E5FF",
    "completionMetaBg": "#FFFFFF",
    "completionMetaCurrentBg": "#C7E5FF",
    "label": "#694F00",
    "ok": "#006B35",
    "error": "#A80024",
    "warn": "#7A4A00",
    "prompt": "#005A4C",
    "sessionLabel": "#3D4652",
    "sessionBorder": "#000000",
    "statusBg": "#FFFFFF",
    "statusFg": "#000000",
    "selectionBg": "#B8D9F5",
}

_IRIS_DARK = {
    **_DARK_COLORS,
    "primary": "#79D5DE",
    "accent": "#D49AF2",
    "border": "#D4B46A",
    "text": "#F7F3FA",
    "muted": "#AAA0B4",
    "completionBg": "#17141A",
    "completionCurrentBg": "#3B2A47",
    "completionMetaBg": "#17141A",
    "completionMetaCurrentBg": "#3B2A47",
    "label": "#D4B46A",
    "prompt": "#79D5DE",
    "sessionLabel": "#AAA0B4",
    "sessionBorder": "#B58CCB",
    "statusBg": "#17141A",
    "statusFg": "#F7F3FA",
    "selectionBg": "#3B2A47",
    "shellDollar": "#79D5DE",
}

_IRIS_LIGHT = {
    **_LIGHT_COLORS,
    "primary": "#006875",
    "accent": "#7A3F98",
    "border": "#80651B",
    "text": "#211D24",
    "muted": "#665C6E",
    "completionBg": "#FBF8FC",
    "completionCurrentBg": "#E9D9F0",
    "completionMetaBg": "#FBF8FC",
    "completionMetaCurrentBg": "#E9D9F0",
    "label": "#735B16",
    "prompt": "#006875",
    "sessionLabel": "#665C6E",
    "sessionBorder": "#7A3F98",
    "statusBg": "#FBF8FC",
    "statusFg": "#211D24",
    "selectionBg": "#E9D9F0",
    "shellDollar": "#006875",
}

_GLYPHS = {
    "disclosureClosed": "▸",
    "disclosureOpen": "▾",
    "focus": "▌",
    "product": "◆",
}


def detect_light_background(env: Mapping[str, str] | None = None) -> bool:
    values = os.environ if env is None else env
    explicit = str(values.get("RAYGENT_TUI_LIGHT", "")).strip().lower()
    if explicit in {"1", "true", "yes", "on"}:
        return True
    if explicit in {"0", "false", "no", "off"}:
        return False

    named = str(values.get("RAYGENT_TUI_THEME", "")).strip().lower()
    if named in {"light", "dark"}:
        return named == "light"

    background = str(values.get("RAYGENT_TUI_BACKGROUND", "")).strip().lower()
    light_from_hex = _light_from_hex(background)
    if light_from_hex is not None:
        return light_from_hex

    colorfgbg = str(values.get("COLORFGBG", "")).strip()
    if colorfgbg:
        field = colorfgbg.split(";")[-1]
        if field.isdigit():
            slot = int(field)
            if slot in {7, 15}:
                return True
            if 0 <= slot < 16:
                return False

    return str(values.get("TERM_PROGRAM", "")).strip() == "Apple_Terminal"


def _light_from_hex(raw: str) -> bool | None:
    value = raw.removeprefix("#")
    if len(value) == 3 and all(char in "0123456789abcdef" for char in value):
        value = "".join(char * 2 for char in value)
    if len(value) != 6 or not all(char in "0123456789abcdef" for char in value):
        return None
    red, green, blue = (int(value[index : index + 2], 16) for index in (0, 2, 4))
    luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255
    return luminance >= 0.6


def _color_mode(env: Mapping[str, str]) -> str:
    color_term = str(env.get("COLORTERM", "")).strip().lower()
    force_color = str(env.get("FORCE_COLOR", "")).strip()
    if color_term in {"truecolor", "24bit"} or force_color == "3":
        return "truecolor"
    return "ansi256"


def _resolved_descriptor(
    selection: str,
    *,
    env: Mapping[str, str],
    preset: str | None,
) -> dict[str, Any]:
    light = detect_light_background(env)
    variant = "light" if light else "dark"
    resolved = selection

    if selection == "auto":
        resolved = "raygent_light" if light else "raygent_dark"

    if resolved == "raygent_dark":
        colors = dict(_DARK_COLORS)
        variant = "dark"
    elif resolved == "raygent_light":
        colors = dict(_LIGHT_COLORS)
        variant = "light"
    elif resolved == "high_contrast":
        colors = dict(_HIGH_CONTRAST_LIGHT if light else _HIGH_CONTRAST_DARK)
    elif resolved == "iris":
        colors = dict(_IRIS_LIGHT if light else _IRIS_DARK)
    else:
        colors = dict(_LIGHT_COLORS if light else _DARK_COLORS)
        profile = preset if preset in _PROFILE_ACCENTS else "minimal"
        accent = _PROFILE_ACCENTS[profile][variant]
        colors["accent"] = accent
        colors["label"] = accent

    return {
        "schema_version": SKIN_SCHEMA_VERSION,
        "selection": selection,
        "id": resolved,
        "label": _SKIN_LABELS[resolved],
        "variant": variant,
        "color_mode": _color_mode(env),
        "colors": colors,
        "glyphs": dict(_GLYPHS),
        **({"profile_preset": preset or "minimal"} if resolved == "profile" else {}),
    }


class SkinService:
    """Resolve and persist one curated skin selector for a workspace."""

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        env: Mapping[str, str] | None = None,
        state_dir: str | Path | None = None,
    ) -> None:
        self._workspace_root = Path(workspace_root).expanduser().resolve()
        self._env = dict(os.environ if env is None else env)
        self._state_dir = Path(state_dir).expanduser().resolve() if state_dir else None
        self._preset: str | None = None
        self._last_descriptor: dict[str, Any] | None = None
        self._lock = threading.RLock()

    @property
    def choices(self) -> list[dict[str, str]]:
        return [{"id": value, "label": _SKIN_LABELS[value]} for value in SKIN_SELECTIONS]

    def descriptor(self) -> dict[str, Any]:
        with self._lock:
            selection, warning = self._read_selection()
            descriptor = _resolved_descriptor(selection, env=self._env, preset=self._preset)
            if warning:
                descriptor["warning"] = warning
            self._last_descriptor = descriptor
            return dict(descriptor)

    def get(self) -> dict[str, Any]:
        descriptor = self.descriptor()
        return {
            "choices": self.choices,
            "display": descriptor["selection"],
            "skin": descriptor,
            "value": descriptor["selection"],
        }

    def set_selection(self, selection: object) -> dict[str, Any]:
        value = str(selection or "").strip().lower().replace("-", "_")
        if value not in SKIN_SELECTIONS:
            choices = ", ".join(SKIN_SELECTIONS)
            raise ValueError(f"skin must be one of: {choices}")
        with self._lock:
            self._write_selection(value)
            descriptor = _resolved_descriptor(value, env=self._env, preset=self._preset)
            self._last_descriptor = descriptor
            return {
                "choices": self.choices,
                "skin": dict(descriptor),
                "value": value,
            }

    def set_preset(self, preset: object) -> dict[str, Any] | None:
        value = str(preset or "").strip() or None
        with self._lock:
            self._preset = value
            selection, _ = self._read_selection()
            if selection != "profile":
                return None
            descriptor = _resolved_descriptor(selection, env=self._env, preset=value)
            if descriptor == self._last_descriptor:
                return None
            self._last_descriptor = descriptor
            return dict(descriptor)

    def _path(self) -> Path:
        root = self._state_dir or tui_state_dir(self._workspace_root)
        return root / "skin-selection.json"

    def _read_selection(self) -> tuple[str, str | None]:
        try:
            path = self._path()
            if not path.exists():
                return "auto", None
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return "auto", "skin selection state is unreadable; using Auto"

        if not isinstance(payload, Mapping) or payload.get("version") != SKIN_SCHEMA_VERSION:
            return "auto", "skin selection state is invalid; using Auto"
        selection = payload.get("selection")
        if not isinstance(selection, str) or selection not in SKIN_SELECTIONS:
            return "auto", "skin selection state is invalid; using Auto"
        return selection, None

    def _write_selection(self, selection: str) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".skin-selection-", suffix=".tmp", dir=path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {"selection": selection, "version": SKIN_SCHEMA_VERSION},
                    handle,
                    separators=(",", ":"),
                    sort_keys=True,
                )
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                Path(temporary).unlink()
            except OSError:
                pass
            raise


__all__ = [
    "detect_light_background",
    "SKIN_SCHEMA_VERSION",
    "SKIN_SELECTIONS",
    "SkinService",
]
