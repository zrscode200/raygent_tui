from __future__ import annotations

from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Input, Label, ListView, Select, Static

from raygent_tui.control import ControlUiState, control_actions
from raygent_tui.views.control_formatters import (
    composer_hint_text,
    composer_placeholder,
    model_settings_text,
    provider_profile_choices,
    selected_provider_profile,
)

CONTROL_SCREEN_CSS = """
#control-shell {
    height: 1fr;
    background: $background;
}

#control-session-rail {
    width: 30;
    border-right: solid $surface;
    padding: 0 1;
    background: $surface;
}

#control-session-rail-title {
    text-style: bold;
    margin-top: 1;
}

#control-session-rail-caption {
    color: $text-muted;
    height: 1;
}

#control-session-rail-status {
    color: $text-muted;
    margin: 1 0 0 0;
}

#control-session-rail-live {
    height: 3;
    color: $success;
    margin-bottom: 1;
}

#control-session-rail-list {
    height: 1fr;
}

.control-repo-header {
    text-style: bold;
    color: $accent;
}

.control-session-row {
    height: 4;
    padding: 0 1;
}

.control-session-live {
    color: $success;
}

.control-session-waiting {
    color: $warning;
}

.control-session-complete {
    color: $success;
}

.control-session-aborted {
    color: $warning;
}

.control-session-error {
    color: $error;
}

.control-session-replay {
    color: $text;
}

#control-main {
    width: 1fr;
    padding: 0 1;
}

#control-title {
    text-style: bold;
    margin-top: 1;
    height: 2;
}

#control-live-pulse {
    height: 3;
    border: solid $accent;
    padding: 0 1;
    margin: 0 0 1 0;
    background: $boost;
}

.control-attention-ready {
    border: solid $accent;
}

.control-attention-running {
    border: solid $accent;
    color: $accent;
}

.control-attention-permission {
    border: solid $warning;
    color: $warning;
}

.control-attention-stale {
    border: solid $warning;
    color: $warning;
}

.control-attention-complete {
    border: solid $success;
    color: $success;
}

.control-attention-failed {
    border: solid $error;
    color: $error;
}

.control-attention-aborted {
    border: solid $warning;
    color: $warning;
}

#control-toolbar {
    height: 2;
    margin-bottom: 0;
}

#control-toolbar-status {
    width: 1fr;
    color: $text-muted;
    padding: 0 1;
}

.control-toolbar-chip {
    width: 12;
    height: 2;
    border: solid $surface;
    padding: 0 1;
    color: $accent;
}

#control-settings-strip {
    height: 2;
    border: solid $surface;
    padding: 0 1;
    margin-bottom: 1;
}

#control-settings-strip.control-settings-open {
    height: 4;
}

#control-settings-strip.control-settings-closed {
    height: 2;
}

#control-model-settings {
    width: 1fr;
    color: $text-muted;
    padding-right: 1;
}

#control-live-options {
    width: 56;
    height: 3;
}

.control-setting-field {
    width: 1fr;
    padding: 0 1;
}

.control-field-label {
    color: $text-muted;
    height: 1;
}

#control-command-palette {
    height: 2;
    border: solid $surface;
    padding: 0 1;
    margin-bottom: 1;
}

#control-command-palette.control-command-palette-open {
    height: 6;
}

#control-command-palette.control-command-palette-closed {
    height: 2;
}

#control-command-palette-status {
    color: $text-muted;
    height: 1;
}

#control-command-row-primary {
    height: 2;
}

#control-command-row-secondary {
    height: 2;
}

.control-command-button {
    height: 2;
}

#control-inspector {
    width: 36;
    border-left: solid $surface;
    padding: 0 1;
    background: $panel;
}

#control-inspector.control-inspector-closed {
    width: 13;
}

#control-inspector.control-inspector-open {
    width: 36;
}

#control-inspector-title {
    text-style: bold;
    margin-top: 1;
}

#control-inspector-toggle {
    height: 2;
    color: $accent;
    padding: 0 1;
    border: solid $surface;
    margin-bottom: 1;
}

#control-tabs {
    color: $accent;
    margin-bottom: 1;
}

.control-inspector-tab {
    text-style: bold;
    margin-top: 1;
}

#control-permission-queue {
    height: auto;
    margin-bottom: 1;
}

.control-permission-queue-title {
    color: $text-muted;
    text-style: bold;
    padding: 0 1;
}

.control-permission-row {
    height: auto;
    padding: 0 1;
    border-left: solid $warning;
    color: $warning;
}

.control-permission-recent {
    border-left: solid $surface;
    color: $text-muted;
}

.control-permission-empty {
    color: $text-muted;
    padding: 0 1;
}

#control-conversation {
    height: 1fr;
    border: solid $surface;
    padding: 0 1;
    background: $panel;
}

.control-message {
    margin-bottom: 0;
}

.control-chat-message {
    height: auto;
    padding: 0 1;
}

.control-message-user {
    text-style: bold;
    color: $accent;
}

.control-message-agent {
    color: $text;
}

.control-mini-timeline-title {
    color: $text-muted;
    text-style: bold;
    padding: 0 1;
}

.control-activity-chip {
    height: 2;
    padding: 0 1;
    margin-bottom: 0;
}

.control-activity-row {
    height: 2;
    padding: 0 1;
    margin-bottom: 0;
    border-left: solid $accent;
}

.control-activity-tool {
    color: $accent;
}

.control-activity-permission {
    color: $warning;
}

.control-activity-agent-loop {
    color: $text-muted;
}

.control-activity-artifact {
    color: $success;
}

.control-activity-goal {
    color: $accent;
}

#control-activity {
    height: 1;
    color: $text-muted;
    padding: 0 1;
}

#control-stage-footer {
    height: 2;
}

#control-live-position {
    width: 18;
    height: 2;
    color: $warning;
    border: solid $surface;
    padding: 0 1;
}

#control-composer-hint {
    width: 1fr;
    height: 2;
    color: $text-muted;
    padding: 0 1;
}

#control-composer {
    margin-top: 0;
}
"""


def build_control_shell(state: ControlUiState) -> Horizontal:
    return Horizontal(
        build_session_rail(),
        build_control_main(state),
        build_inspector(state),
        id="control-shell",
    )


def build_session_rail() -> Vertical:
    return Vertical(
        Label("Sessions", id="control-session-rail-title"),
        Static("Grouped by repo, latest first", id="control-session-rail-caption"),
        Static("", id="control-session-rail-status"),
        Static("Live work\nReady", id="control-session-rail-live"),
        ListView(id="control-session-rail-list"),
        id="control-session-rail",
    )


def build_control_main(state: ControlUiState) -> Vertical:
    return Vertical(
        Static("Raygent Control Console\nLive cockpit", id="control-title"),
        Static("Runtime pulse loading.", id="control-live-pulse"),
        build_toolbar(),
        build_settings_drawer(state),
        build_command_deck(),
        Vertical(id="control-conversation"),
        Vertical(
            Static(
                "Mini timeline: select chips for inspector details.",
                id="control-activity-title",
            ),
            id="control-activity",
        ),
        Horizontal(
            Static("Live", id="control-live-position"),
            Static(
                composer_hint_text(state.preferred_provider),
                id="control-composer-hint",
            ),
            id="control-stage-footer",
        ),
        Input(
            placeholder=composer_placeholder(state.preferred_provider),
            id="control-composer",
        ),
        id="control-main",
    )


def build_toolbar() -> Horizontal:
    return Horizontal(
        Button("Model", id="control-model-button", compact=True),
        Button("Commands", id="control-command-palette-button", compact=True),
        Static("Settings", id="control-settings-button", classes="control-toolbar-chip"),
        Static("Prompt-first command deck", id="control-toolbar-status"),
        id="control-toolbar",
    )


def build_settings_drawer(state: ControlUiState) -> Horizontal:
    return Horizontal(
        Static(
            model_settings_text(state.preferred_provider),
            id="control-model-settings",
        ),
        Horizontal(
            Vertical(
                Label("Provider", classes="control-field-label"),
                Select(
                    provider_profile_choices(),
                    value=selected_provider_profile(state.preferred_provider),
                    id="control-provider-profile",
                ),
                classes="control-setting-field",
            ),
            Vertical(
                Label("Tools", classes="control-field-label"),
                Select(
                    (
                        ("No tools", "none"),
                        ("File tools", "file"),
                        ("Project tools", "project"),
                    ),
                    value="none",
                    id="control-tools",
                ),
                classes="control-setting-field",
            ),
            Vertical(
                Label("Context", classes="control-field-label"),
                Select(
                    (
                        ("No context", "none"),
                        ("Environment", "environment"),
                        ("Project", "project"),
                    ),
                    value="none",
                    id="control-context",
                ),
                classes="control-setting-field",
            ),
            Vertical(
                Label("Permission", classes="control-field-label"),
                Select(
                    (
                        ("Default", "default"),
                        ("Accept edits", "acceptEdits"),
                        ("Do not ask", "dontAsk"),
                        ("Plan", "plan"),
                    ),
                    value="default",
                    id="control-permission-mode",
                ),
                classes="control-setting-field",
            ),
            id="control-live-options",
        ),
        id="control-settings-strip",
        classes="control-settings-closed",
    )


def build_command_deck() -> Vertical:
    actions = control_actions()
    return Vertical(
        Static("Command deck closed.", id="control-command-palette-status"),
        Horizontal(
            *(
                Button(
                    action.label,
                    id=f"control-command-{action.id}",
                    compact=True,
                    classes="control-command-button",
                )
                for action in actions[:4]
            ),
            id="control-command-row-primary",
        ),
        Horizontal(
            *(
                Button(
                    action.label,
                    id=f"control-command-{action.id}",
                    compact=True,
                    classes="control-command-button",
                )
                for action in actions[4:]
            ),
            id="control-command-row-secondary",
        ),
        id="control-command-palette",
        classes="control-command-palette-closed",
    )


def build_inspector(state: ControlUiState) -> Vertical:
    return Vertical(
        Static("Inspector\nSelected object", id="control-inspector-title"),
        Static("Open", id="control-inspector-toggle"),
        Static(
            "Inspector collapsed - select a chip, permission, or Details.",
            id="control-tabs",
        ),
        Static("Events", classes="control-inspector-tab control-inspector-section"),
        Static(
            "No event selected.",
            id="control-inspector-events",
            classes="control-inspector-section",
        ),
        Static(
            "Reasoning / Agent Loop",
            classes="control-inspector-tab control-inspector-section",
        ),
        Static(
            "No agent-loop activity selected.",
            id="control-inspector-agent-loop",
            classes="control-inspector-section",
        ),
        Static("Goals", classes="control-inspector-tab control-inspector-section"),
        Static(
            "No goal selected.",
            id="control-inspector-goals",
            classes="control-inspector-section",
        ),
        Static("Permissions", classes="control-inspector-tab control-inspector-section"),
        Vertical(
            Static(
                "No live permission queue.",
                id="control-permission-queue-empty",
                classes="control-permission-empty",
            ),
            id="control-permission-queue",
            classes="control-inspector-section",
        ),
        Static(
            "No permission selected.",
            id="control-inspector-permissions",
            classes="control-inspector-section",
        ),
        Static("Tools", classes="control-inspector-tab control-inspector-section"),
        Static(
            "No tool selected.",
            id="control-inspector-tools",
            classes="control-inspector-section",
        ),
        Static("Artifacts", classes="control-inspector-tab control-inspector-section"),
        Static(
            "No artifact selected.",
            id="control-inspector-artifacts",
            classes="control-inspector-section",
        ),
        id="control-inspector",
        classes="control-inspector-open"
        if state.inspector_open
        else "control-inspector-closed",
    )
