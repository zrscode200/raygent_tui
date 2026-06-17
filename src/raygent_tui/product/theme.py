from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RaygentThemeColors:
    """Semantic color tokens for the renewed Raygent product shell."""

    surface_canvas: str
    surface_rule: str
    surface_shelf: str
    surface_composer: str
    surface_message_user: str
    surface_message_assistant: str
    surface_message_streaming: str
    surface_message_failed: str
    surface_trail: str
    surface_detail: str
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
    composer_live: str
    composer_search: str
    composer_selected: str
    composer_permission: str
    overlay_model: str
    overlay_session: str
    overlay_search: str
    overlay_artifacts: str
    overlay_permissions: str
    overlay_selected: str
    overlay_active: str
    palette_border: str
    palette_primary: str
    palette_danger: str
    palette_disabled: str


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
        surface_message_user="#132018",
        surface_message_assistant="#131a21",
        surface_message_streaming="#211d13",
        surface_message_failed="#241616",
        surface_trail="#14191d",
        surface_detail="#151a1e",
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
        composer_live="#70d28b",
        composer_search="#7fb7ff",
        composer_selected="#4fb7a5",
        composer_permission="#d6ad5d",
        overlay_model="#c19cf0",
        overlay_session="#7fb7ff",
        overlay_search="#4fb7a5",
        overlay_artifacts="#d1a45f",
        overlay_permissions="#ffb86b",
        overlay_selected="#8bd49c",
        overlay_active="#d6ad5d",
        palette_border="#465049",
        palette_primary="#7fb7ff",
        palette_danger="#ff7a7a",
        palette_disabled="#69737d",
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

    .overlay-model {{
        color: {c.overlay_model};
    }}

    .overlay-session {{
        color: {c.overlay_session};
    }}

    .overlay-search {{
        color: {c.overlay_search};
    }}

    .overlay-artifacts {{
        color: {c.overlay_artifacts};
    }}

    .overlay-permissions {{
        color: {c.overlay_permissions};
    }}

    .overlay-selected {{
        color: {c.overlay_selected};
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
        background: {c.surface_message_user};
        border-left: solid {c.role_user};
    }}

    .message-assistant {{
        background: {c.surface_message_assistant};
        border-left: solid {c.role_assistant};
    }}

    .message-streaming {{
        background: {c.surface_message_streaming};
        color: {c.status_streaming};
        border-left: solid {c.status_streaming};
    }}

    .message-complete {{
        background: {c.surface_message_assistant};
        color: {c.status_complete};
    }}

    .message-failed {{
        background: {c.surface_message_failed};
        color: {c.status_failed};
        border-left: solid {c.error};
    }}

    .message-cancelled {{
        background: {c.surface_message_assistant};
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
        background: {c.surface_trail};
        color: {c.text_secondary};
        border-left: solid {c.border_subtle};
    }}

    .turn-trail:hover {{
        background: {c.hover_bg};
    }}

    .turn-trail:focus {{
        background: {c.focus_bg};
    }}

    .turn-trail.selected {{
        background: {c.selection_bg};
        color: {c.text_primary};
        border-left: solid {c.border_accent};
    }}

    .muted {{
        color: {c.text_muted};
    }}

    .secondary-surface {{
        background: {c.surface_shelf};
    }}

    .composer-live {{
        color: {c.composer_live};
    }}

    .composer-replay {{
        color: {c.text_secondary};
    }}

    .composer-search-active {{
        color: {c.composer_search};
    }}

    .composer-selected {{
        color: {c.composer_selected};
    }}

    .composer-permission-waiting {{
        color: {c.composer_permission};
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

    .palette-command.primary {{
        color: {c.palette_primary};
        border-left: solid {c.palette_primary};
    }}

    .palette-command.danger {{
        color: {c.palette_danger};
        border-left: solid {c.palette_danger};
    }}

    .palette-command.disabled {{
        color: {c.palette_disabled};
        border-left: solid {c.palette_border};
    }}

    .palette-command.selected {{
        border-left: solid {c.border_accent};
    }}

    .context-action {{
        margin-bottom: 1;
        background: {c.surface_detail};
        border-left: solid {c.border_subtle};
    }}

    .context-action.primary {{
        color: {c.palette_primary};
        border-left: solid {c.palette_primary};
    }}

    .context-action.danger {{
        color: {c.palette_danger};
        border-left: solid {c.palette_danger};
    }}

    .context-action.disabled {{
        color: {c.palette_disabled};
    }}

    .inspector-summary {{
        background: {c.surface_detail};
        color: {c.text_secondary};
    }}

    .inspector-detail {{
        color: {c.text_muted};
        border-left: solid {c.border_subtle};
    }}

    .search-match {{
        background: {c.surface_detail};
        border-left: solid {c.overlay_search};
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
