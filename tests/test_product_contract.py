from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
import unittest

from raygent_tui.product import (
    AbortTurnCommand,
    ApprovalDecisionCommand,
    ApprovalRequestEvent,
    ApprovalResultEvent,
    ArtifactAvailableEvent,
    ArtifactCatalogRow,
    CatalogGroupRow,
    CommandCompletionRow,
    CommandPaletteRow,
    DecisionPanel,
    DecisionPanelChoice,
    DecisionChoice,
    ExportSummaryCommand,
    FakeProductGateway,
    GatewayLogEvent,
    GatewayReadyEvent,
    GoalActionCommand,
    GoalRuntimeEvent,
    GoalStatusEvent,
    PermissionDecisionCommand,
    PermissionRequestEvent,
    PermissionResultEvent,
    PRODUCT_COMMAND_REGISTRY,
    ProductCommandDefinition,
    RAYGENT_BUILTIN_SKINS,
    RAYGENT_DARK_THEME,
    RAYGENT_DEFAULT_SKIN,
    ModelProviderProfileRow,
    ProductObjectKey,
    RaygentProductTheme,
    RaygentSkinColors,
    RaygentTerminalSkin,
    RaygentThemeColors,
    RaygentTerminalFallbackPolicy,
    RefreshLiveCommand,
    ResumeSessionCommand,
    RuntimeObjectEvent,
    SelectObjectCommand,
    SessionContinuityRow,
    SessionInfoEvent,
    SetModelProfileCommand,
    SubmitPromptCommand,
    StatusStripSegment,
    TaskOutputInspectCommand,
    ToolFinishedEvent,
    TranscriptSearchCommand,
    TurnTrailRow,
    UserMessageEvent,
    artifact_catalog_rows,
    build_shell_state,
    build_status_strip_segments,
    build_status_strip_text,
    catalog_group_rows,
    command_completion_rows,
    command_help_lines,
    command_to_dict,
    command_palette_rows,
    decision_panel_for_context,
    default_fake_events,
    diagnostic_events,
    event_to_dict,
    is_transcript_event,
    model_decision_panel,
    model_provider_profile_rows,
    product_object_key,
    raygent_product_css,
    resolve_command_definition,
    select_shell_object,
    selected_decision_panel,
    session_continuity_rows,
    staged_slash_decision_panel,
    transcript_events,
    turn_trail_rows,
)


class ProductContractTests(unittest.TestCase):
    def test_raygent_theme_tokens_are_frozen_semantic_and_balanced(self) -> None:
        colors = RAYGENT_DARK_THEME.colors
        fallbacks = RAYGENT_DARK_THEME.fallbacks
        skin = RAYGENT_DARK_THEME.skin
        token_names = {field.name for field in fields(RaygentThemeColors)}

        self.assertEqual(RAYGENT_DARK_THEME.name, "raygent-dark")
        self.assertIsInstance(fallbacks, RaygentTerminalFallbackPolicy)
        self.assertIsInstance(skin, RaygentTerminalSkin)
        self.assertIsInstance(skin.colors, RaygentSkinColors)
        self.assertEqual(skin, RAYGENT_DEFAULT_SKIN)
        self.assertTrue(all(getattr(colors, name) for name in token_names))
        self.assertTrue(
            {
                "surface_canvas",
                "surface_rule",
                "surface_shelf",
                "surface_composer",
                "surface_message_user",
                "surface_message_assistant",
                "surface_message_streaming",
                "surface_message_failed",
                "surface_trail",
                "surface_detail",
                "border_subtle",
                "border_accent",
                "text_primary",
                "text_muted",
                "role_user",
                "role_assistant",
                "status_streaming",
                "status_failed",
                "status_cancelled",
                "success",
                "warning",
                "error",
                "selection_bg",
                "hover_bg",
                "focus_bg",
                "disabled",
                "composer_live",
                "composer_search",
                "composer_selected",
                "composer_permission",
                "overlay_model",
                "overlay_session",
                "overlay_search",
                "overlay_artifacts",
                "overlay_permissions",
                "overlay_selected",
                "overlay_active",
                "palette_border",
                "palette_primary",
                "palette_danger",
                "palette_disabled",
            }.issubset(token_names)
        )
        self.assertEqual(
            len(
                {
                    colors.role_user,
                    colors.role_assistant,
                    colors.status_streaming,
                    colors.success,
                    colors.error,
                }
            ),
            5,
        )
        self.assertNotIn(colors.overlay_active, {"#FFD700", "#FFBF00"})
        self.assertEqual(fallbacks.ellipsis, "...")
        self.assertEqual(fallbacks.separator, " | ")
        self.assertTrue(fallbacks.ellipsis.isascii())
        self.assertTrue(fallbacks.separator.isascii())
        self.assertTrue(fallbacks.unavailable_label.isascii())
        self.assertGreater(fallbacks.palette_detail_max, fallbacks.palette_label_max)
        self.assertEqual(skin.prompt_symbol, "raygent>")
        self.assertEqual(skin.inline_separator, " | ")
        self.assertEqual(
            RaygentProductTheme(
                name="custom-theme",
                colors=colors,
                fallbacks=fallbacks,
            ).skin,
            RAYGENT_DEFAULT_SKIN,
        )
        self.assertTrue(skin.prompt_symbol.isascii())
        self.assertTrue(skin.response_label.isascii())
        self.assertTrue(skin.tool_prefix.isascii())
        self.assertTrue(all(word.isascii() for word in skin.spinner_waiting_words))
        self.assertTrue(all(word.isascii() for word in skin.spinner_thinking_words))
        self.assertNotIn("Hermes", skin.response_label)

        with self.assertRaises(FrozenInstanceError):
            colors.text_primary = "#ffffff"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            fallbacks.ellipsis = "x"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            skin.response_label = "Other"  # type: ignore[misc]

    def test_raygent_builtin_skins_are_distinct_and_terminal_safe(self) -> None:
        skins = RAYGENT_BUILTIN_SKINS

        self.assertGreaterEqual(len(skins), 3)
        self.assertEqual(
            {skin.name for skin in skins},
            {"raygent-focus", "raygent-day", "raygent-contrast"},
        )
        self.assertTrue(all(isinstance(skin, RaygentTerminalSkin) for skin in skins))
        self.assertEqual(len({skin.colors.status_background for skin in skins}), 3)
        self.assertEqual(len({skin.colors.prompt_rule for skin in skins}), 3)
        self.assertEqual(len({skin.colors.completion_background for skin in skins}), 3)
        self.assertEqual(
            len(
                {
                    RAYGENT_DEFAULT_SKIN.colors.status_good,
                    RAYGENT_DEFAULT_SKIN.colors.status_warn,
                    RAYGENT_DEFAULT_SKIN.colors.status_bad,
                    RAYGENT_DEFAULT_SKIN.colors.prompt_rule,
                }
            ),
            4,
        )
        for skin in skins:
            self.assertTrue(skin.name.startswith("raygent-"))
            self.assertNotIn(skin.name, {"default", "ares", "mono", "slate"})
            self.assertTrue(skin.prompt_symbol.isascii())
            self.assertTrue(skin.tool_prefix.isascii())
            self.assertTrue(skin.inline_separator.isascii())
            self.assertNotIn("Hermes", skin.description)
            self.assertNotIn("Hermes", skin.response_label)

    def test_raygent_theme_css_preserves_shell_vocabulary(self) -> None:
        css = raygent_product_css()

        for selector in (
            "#status-rule",
            "#terminal-frame",
            "#conversation",
            "#prompt-panel",
            "#composer-dock",
            "#composer-context",
            "#overlay-hooks",
            "#command-completions",
            "#composer-actions",
            "#composer-submit",
            "#composer-clear",
            ".terminal-shell",
            ".terminal-compact #status-rule",
            ".terminal-compact #conversation",
            ".terminal-compact #prompt-panel",
            ".terminal-compact #command-completions",
            ".terminal-compact #overlay-hooks",
            ".terminal-compact #composer-actions",
            ".terminal-compact #composer",
            ".terminal-compact .overlay-hook",
            ".terminal-compact .composer-action",
            ".terminal-compact .palette-command",
            ".terminal-compact .command-completion",
            ".terminal-compact .context-action",
            ".terminal-roomy #conversation",
            ".terminal-roomy #prompt-panel",
            ".overlay-hook",
            ".overlay-model",
            ".overlay-session",
            ".overlay-search",
            ".overlay-artifacts",
            ".overlay-permissions",
            ".overlay-selected",
            ".overlay-hook-active",
            ".overlay-hook-selected",
            ".prompt-panel-surface",
            ".prompt-panel-transient",
            ".prompt-panel-title",
            ".prompt-panel-close",
            ".prompt-panel-overlay",
            ".prompt-panel-search",
            ".prompt-panel-selected",
            ".prompt-panel-permission",
            ".prompt-panel-detail",
            ".decision-panel-surface",
            ".decision-panel-model",
            ".decision-panel-permission",
            ".decision-panel-approval",
            ".decision-panel-clarify",
            ".decision-panel-slash-confirm",
            ".decision-panel-setup",
            ".decision-panel-summary",
            ".decision-panel-detail",
            ".decision-panel-footer",
            ".decision-choice",
            ".decision-choice.primary",
            ".decision-choice.danger",
            ".decision-choice.disabled",
            ".decision-choice.selected",
            ".composer-live",
            ".composer-replay",
            ".composer-search-active",
            ".composer-selected",
            ".composer-permission-waiting",
            ".composer-action",
            ".composer-action-primary",
            ".composer-action-secondary",
            ".composer-input",
            ".command-completions-hidden",
            ".command-completion",
            ".command-completion:hover",
            ".command-completion:focus",
            ".command-completion.disabled",
            ".conversation-surface",
            ".conversation-paused",
            ".conversation-jump-live",
            ".conversation-message",
            ".message-user",
            ".message-user-preview",
            ".message-assistant",
            ".message-response-box",
            ".message-streaming",
            ".message-complete",
            ".message-failed",
            ".message-cancelled",
            ".message-interrupted",
            ".turn-trail",
            ".turn-trail:hover",
            ".turn-trail:focus",
            ".turn-trail.selected",
            ".turn-flow",
            ".turn-flow-tool",
            ".turn-flow-reasoning",
            ".turn-flow-streaming",
            ".turn-flow-waiting",
            ".turn-flow-interrupted",
            ".turn-flow-error",
            ".turn-flow-success",
            ".permission-modality",
            ".palette-command",
            ".palette-command.primary",
            ".palette-command.danger",
            ".palette-command.disabled",
            ".selected",
            ".selectable:focus",
            ".palette-command.selected",
            ".context-action",
            ".context-action.primary",
            ".context-action.danger",
            ".context-action.disabled",
            ".inspector-summary",
            ".inspector-detail",
            ".search-match",
        ):
            self.assertIn(selector, css)

        self.assertIn("height: 1;", css)
        self.assertIn("text-wrap: nowrap;", css)

        self.assertLess(
            css.index(".prompt-panel-detail"),
            css.index(".prompt-panel-selected"),
        )
        self.assertLess(
            css.index(".prompt-panel-detail"),
            css.index(".prompt-panel-permission"),
        )

        for old_literal in (
            "#111318",
            "#1d2430",
            "#4f7cff",
            "#2d3648",
            "#8fb3ff",
        ):
            self.assertNotIn(old_literal, css)

        self.assertIn(RAYGENT_DARK_THEME.colors.border_accent, css)
        self.assertIn(RAYGENT_DARK_THEME.colors.overlay_active, css)
        self.assertIn(RAYGENT_DEFAULT_SKIN.colors.status_background, css)
        self.assertIn(RAYGENT_DEFAULT_SKIN.colors.prompt_rule, css)
        self.assertIn(RAYGENT_DEFAULT_SKIN.colors.response_border, css)
        self.assertIn(RAYGENT_DEFAULT_SKIN.colors.completion_background, css)
        self.assertIn(RAYGENT_DEFAULT_SKIN.colors.reasoning_accent, css)
        for declaration in (
            "min-width: 0",
            "max-width: 100%",
            "overflow-x: hidden",
            "text-wrap: wrap",
            "text-wrap: nowrap",
            "text-overflow: ellipsis",
            "text-overflow: fold",
            "text-style: bold",
            "text-style: dim",
        ):
            self.assertIn(declaration, css)
        for forbidden in ("font-size:", "vw", "vh", "@media"):
            self.assertNotIn(forbidden, css)

    def test_status_strip_helpers_are_exported_and_bounded(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    repo="/Users/example/repo-with-a-long-name",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    capabilities=(
                        "prompt.submit",
                        "turn.abort",
                        "permission.decide",
                    ),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                    repo="/Users/example/repo-with-a-long-name",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    metadata=(("context_profile", "large"),),
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                ),
                GoalStatusEvent(
                    event_id="goal-status",
                    seq=4,
                    goal_id="goal-1",
                    session_id="sdk-live",
                    status="active",
                    tokens_used=42,
                    token_budget=100,
                ),
            )
        )

        segments = build_status_strip_segments(
            state,
            mode_label="live sdk",
            live_attached=True,
            pending_permission_count=1,
        )
        line = build_status_strip_text(
            state,
            mode_label="live sdk",
            live_attached=True,
            pending_permission_count=1,
        )

        self.assertTrue(
            all(isinstance(segment, StatusStripSegment) for segment in segments)
        )
        self.assertNotIn("\n", line)
        self.assertIn("Raygent", line)
        self.assertIn("live", line)
        self.assertIn("model deepseek:deepseek-chat", line)
        self.assertIn("repo repo-with-a-long-name", line)
        self.assertIn("permission 1", line)
        self.assertIn("usage 42/100", line)
        self.assertIn("caps prompt+abort+permission", line)
        self.assertNotIn("/Users/example", line)

        windows_state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-windows",
                    seq=1,
                    session_id="sdk-windows",
                    repo=r"C:\Users\example\repo-name",
                ),
            )
        )
        windows_line = build_status_strip_text(
            windows_state,
            mode_label="live sdk",
            live_attached=True,
        )

        self.assertIn("repo repo-name", windows_line)
        self.assertNotIn(r"C:\Users\example", windows_line)

    def test_decision_panel_helpers_are_exported_and_boundary_safe(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway-live",
                    seq=1,
                    session_id="sdk-live",
                    provider_profile="deepseek",
                    model="deepseek-chat",
                    capabilities=("prompt.submit", "permission.decide"),
                ),
                SessionInfoEvent(
                    event_id="session-live",
                    seq=2,
                    session_id="sdk-live",
                    title="Raygent SDK Live",
                ),
                PermissionRequestEvent(
                    event_id="permission-request",
                    seq=3,
                    request_id="permission:write",
                    tool_name="write_file",
                    reason="needs write permission",
                    session_id="sdk-live",
                    choices=(
                        DecisionChoice("allow-once", "Allow once", "primary"),
                        DecisionChoice("deny", "Deny", "danger"),
                    ),
                ),
                ApprovalRequestEvent(
                    event_id="approval-request",
                    seq=4,
                    request_id="approval:continue",
                    title="Continue run?",
                    reason="expensive model warning",
                    session_id="sdk-live",
                    choices=(
                        DecisionChoice("approve", "Approve", "primary"),
                        DecisionChoice("reject", "Reject", "danger"),
                    ),
                ),
            )
        )
        permission_state = select_shell_object(state, "permission:write")
        approval_state = select_shell_object(state, "approval:continue")
        permission_detail = permission_state.selected_detail
        approval_detail = approval_state.selected_detail
        self.assertIsNotNone(permission_detail)
        self.assertIsNotNone(approval_detail)
        assert permission_detail is not None
        assert approval_detail is not None

        model_panel = model_decision_panel(state, preferred_provider_profile="openai")
        permission_panel = selected_decision_panel(
            permission_state,
            permission_detail,
            allow_live_permission_commands=True,
        )
        approval_panel = selected_decision_panel(
            approval_state,
            approval_detail,
            allow_live_permission_commands=True,
        )
        staged_panel = staged_slash_decision_panel("/new")

        self.assertIsInstance(model_panel, DecisionPanel)
        self.assertTrue(
            all(
                isinstance(choice, DecisionPanelChoice)
                for choice in model_panel.choices
            )
        )
        self.assertEqual(model_panel.kind, "model")
        self.assertIn("setup", model_panel.modifiers)
        self.assertIn(
            "/model openai",
            tuple(choice.command for choice in model_panel.choices),
        )
        self.assertIsNotNone(permission_panel)
        assert permission_panel is not None
        self.assertEqual(permission_panel.kind, "permission")
        self.assertIn(
            "/allow selected",
            tuple(choice.command for choice in permission_panel.choices),
        )
        self.assertIsNotNone(approval_panel)
        assert approval_panel is not None
        self.assertEqual(approval_panel.kind, "approval")
        self.assertFalse(any(choice.enabled for choice in approval_panel.choices))
        self.assertIn("clarify", approval_panel.modifiers)
        self.assertIsNotNone(staged_panel)
        assert staged_panel is not None
        self.assertEqual(staged_panel.kind, "slash-confirm")
        self.assertIn("clarify", staged_panel.modifiers)
        self.assertIn("/commands", tuple(choice.command for choice in staged_panel.choices))

        context_panel = decision_panel_for_context(
            permission_state,
            allow_live_permission_commands=True,
        )
        self.assertEqual(context_panel, permission_panel)
        self.assertEqual(
            decision_panel_for_context(
                permission_state,
                active_overlay_group="permissions",
                allow_live_permission_commands=True,
            ),
            permission_panel,
        )
        self.assertIsNone(
            decision_panel_for_context(
                permission_state,
                active_overlay_group="search",
                allow_live_permission_commands=True,
            )
        )

    def test_product_command_registry_drives_help_resolution_and_completion(self) -> None:
        definitions = {definition.name: definition for definition in PRODUCT_COMMAND_REGISTRY}

        self.assertIsInstance(definitions["help"], ProductCommandDefinition)
        self.assertIsInstance(command_completion_rows("/mo")[0], CommandCompletionRow)
        self.assertEqual(
            resolve_command_definition("/transcript search needle"),
            definitions["transcript search"],
        )
        self.assertEqual(resolve_command_definition("/commands"), definitions["commands"])
        self.assertEqual(definitions["tools"].availability, "staged")
        self.assertFalse(definitions["tools"].enabled)

        help_text = "\n".join(command_help_lines())
        self.assertIn("/help", help_text)
        self.assertIn("/task-output inspect <task-id|selected>", help_text)
        self.assertIn("/tools", help_text)
        self.assertIn("Raygent owns tool execution", help_text)

        model_completion = command_completion_rows("/mo")
        self.assertEqual(tuple(row.completion_text for row in model_completion), ("/model ",))
        staged_completion = command_completion_rows("/too")
        self.assertEqual(tuple(row.completion_text for row in staged_completion), ("/tools",))
        self.assertFalse(staged_completion[0].enabled)
        self.assertEqual(command_completion_rows("ordinary prose"), ())

    def test_event_serialization_keeps_event_type_channel_and_payload(self) -> None:
        event = GatewayReadyEvent(
            event_id="evt-001",
            seq=1,
            session_id="session-1",
            repo="/repo",
            provider_profile="deepseek",
            model="deepseek-v4-flash",
            capabilities=("prompt.submit", "turn.abort"),
        )

        payload = event_to_dict(event)

        self.assertEqual(payload["type"], "gateway.ready")
        self.assertEqual(payload["channel"], "status")
        self.assertEqual(payload["seq"], 1)
        self.assertEqual(payload["capabilities"], ["prompt.submit", "turn.abort"])
        self.assertEqual(payload["provider_profile"], "deepseek")

    def test_empty_tuple_fields_serialize_as_lists_not_metadata_maps(self) -> None:
        event = GatewayReadyEvent(
            event_id="evt-empty",
            seq=1,
            session_id="session-1",
        )
        command = SubmitPromptCommand(
            command_id="cmd-empty",
            prompt="hello",
        )

        self.assertEqual(event_to_dict(event)["capabilities"], [])
        self.assertEqual(command_to_dict(command)["context_refs"], [])

    def test_tool_event_serialization_keeps_safe_summaries(self) -> None:
        event = ToolFinishedEvent(
            event_id="evt-tool",
            seq=7,
            tool_call_id="tool-1",
            name="read_file",
            session_id="session-1",
            output_summary="read README.md",
            duration_ms=42,
        )

        payload = event_to_dict(event)

        self.assertEqual(payload["type"], "tool.finished")
        self.assertEqual(payload["channel"], "activity")
        self.assertEqual(payload["output_summary"], "read README.md")
        self.assertEqual(payload["duration_ms"], 42)

    def test_command_serialization_covers_operator_actions(self) -> None:
        commands = (
            SubmitPromptCommand(
                command_id="cmd-001",
                prompt="inspect this repo",
                session_id="session-1",
                context_refs=("artifact-1",),
            ),
            PermissionDecisionCommand(
                command_id="cmd-002",
                request_id="permission-1",
                decision="allow",
                choice_id="allow-once",
            ),
            ApprovalDecisionCommand(
                command_id="cmd-003",
                request_id="approval-1",
                decision="reject",
                reason="not needed",
            ),
            AbortTurnCommand(
                command_id="cmd-004",
                session_id="session-1",
                turn_id="turn-1",
                reason="operator requested abort",
            ),
            RefreshLiveCommand(
                command_id="cmd-refresh",
                session_id="session-1",
            ),
            TranscriptSearchCommand(
                command_id="cmd-transcript-search",
                query="needle",
                session_id="session-1",
                max_results=3,
            ),
            TaskOutputInspectCommand(
                command_id="cmd-task-output",
                task_id="task-1",
                session_id="session-1",
                max_bytes=512,
            ),
            GoalActionCommand(
                command_id="cmd-goal",
                action="start",
                session_id="session-1",
                objective="ship RTUIR-004",
                max_continuations=2,
            ),
            ResumeSessionCommand(
                command_id="cmd-005",
                session_id="session-1",
            ),
            SelectObjectCommand(
                command_id="cmd-006",
                object_id="artifact-1",
                object_kind="artifact",
            ),
            ExportSummaryCommand(
                command_id="cmd-007",
                object_id="artifact-1",
                object_kind="artifact",
                destination="artifact.json",
            ),
            SetModelProfileCommand(
                command_id="cmd-008",
                provider_profile="deepseek",
                model="deepseek-v4-flash",
                metadata=(("source", "operator"),),
            ),
        )

        payloads = tuple(command_to_dict(command) for command in commands)

        self.assertEqual(
            tuple(payload["type"] for payload in payloads),
            (
                "prompt.submit",
                "permission.decide",
                "approval.decide",
                "turn.abort",
                "live.refresh",
                "transcript.search",
                "task_output.inspect",
                "goal.action",
                "session.resume",
                "object.select",
                "summary.export",
                "model_profile.set",
            ),
        )
        self.assertEqual(payloads[0]["context_refs"], ["artifact-1"])
        self.assertEqual(payloads[1]["decision"], "allow")
        self.assertEqual(payloads[2]["decision"], "reject")
        self.assertEqual(payloads[3]["reason"], "operator requested abort")
        self.assertEqual(payloads[4]["session_id"], "session-1")
        self.assertEqual(payloads[5]["query"], "needle")
        self.assertEqual(payloads[5]["max_results"], 3)
        self.assertEqual(payloads[6]["task_id"], "task-1")
        self.assertEqual(payloads[6]["max_bytes"], 512)
        self.assertEqual(payloads[7]["action"], "start")
        self.assertEqual(payloads[7]["max_continuations"], 2)
        self.assertEqual(payloads[8]["session_id"], "session-1")
        self.assertEqual(payloads[9]["object_kind"], "artifact")
        self.assertEqual(payloads[10]["destination"], "artifact.json")
        self.assertEqual(payloads[11]["metadata"], {"source": "operator"})
        self.assertNotIn("bypassPermissions", repr(payloads))

    def test_product_object_key_includes_kind_session_and_display_id(self) -> None:
        key = ProductObjectKey(
            kind="task",
            object_id="task/one",
            session_id="session:one",
        )

        encoded = product_object_key(
            "task",
            "task/one",
            session_id="session:one",
        )

        self.assertEqual(str(key), encoded)
        self.assertEqual(key.value, encoded)
        self.assertEqual(encoded, "pok:task:session%3Aone:task%2Fone")
        self.assertNotEqual(
            encoded,
            product_object_key("worker", "task/one", session_id="session:one"),
        )
        self.assertNotEqual(
            encoded,
            product_object_key("task", "task/one", session_id="session:two"),
        )

    def test_command_object_kinds_include_runtime_objects(self) -> None:
        select_task = SelectObjectCommand(
            command_id="cmd-select-task",
            object_id="task-1",
            object_kind="task",
        )
        export_worker = ExportSummaryCommand(
            command_id="cmd-export-worker",
            object_id="worker-1",
            object_kind="worker",
        )

        self.assertEqual(command_to_dict(select_task)["object_kind"], "task")
        self.assertEqual(command_to_dict(export_worker)["object_kind"], "worker")

    def test_artifact_catalog_row_is_exported_from_product_contract(self) -> None:
        state = build_shell_state(
            (
                ArtifactAvailableEvent(
                    event_id="artifact-1",
                    seq=1,
                    artifact_id="artifact-1",
                    kind="artifact",
                    session_id="session-1",
                    summary="safe artifact",
                    metadata=(("runtime_descriptor_type", "artifact"),),
                ),
            )
        )

        [catalog] = artifact_catalog_rows(state)

        self.assertIsInstance(catalog, ArtifactCatalogRow)
        self.assertEqual(catalog.artifact_id, "artifact-1")
        self.assertEqual(catalog.descriptor_type, "artifact")
        [group] = catalog_group_rows(state)
        self.assertIsInstance(group, CatalogGroupRow)
        self.assertEqual(group.group_id, "artifacts")

    def test_turn_trail_rows_are_exported_from_product_contract(self) -> None:
        state = build_shell_state(
            (
                UserMessageEvent(
                    event_id="user",
                    seq=1,
                    message_id="message-1",
                    text="hello",
                    session_id="session-1",
                    turn_id="turn-1",
                ),
                ToolFinishedEvent(
                    event_id="tool",
                    seq=2,
                    tool_call_id="tool-1",
                    name="read_file",
                    session_id="session-1",
                    turn_id="turn-1",
                    output_summary="read README.md",
                ),
            )
        )

        [trail] = turn_trail_rows(state)

        self.assertIsInstance(trail, TurnTrailRow)
        self.assertEqual(state.turn_trails, (trail,))
        self.assertEqual(trail.turn_id, "turn-1")
        self.assertEqual(trail.item_count, 1)
        self.assertEqual(trail.items[0].source, "tool")

    def test_command_palette_rows_are_exported_from_product_contract(self) -> None:
        state = select_shell_object(build_shell_state(default_fake_events()), "artifact-001")

        artifact_rows = command_palette_rows(state, "artifacts")
        model_rows = command_palette_rows(state, "model")

        self.assertTrue(artifact_rows)
        self.assertIsInstance(artifact_rows[0], CommandPaletteRow)
        self.assertTrue(all(row.group_id == "artifacts" for row in artifact_rows))
        self.assertIn(
            ("Export Selected Artifact", "/export selected", True),
            tuple((row.label, row.command, row.enabled) for row in artifact_rows),
        )
        self.assertIn(
            (
                "Select summary: artifact-001",
                f"/select {state.artifacts[0].object_key}",
                True,
            ),
            tuple((row.label, row.command, row.enabled) for row in artifact_rows),
        )
        self.assertEqual(tuple(row.group_id for row in model_rows), ("model",) * 5)
        self.assertFalse(model_rows[0].enabled)
        self.assertIn(
            ("DeepSeek", "/model deepseek", True),
            tuple((row.label, row.command, row.enabled) for row in model_rows),
        )
        self.assertEqual(command_palette_rows(state, "missing"), ())

    def test_model_provider_profile_rows_are_exported_from_product_contract(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway",
                    seq=1,
                    session_id="session-1",
                    provider_profile="deepseek",
                    model="deepseek-v4-flash",
                ),
            )
        )

        rows = model_provider_profile_rows(state)
        preferred_rows = model_provider_profile_rows(
            state,
            preferred_provider_profile="openai",
        )
        deepseek = next(row for row in rows if row.profile_id == "deepseek")
        preferred_openai = next(
            row for row in preferred_rows if row.profile_id == "openai"
        )
        current_deepseek = next(
            row for row in preferred_rows if row.profile_id == "deepseek"
        )

        self.assertIsInstance(deepseek, ModelProviderProfileRow)
        self.assertTrue(deepseek.current)
        self.assertTrue(deepseek.selected)
        self.assertEqual(deepseek.label, "DeepSeek")
        self.assertEqual(deepseek.default_model, "deepseek-v4-flash")
        self.assertEqual(
            deepseek.default_provider,
            "raygent_tui.providers.deepseek:build_provider",
        )
        self.assertEqual(deepseek.credential_hint, "DEEPSEEK_API_KEY")
        self.assertIn("lazy Anthropic-compatible SDK client", deepseek.sdk_policy)
        self.assertEqual(deepseek.command, "/model deepseek")
        self.assertTrue(preferred_openai.selected)
        self.assertFalse(preferred_openai.current)
        self.assertTrue(current_deepseek.current)
        self.assertFalse(current_deepseek.selected)

    def test_session_continuity_row_is_exported_from_product_contract(self) -> None:
        state = build_shell_state(
            (
                GatewayReadyEvent(
                    event_id="gateway",
                    seq=1,
                    session_id="session-1",
                    capabilities=("session.open", "session.replay"),
                ),
                SessionInfoEvent(
                    event_id="session-1",
                    seq=2,
                    session_id="session-1",
                    title="Replay session",
                    metadata=(
                        ("index_source", "replay.discovery"),
                        ("transcript_path", "/repo/session.jsonl"),
                    ),
                ),
            )
        )

        [continuity] = session_continuity_rows(state)

        self.assertIsInstance(continuity, SessionContinuityRow)
        self.assertEqual(continuity.session_id, "session-1")
        self.assertTrue(continuity.replay_openable)
        self.assertIn("handoff:replay_open", continuity.facets)

    def test_goal_events_are_activity_events_not_transcript(self) -> None:
        status = GoalStatusEvent(
            event_id="evt-goal",
            seq=1,
            goal_id="goal-1",
            session_id="session-1",
            status="active",
            objective="ship RTUIR-004",
            turn_count=1,
            tokens_used=42,
            metadata=(("artifact_count", 0),),
        )
        runtime_event = GoalRuntimeEvent(
            event_id="evt-goal-runtime",
            seq=2,
            goal_id="goal-1",
            session_id="session-1",
            event_type="goal_created",
            status="active",
            metadata=(("turn_count", 1),),
        )

        status_payload = event_to_dict(status)
        runtime_payload = event_to_dict(runtime_event)

        self.assertEqual(status_payload["type"], "goal.status")
        self.assertEqual(status_payload["channel"], "activity")
        self.assertEqual(status_payload["metadata"], {"artifact_count": 0})
        self.assertEqual(runtime_payload["type"], "goal.event")
        self.assertEqual(runtime_payload["channel"], "activity")
        self.assertFalse(is_transcript_event(status))
        self.assertFalse(is_transcript_event(runtime_event))

    def test_runtime_object_events_are_activity_events_not_transcript(self) -> None:
        task = RuntimeObjectEvent(
            event_id="evt-task",
            seq=1,
            object_kind="task",
            object_id="task-1",
            session_id="session-1",
            state="pending",
            label="Task one",
            metadata=(("safe_count", 1),),
        )

        payload = event_to_dict(task)

        self.assertEqual(payload["type"], "runtime.object")
        self.assertEqual(payload["channel"], "activity")
        self.assertEqual(payload["object_kind"], "task")
        self.assertEqual(payload["metadata"], {"safe_count": 1})
        self.assertFalse(is_transcript_event(task))

    def test_gateway_logs_are_diagnostic_not_transcript(self) -> None:
        user = UserMessageEvent(
            event_id="evt-user",
            seq=1,
            message_id="msg-user",
            text="hello",
            session_id="session-1",
        )
        log = GatewayLogEvent(
            event_id="evt-log",
            seq=2,
            message="rpc heartbeat",
            metadata=(("request_id", "rpc-1"),),
        )
        events = (user, log)

        self.assertTrue(is_transcript_event(user))
        self.assertFalse(is_transcript_event(log))
        self.assertEqual(transcript_events(events), (user,))
        self.assertEqual(diagnostic_events(events), (log,))

        payload = event_to_dict(log)
        self.assertEqual(payload["channel"], "diagnostic")
        self.assertFalse(payload["transcript_visible"])
        self.assertEqual(payload["metadata"], {"request_id": "rpc-1"})

    def test_permission_and_approval_request_shapes_are_explicit(self) -> None:
        permission = PermissionRequestEvent(
            event_id="evt-permission",
            seq=1,
            request_id="permission-1",
            tool_name="Write",
            reason="Requires operator confirmation.",
            session_id="session-1",
            input_summary="README.md",
            affected_scope="/repo/README.md",
            choices=(
                DecisionChoice("allow-once", "Allow once", "primary"),
                DecisionChoice("deny", "Deny", "danger"),
            ),
        )
        approval = ApprovalRequestEvent(
            event_id="evt-approval",
            seq=2,
            request_id="approval-1",
            title="Continue run?",
            reason="The next step will modify files.",
            session_id="session-1",
            choices=(DecisionChoice("approve", "Approve", "primary"),),
        )

        permission_payload = event_to_dict(permission)
        approval_payload = event_to_dict(approval)

        self.assertEqual(permission_payload["type"], "permission.request")
        self.assertEqual(permission_payload["channel"], "approval")
        self.assertEqual(permission_payload["tool_name"], "Write")
        self.assertEqual(permission_payload["affected_scope"], "/repo/README.md")
        self.assertEqual(permission_payload["choices"][0]["id"], "allow-once")
        self.assertEqual(approval_payload["type"], "approval.request")
        self.assertEqual(approval_payload["title"], "Continue run?")

    def test_permission_and_approval_result_shapes_are_explicit(self) -> None:
        permission = PermissionResultEvent(
            event_id="evt-permission-result",
            seq=1,
            request_id="permission-1",
            decision="deny",
            session_id="session-1",
            reason="outside scope",
            choice_id="deny",
        )
        approval = ApprovalResultEvent(
            event_id="evt-approval-result",
            seq=2,
            request_id="approval-1",
            decision="approve",
            session_id="session-1",
            reason="continue",
            choice_id="approve",
        )

        self.assertEqual(event_to_dict(permission)["type"], "permission.result")
        self.assertEqual(event_to_dict(permission)["decision"], "deny")
        self.assertEqual(event_to_dict(approval)["type"], "approval.result")
        self.assertEqual(event_to_dict(approval)["decision"], "approve")

    def test_fake_gateway_sequence_is_deterministic_and_ordered(self) -> None:
        first = default_fake_events()
        second = default_fake_events()

        self.assertEqual(
            tuple(event_to_dict(event) for event in first),
            tuple(event_to_dict(event) for event in second),
        )
        self.assertEqual(tuple(event.seq for event in first), tuple(range(1, 13)))
        self.assertIn("gateway.log", tuple(event.type for event in first))
        self.assertEqual(len(transcript_events(first)), 3)
        self.assertEqual(len(diagnostic_events(first)), 1)

    def test_fake_gateway_records_commands_without_running_runtime_work(self) -> None:
        gateway = FakeProductGateway()
        command = SubmitPromptCommand(command_id="cmd-1", prompt="hello")

        receipt = gateway.dispatch(command)

        self.assertEqual(gateway.commands, [command])
        self.assertEqual(receipt.type, "status.notice")
        self.assertEqual(receipt.title, "Command queued")
        self.assertEqual(receipt.detail, "prompt.submit")

    def test_fake_gateway_can_record_commands_without_seed_events(self) -> None:
        gateway = FakeProductGateway(events=())
        command = SubmitPromptCommand(command_id="cmd-1", prompt="hello")

        receipt = gateway.dispatch(command)

        self.assertEqual(receipt.seq, 1)
        self.assertEqual(gateway.commands, [command])


if __name__ == "__main__":
    unittest.main()
