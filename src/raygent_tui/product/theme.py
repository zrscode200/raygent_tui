from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RaygentThemeColors:
    """Semantic color tokens for the renewed Raygent product shell."""

    surface_canvas: str
    surface_rule: str
    surface_shelf: str
    surface_composer: str
    border_subtle: str
    border_accent: str
    text_primary: str
    text_secondary: str
    text_muted: str
    role_user: str
    role_assistant: str
    status_streaming: str
    status_complete: str
    status_failed: str
    status_cancelled: str
    success: str
    warning: str
    error: str
    selection_bg: str
    hover_bg: str
    focus_bg: str
    disabled: str
    overlay_active: str
    palette_border: str


@dataclass(frozen=True, slots=True)
class RaygentProductTheme:
    name: str
    colors: RaygentThemeColors


RAYGENT_DARK_THEME = RaygentProductTheme(
    name="raygent-dark",
    colors=RaygentThemeColors(
        surface_canvas="#101214",
        surface_rule="#181c20",
        surface_shelf="#11161a",
        surface_composer="#12191b",
        border_subtle="#343a40",
        border_accent="#4fb7a5",
        text_primary="#edf1f2",
        text_secondary="#c5ced3",
        text_muted="#8f9aa3",
        role_user="#8bd49c",
        role_assistant="#7fb7ff",
        status_streaming="#d1a45f",
        status_complete="#edf1f2",
        status_failed="#ff8f8f",
        status_cancelled="#929ca6",
        success="#70d28b",
        warning="#d6ad5d",
        error="#ff7a7a",
        selection_bg="#223138",
        hover_bg="#1c2529",
        focus_bg="#26343a",
        disabled="#69737d",
        overlay_active="#d6ad5d",
        palette_border="#465049",
    ),
)


def raygent_product_css(theme: RaygentProductTheme = RAYGENT_DARK_THEME) -> str:
    """Return Textual CSS for the renewed product shell."""

    c = theme.colors
    return f"""
    Screen {{
        background: {c.surface_canvas};
        color: {c.text_primary};
    }}

    #workspace {{
        height: 1fr;
    }}

    #status-rule {{
        height: 3;
        padding: 0 1;
        background: {c.surface_rule};
        border-bottom: solid {c.border_accent};
    }}

    #conversation {{
        height: 1fr;
        padding: 1 2;
    }}

    #secondary-shelf {{
        max-height: 8;
        padding: 0 2;
        border-top: solid {c.border_subtle};
        background: {c.surface_shelf};
    }}

    #composer-dock {{
        height: 5;
        margin: 0 1 1 1;
        padding: 0 1;
        border-top: solid {c.border_subtle};
        background: {c.surface_composer};
    }}

    #composer-context {{
        height: 1;
        color: {c.text_secondary};
    }}

    #overlay-hooks {{
        height: 1;
    }}

    .overlay-hook {{
        width: auto;
        margin-right: 1;
        color: {c.text_muted};
    }}

    .overlay-hook-active {{
        color: {c.overlay_active};
    }}

    .overlay-hook-selected {{
        background: {c.selection_bg};
        color: {c.text_primary};
    }}

    #composer {{
        height: 3;
        margin: 0;
    }}

    .section-title {{
        color: {c.border_accent};
    }}

    .conversation-message {{
        margin-bottom: 1;
        min-height: 3;
    }}

    .message-row {{
        padding: 0 1 1 1;
        border-left: solid {c.border_subtle};
    }}

    .message-user {{
        border-left: solid {c.role_user};
    }}

    .message-assistant {{
        border-left: solid {c.role_assistant};
    }}

    .message-streaming {{
        color: {c.status_streaming};
        border-left: solid {c.status_streaming};
    }}

    .message-complete {{
        color: {c.status_complete};
    }}

    .message-failed {{
        color: {c.status_failed};
        border-left: solid {c.error};
    }}

    .message-cancelled {{
        color: {c.status_cancelled};
        border-left: solid {c.disabled};
    }}

    .conversation-empty {{
        margin: 1 0;
        padding: 1 2;
        border-left: solid {c.border_subtle};
    }}

    .turn-trail {{
        margin: 0 0 1 2;
        padding: 0 1;
        color: {c.text_secondary};
        border-left: solid {c.border_subtle};
    }}

    .muted {{
        color: {c.text_muted};
    }}

    .selectable {{
        padding: 0 1;
        border-left: solid {c.border_subtle};
    }}

    .selectable:hover {{
        background: {c.hover_bg};
    }}

    .selectable:focus {{
        background: {c.focus_bg};
    }}

    .selected {{
        background: {c.selection_bg};
        border-left: solid {c.border_accent};
    }}

    .waiting {{
        color: {c.warning};
    }}

    .success {{
        color: {c.success};
    }}

    .error {{
        color: {c.error};
    }}

    .primary {{
        color: {c.role_assistant};
    }}

    .danger {{
        color: {c.error};
    }}

    .disabled {{
        color: {c.disabled};
    }}

    .palette-command {{
        margin-bottom: 1;
        border-left: solid {c.palette_border};
    }}

    .palette-command.selected {{
        border-left: solid {c.border_accent};
    }}

    .hidden-secondary {{
        display: none;
    }}
    """


__all__ = [
    "RAYGENT_DARK_THEME",
    "RaygentProductTheme",
    "RaygentThemeColors",
    "raygent_product_css",
]
