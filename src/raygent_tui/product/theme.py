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
class RaygentSkinColors:
    """Terminal skin colors for status, completion, prompt, and turn flow."""

    status_background: str
    status_text: str
    status_strong: str
    status_dim: str
    status_good: str
    status_warn: str
    status_bad: str
    status_critical: str
    prompt_text: str
    prompt_rule: str
    response_border: str
    completion_background: str
    completion_current_background: str
    completion_meta_background: str
    completion_meta_current_background: str
    tool_accent: str
    reasoning_accent: str
    selection_background: str


@dataclass(frozen=True, slots=True)
class RaygentTerminalSkin:
    """Raygent-owned terminal vocabulary inspired by rich agent CLIs."""

    name: str
    description: str
    prompt_symbol: str
    live_prompt_label: str
    replay_prompt_label: str
    user_preview_label: str
    response_label: str
    response_streaming_label: str
    response_failed_label: str
    response_cancelled_label: str
    empty_ready_label: str
    empty_search_label: str
    send_label: str
    clear_label: str
    close_panel_label: str
    choices_label: str
    actions_label: str
    no_commands_label: str
    jump_live_label: str
    inline_separator: str
    tool_prefix: str
    tool_progress_label: str
    permission_decision_label: str
    permission_waiting_label: str
    reasoning_preview_label: str
    artifact_summary_label: str
    runtime_progress_label: str
    agent_loop_label: str
    turn_boundary_label: str
    turn_streaming_label: str
    turn_complete_label: str
    turn_interrupted_label: str
    turn_attention_label: str
    turn_activity_label: str
    spinner_waiting_words: tuple[str, ...]
    spinner_thinking_words: tuple[str, ...]
    colors: RaygentSkinColors


@dataclass(frozen=True, slots=True)
class RaygentTerminalFallbackPolicy:
    """Terminal-safe text and truncation policy for the product shell."""

    ellipsis: str
    separator: str
    empty_label: str
    unavailable_label: str
    status_label_max: int
    context_label_max: int
    overlay_label_max: int
    palette_label_max: int
    palette_detail_max: int
    command_label_max: int
    message_role_label_max: int
    trail_summary_max: int
    detail_line_max: int
    search_excerpt_max: int


RAYGENT_FOCUS_SKIN = RaygentTerminalSkin(
    name="raygent-focus",
    description="Dark focused terminal with green, amber, and cyan accents",
    prompt_symbol="raygent>",
    live_prompt_label="Message Raygent",
    replay_prompt_label="Replay command",
    user_preview_label="You - prompt preview",
    response_label="Raygent response",
    response_streaming_label="Raygent - streaming response",
    response_failed_label="Raygent - failed response",
    response_cancelled_label="Raygent - cancelled response",
    empty_ready_label="Raygent is ready. Start from the composer.",
    empty_search_label="No conversation messages match this safe search.",
    send_label="Send",
    clear_label="Clear",
    close_panel_label="Close panel",
    choices_label="Choices",
    actions_label="Actions",
    no_commands_label="No commands for this overlay.",
    jump_live_label="Jump to live",
    inline_separator=" | ",
    tool_prefix="tool",
    tool_progress_label="Tool progress",
    permission_decision_label="Permission decision",
    permission_waiting_label="Permission waiting",
    reasoning_preview_label="Reasoning preview",
    artifact_summary_label="Artifact summary",
    runtime_progress_label="Runtime progress",
    agent_loop_label="Agent loop",
    turn_boundary_label="Turn boundary",
    turn_streaming_label="streaming",
    turn_complete_label="complete",
    turn_interrupted_label="interrupted",
    turn_attention_label="needs attention",
    turn_activity_label="activity observed",
    spinner_waiting_words=("waiting", "observing", "streaming"),
    spinner_thinking_words=("reasoning", "checking", "planning"),
    colors=RaygentSkinColors(
        status_background="#181c20",
        status_text="#c5ced3",
        status_strong="#8bd49c",
        status_dim="#8f9aa3",
        status_good="#70d28b",
        status_warn="#d6ad5d",
        status_bad="#ff9b72",
        status_critical="#ff7a7a",
        prompt_text="#edf1f2",
        prompt_rule="#4fb7a5",
        response_border="#4a5d58",
        completion_background="#151a1e",
        completion_current_background="#223138",
        completion_meta_background="#11161a",
        completion_meta_current_background="#26343a",
        tool_accent="#d1a45f",
        reasoning_accent="#8f9aa3",
        selection_background="#223138",
    ),
)


RAYGENT_DAY_SKIN = RaygentTerminalSkin(
    name="raygent-day",
    description="Light terminal palette with ink text and balanced accents",
    prompt_symbol="raygent>",
    live_prompt_label="Message Raygent",
    replay_prompt_label="Replay command",
    user_preview_label="You - prompt preview",
    response_label="Raygent response",
    response_streaming_label="Raygent - streaming response",
    response_failed_label="Raygent - failed response",
    response_cancelled_label="Raygent - cancelled response",
    empty_ready_label="Raygent is ready. Start from the composer.",
    empty_search_label="No conversation messages match this safe search.",
    send_label="Send",
    clear_label="Clear",
    close_panel_label="Close panel",
    choices_label="Choices",
    actions_label="Actions",
    no_commands_label="No commands for this overlay.",
    jump_live_label="Jump to live",
    inline_separator=" | ",
    tool_prefix="tool",
    tool_progress_label="Tool progress",
    permission_decision_label="Permission decision",
    permission_waiting_label="Permission waiting",
    reasoning_preview_label="Reasoning preview",
    artifact_summary_label="Artifact summary",
    runtime_progress_label="Runtime progress",
    agent_loop_label="Agent loop",
    turn_boundary_label="Turn boundary",
    turn_streaming_label="streaming",
    turn_complete_label="complete",
    turn_interrupted_label="interrupted",
    turn_attention_label="needs attention",
    turn_activity_label="activity observed",
    spinner_waiting_words=("waiting", "observing", "streaming"),
    spinner_thinking_words=("reasoning", "checking", "planning"),
    colors=RaygentSkinColors(
        status_background="#eef4f1",
        status_text="#22302c",
        status_strong="#0f766e",
        status_dim="#5a6964",
        status_good="#15803d",
        status_warn="#a16207",
        status_bad="#b45309",
        status_critical="#b91c1c",
        prompt_text="#111827",
        prompt_rule="#60a5a0",
        response_border="#0f766e",
        completion_background="#f7faf9",
        completion_current_background="#d9ede7",
        completion_meta_background="#eef4f1",
        completion_meta_current_background="#cce2dc",
        tool_accent="#b45309",
        reasoning_accent="#64748b",
        selection_background="#d9ede7",
    ),
)


RAYGENT_CONTRAST_SKIN = RaygentTerminalSkin(
    name="raygent-contrast",
    description="Reduced-color high-contrast terminal palette",
    prompt_symbol="raygent>",
    live_prompt_label="Message Raygent",
    replay_prompt_label="Replay command",
    user_preview_label="You - prompt preview",
    response_label="Raygent response",
    response_streaming_label="Raygent - streaming response",
    response_failed_label="Raygent - failed response",
    response_cancelled_label="Raygent - cancelled response",
    empty_ready_label="Raygent is ready. Start from the composer.",
    empty_search_label="No conversation messages match this safe search.",
    send_label="Send",
    clear_label="Clear",
    close_panel_label="Close panel",
    choices_label="Choices",
    actions_label="Actions",
    no_commands_label="No commands for this overlay.",
    jump_live_label="Jump to live",
    inline_separator=" | ",
    tool_prefix="tool",
    tool_progress_label="Tool progress",
    permission_decision_label="Permission decision",
    permission_waiting_label="Permission waiting",
    reasoning_preview_label="Reasoning preview",
    artifact_summary_label="Artifact summary",
    runtime_progress_label="Runtime progress",
    agent_loop_label="Agent loop",
    turn_boundary_label="Turn boundary",
    turn_streaming_label="streaming",
    turn_complete_label="complete",
    turn_interrupted_label="interrupted",
    turn_attention_label="needs attention",
    turn_activity_label="activity observed",
    spinner_waiting_words=("waiting", "observing", "streaming"),
    spinner_thinking_words=("reasoning", "checking", "planning"),
    colors=RaygentSkinColors(
        status_background="#000000",
        status_text="#ffffff",
        status_strong="#00ffd7",
        status_dim="#b7b7b7",
        status_good="#00ff87",
        status_warn="#ffff5f",
        status_bad="#ffaf00",
        status_critical="#ff5f5f",
        prompt_text="#ffffff",
        prompt_rule="#00ffd7",
        response_border="#ffffff",
        completion_background="#000000",
        completion_current_background="#303030",
        completion_meta_background="#101010",
        completion_meta_current_background="#444444",
        tool_accent="#ffff5f",
        reasoning_accent="#b7b7b7",
        selection_background="#303030",
    ),
)


RAYGENT_BUILTIN_SKINS = (
    RAYGENT_FOCUS_SKIN,
    RAYGENT_DAY_SKIN,
    RAYGENT_CONTRAST_SKIN,
)
RAYGENT_DEFAULT_SKIN = RAYGENT_FOCUS_SKIN


@dataclass(frozen=True, slots=True)
class RaygentProductTheme:
    name: str
    colors: RaygentThemeColors
    fallbacks: RaygentTerminalFallbackPolicy
    skin: RaygentTerminalSkin = RAYGENT_DEFAULT_SKIN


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
    fallbacks=RaygentTerminalFallbackPolicy(
        ellipsis="...",
        separator=" | ",
        empty_label="empty",
        unavailable_label="unavailable",
        status_label_max=34,
        context_label_max=36,
        overlay_label_max=12,
        palette_label_max=30,
        palette_detail_max=64,
        command_label_max=54,
        message_role_label_max=28,
        trail_summary_max=92,
        detail_line_max=118,
        search_excerpt_max=72,
    ),
    skin=RAYGENT_DEFAULT_SKIN,
)


def raygent_product_css(theme: RaygentProductTheme = RAYGENT_DARK_THEME) -> str:
    """Return Textual CSS for the renewed product shell."""

    c = theme.colors
    s = theme.skin.colors
    return f"""
    Screen {{
        background: {c.surface_canvas};
        color: {c.text_primary};
    }}

    #terminal-frame {{
        height: 1fr;
        width: 100%;
        min-width: 0;
        overflow: hidden hidden;
    }}

    .terminal-shell {{
        width: 100%;
        min-width: 0;
    }}

    .terminal-compact #status-rule {{
        height: 1;
        padding: 0 1;
    }}

    .terminal-compact #conversation {{
        padding: 0 1;
    }}

    .terminal-compact #prompt-panel {{
        max-height: 8;
        padding: 0 1;
    }}

    .terminal-compact #composer-dock {{
        margin: 0;
    }}

    .terminal-compact #overlay-hooks {{
        height: 1;
    }}

    .terminal-compact #composer-actions {{
        height: 1;
    }}

    .terminal-compact #command-completions {{
        max-height: 4;
        padding: 0 1;
    }}

    .terminal-compact .overlay-hook {{
        max-width: 10;
        padding: 0;
    }}

    .terminal-compact .composer-action {{
        min-width: 8;
        padding: 0 1;
    }}

    .terminal-compact .palette-command,
    .terminal-compact .command-completion,
    .terminal-compact .context-action {{
        padding: 0 1;
    }}

    .terminal-roomy #conversation {{
        padding: 1 2;
    }}

    .terminal-roomy #prompt-panel {{
        max-height: 12;
    }}

    #status-rule {{
        height: 1;
        width: 100%;
        min-width: 0;
        padding: 0 1;
        background: {s.status_background};
        color: {s.status_text};
        border-bottom: solid {s.prompt_rule};
        overflow: hidden hidden;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }}

    #conversation {{
        height: 1fr;
        width: 100%;
        min-width: 0;
        padding: 1 2;
        overflow-x: hidden;
        overflow-y: auto;
    }}

    #prompt-panel {{
        max-height: 10;
        width: 100%;
        min-width: 0;
        padding: 0 2;
        border-top: solid {c.border_subtle};
        background: {c.surface_shelf};
        overflow-x: hidden;
        overflow-y: auto;
        text-wrap: wrap;
    }}

    #composer-dock {{
        height: auto;
        min-height: 5;
        max-height: 18;
        width: 100%;
        min-width: 0;
        margin: 0 1 1 1;
        padding: 0 1;
        border-top: solid {c.border_subtle};
        background: {c.surface_composer};
        overflow: hidden hidden;
    }}

    #composer-context {{
        height: 1;
        width: 100%;
        min-width: 0;
        color: {c.text_secondary};
        overflow: hidden hidden;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }}

    #overlay-hooks {{
        height: 1;
        width: 100%;
        min-width: 0;
        overflow: hidden hidden;
    }}

    .overlay-hook {{
        width: auto;
        max-width: 14;
        margin-right: 1;
        color: {c.text_muted};
        overflow: hidden hidden;
        text-wrap: nowrap;
        text-overflow: ellipsis;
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
        text-style: bold;
    }}

    .overlay-hook-selected {{
        background: {c.selection_bg};
        color: {c.text_primary};
        text-style: bold;
    }}

    #command-completions {{
        max-height: 6;
        width: 100%;
        min-width: 0;
        padding: 0 2;
        border-top: solid {s.prompt_rule};
        background: {s.completion_background};
        overflow-x: hidden;
        overflow-y: auto;
    }}

    .command-completions-hidden {{
        display: none;
    }}

    .command-completion {{
        width: 100%;
        min-width: 0;
        padding: 0 1;
        border-left: solid {c.palette_border};
        color: {c.text_secondary};
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .command-completion:hover {{
        background: {s.completion_current_background};
    }}

    .command-completion:focus {{
        background: {s.completion_meta_current_background};
        text-style: bold;
    }}

    .command-completion.disabled {{
        color: {c.palette_disabled};
        text-style: dim;
    }}

    #composer-actions {{
        height: 1;
        width: 100%;
        min-width: 0;
        overflow: hidden hidden;
    }}

    .composer-action {{
        width: auto;
        min-width: 10;
        max-width: 16;
        margin-right: 1;
    }}

    .composer-action-primary {{
        background: {s.prompt_rule};
        color: {c.surface_canvas};
        text-style: bold;
    }}

    .composer-action-secondary {{
        background: {c.surface_detail};
        color: {c.text_secondary};
    }}

    #composer-submit {{
        min-width: 10;
    }}

    #composer-clear {{
        min-width: 10;
    }}

    #composer {{
        height: 5;
        max-height: 8;
        width: 100%;
        min-width: 0;
        margin: 0;
        border: solid {s.prompt_rule};
        background: {c.surface_canvas};
        color: {s.prompt_text};
    }}

    .terminal-compact #composer {{
        height: 3;
        max-height: 4;
    }}

    .composer-input {{
        text-wrap: wrap;
    }}

    .section-title {{
        color: {c.border_accent};
        overflow: hidden hidden;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }}

    .conversation-message {{
        width: 100%;
        min-width: 0;
        max-width: 100%;
        margin-bottom: 1;
        min-height: 3;
        overflow-x: hidden;
        overflow-y: hidden;
    }}

    .conversation-surface {{
        scrollbar-gutter: stable;
    }}

    .conversation-paused {{
        border-top: solid {c.composer_permission};
    }}

    .conversation-jump-live {{
        width: 100%;
        min-width: 0;
        max-width: 100%;
        margin: 0 0 1 0;
        padding: 0 1;
        background: {c.surface_detail};
        color: {c.composer_permission};
        border-left: solid {c.composer_permission};
        text-style: bold;
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }}

    .message-row {{
        padding: 0 1 1 1;
        border-left: solid {c.border_subtle};
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .message-user {{
        background: {c.surface_message_user};
        border-left: solid {c.role_user};
    }}

    .message-user-preview {{
        color: {c.text_primary};
    }}

    .message-assistant {{
        background: {c.surface_message_assistant};
        border-left: solid {c.role_assistant};
    }}

    .message-response-box {{
        border: solid {s.response_border};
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

    .message-interrupted {{
        border-left: solid {c.warning};
    }}

    .conversation-empty {{
        margin: 1 0;
        padding: 1 2;
        border-left: solid {c.border_subtle};
        text-wrap: wrap;
    }}

    .turn-trail {{
        width: 100%;
        min-width: 0;
        max-width: 100%;
        margin: 0 0 1 2;
        padding: 0 1;
        background: {c.surface_trail};
        color: {c.text_secondary};
        border-left: solid {c.border_subtle};
        overflow-x: hidden;
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .turn-trail:hover {{
        background: {c.hover_bg};
    }}

    .turn-trail:focus {{
        background: {c.focus_bg};
        text-style: bold;
    }}

    .turn-trail.selected {{
        background: {c.selection_bg};
        color: {c.text_primary};
        border-left: solid {c.border_accent};
        text-style: bold;
    }}

    .turn-flow {{
        color: {c.text_secondary};
    }}

    .turn-flow-tool {{
        border-left: solid {s.tool_accent};
    }}

    .turn-flow-reasoning {{
        color: {s.reasoning_accent};
    }}

    .turn-flow-streaming {{
        color: {c.status_streaming};
        border-left: solid {c.status_streaming};
    }}

    .turn-flow-waiting {{
        color: {c.composer_permission};
        border-left: solid {c.composer_permission};
    }}

    .turn-flow-interrupted {{
        color: {c.warning};
        border-left: solid {c.warning};
    }}

    .turn-flow-error {{
        color: {c.error};
        border-left: solid {c.error};
    }}

    .turn-flow-success {{
        color: {c.success};
    }}

    .muted {{
        color: {c.text_muted};
    }}

    .prompt-panel-surface {{
        background: {c.surface_shelf};
    }}

    .prompt-panel-transient {{
        border-left: solid {c.border_accent};
    }}

    .prompt-panel-title {{
        color: {c.role_assistant};
        text-style: bold;
    }}

    .prompt-panel-close {{
        width: 100%;
        min-width: 0;
        margin-bottom: 1;
        border-left: solid {c.border_subtle};
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }}

    .prompt-panel-overlay {{
        border-left: solid {c.overlay_active};
    }}

    .prompt-panel-search {{
        border-left: solid {c.overlay_search};
    }}

    .prompt-panel-detail {{
        border-left: solid {c.surface_detail};
    }}

    .prompt-panel-selected {{
        border-left: solid {c.composer_selected};
    }}

    .prompt-panel-permission {{
        border-left: solid {c.composer_permission};
    }}

    .decision-panel-surface {{
        border-left: solid {c.composer_selected};
    }}

    .decision-panel-model {{
        border-left: solid {c.overlay_model};
    }}

    .decision-panel-permission {{
        border-left: solid {c.composer_permission};
    }}

    .decision-panel-approval,
    .decision-panel-clarify,
    .decision-panel-slash-confirm {{
        border-left: solid {c.warning};
    }}

    .decision-panel-setup {{
        border-left: solid {c.overlay_model};
    }}

    .decision-panel-summary,
    .decision-panel-detail,
    .decision-panel-footer {{
        width: 100%;
        min-width: 0;
        padding: 0 1;
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .decision-panel-summary {{
        color: {c.text_primary};
        text-style: bold;
    }}

    .decision-panel-detail {{
        color: {c.text_secondary};
    }}

    .decision-choice {{
        width: 100%;
        min-width: 0;
        padding: 0 1;
        border-left: solid {c.border_subtle};
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .decision-choice.primary {{
        border-left: solid {c.success};
        color: {c.success};
    }}

    .decision-choice.danger {{
        border-left: solid {c.error};
        color: {c.error};
    }}

    .decision-choice.disabled {{
        color: {c.text_muted};
        text-style: dim;
    }}

    .decision-choice.selected {{
        background: {c.selection_bg};
    }}

    .permission-modality {{
        width: 100%;
        min-width: 0;
        margin-bottom: 1;
        padding: 0 1;
        background: {c.surface_detail};
        color: {c.composer_permission};
        border-left: solid {c.composer_permission};
        text-wrap: wrap;
        text-overflow: fold;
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
        text-style: bold;
    }}

    .selected {{
        background: {c.selection_bg};
        border-left: solid {c.border_accent};
        text-style: bold;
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
        text-style: dim;
    }}

    .palette-command {{
        width: 100%;
        min-width: 0;
        max-width: 100%;
        margin-bottom: 1;
        border-left: solid {c.palette_border};
        overflow-x: hidden;
        text-wrap: wrap;
        text-overflow: fold;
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
        text-style: dim;
    }}

    .palette-command.selected {{
        border-left: solid {c.border_accent};
        text-style: bold;
    }}

    .context-action {{
        width: 100%;
        min-width: 0;
        margin-bottom: 1;
        background: {c.surface_detail};
        border-left: solid {c.border_subtle};
        overflow-x: hidden;
        text-wrap: wrap;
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
        text-style: dim;
    }}

    .inspector-summary {{
        width: 100%;
        min-width: 0;
        background: {c.surface_detail};
        color: {c.text_secondary};
        overflow-x: hidden;
        text-wrap: wrap;
    }}

    .inspector-detail {{
        width: 100%;
        min-width: 0;
        color: {c.text_muted};
        border-left: solid {c.border_subtle};
        overflow-x: hidden;
        text-wrap: wrap;
        text-overflow: fold;
    }}

    .search-match {{
        width: 100%;
        min-width: 0;
        background: {c.surface_detail};
        border-left: solid {c.overlay_search};
        overflow-x: hidden;
        text-wrap: wrap;
        text-overflow: fold;
    }}

    """


__all__ = [
    "RAYGENT_BUILTIN_SKINS",
    "RAYGENT_DARK_THEME",
    "RAYGENT_DAY_SKIN",
    "RAYGENT_DEFAULT_SKIN",
    "RAYGENT_CONTRAST_SKIN",
    "RAYGENT_FOCUS_SKIN",
    "RaygentProductTheme",
    "RaygentSkinColors",
    "RaygentTerminalFallbackPolicy",
    "RaygentTerminalSkin",
    "RaygentThemeColors",
    "raygent_product_css",
]
