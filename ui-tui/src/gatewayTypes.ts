import type {
  SessionInfo,
  SlashCategory,
  SubagentStatus,
  Usage,
  WorkspaceCapabilitiesInfo,
  WorkspaceProfileInfo
} from './types.js'

export type GatewaySkinSelection = 'auto' | 'high_contrast' | 'iris' | 'profile' | 'raygent_dark' | 'raygent_light'
export type GatewaySkinId = Exclude<GatewaySkinSelection, 'auto'>

export interface GatewaySkinColors {
  accent: string
  border: string
  completionBg: string
  completionCurrentBg: string
  completionMetaBg: string
  completionMetaCurrentBg: string
  diffAdded: string
  diffAddedWord: string
  diffRemoved: string
  diffRemovedWord: string
  error: string
  label: string
  muted: string
  ok: string
  primary: string
  prompt: string
  selectionBg: string
  sessionBorder: string
  sessionLabel: string
  shellDollar: string
  statusBad: string
  statusBg: string
  statusCritical: string
  statusFg: string
  statusGood: string
  statusWarn: string
  text: string
  warn: string
}

export interface GatewaySkinGlyphs {
  disclosureClosed: string
  disclosureOpen: string
  focus: string
  product: string
}

export interface GatewaySkin {
  color_mode: 'ansi256' | 'truecolor'
  colors: GatewaySkinColors
  glyphs: GatewaySkinGlyphs
  id: GatewaySkinId
  label: string
  profile_preset?: string
  schema_version: 1
  selection: GatewaySkinSelection
  variant: 'dark' | 'light'
  warning?: string
}

export interface GatewaySkinChoice {
  id: GatewaySkinSelection
  label: string
}

export interface GatewayRenderingCapabilities {
  assistant_complete?: boolean
  compact_boundary?: boolean
  kernel_metadata_activity?: boolean
  message_delta?: boolean
  reasoning_available?: boolean
  reasoning_delta?: boolean
  result_status?: boolean
  tool_complete?: boolean
  tool_progress?: boolean
  tool_start?: boolean
}

export interface GatewayCompletionItem {
  display: string
  meta?: string
  text: string
}

export interface GatewayTranscriptMessage {
  assistant_ordinal?: number
  context?: string
  name?: string
  role: 'assistant' | 'system' | 'tool' | 'user'
  text?: string
}

// ── Commands / completion ────────────────────────────────────────────

export interface CommandsCatalogResponse {
  canon?: Record<string, string>
  categories?: SlashCategory[]
  pairs?: [string, string][]
  skill_count?: number
  sub?: Record<string, string[]>
  warning?: string
}

export interface CompletionResponse {
  items?: GatewayCompletionItem[]
  replace_from?: number
}

export interface SlashExecResponse {
  output?: string
  warning?: string
}

export type CommandDispatchResponse =
  | { output?: string; type: 'exec' | 'plugin' }
  | { target: string; type: 'alias' }
  | { message?: string; name: string; type: 'skill' }
  | { message: string; notice?: string; type: 'send' }
  | { message: string; notice?: string; type: 'prefill' }

// ── Config ───────────────────────────────────────────────────────────

export interface ConfigDisplayConfig {
  bell_on_complete?: boolean
  busy_input_mode?: string
  details_mode?: string
  inline_diffs?: boolean
  mouse_tracking?: boolean | null | number | string
  sections?: Record<string, string>
  show_cost?: boolean
  show_reasoning?: boolean
  streaming?: boolean
  thinking_mode?: string
  /**
   * Nudge the user toward the /agents spawn-tree dashboard the first time a
   * turn starts delegating, via a one-time transient activity hint.  Opens
   * nothing — just advertises the command.  Default true.
   */
  tui_agents_nudge?: boolean
  tui_auto_resume_recent?: boolean
  tui_compact?: boolean
  /** Legacy alias for display.mouse_tracking. */
  tui_mouse?: boolean | null | number | string
  // Forward-compat: backend may send styles this client doesn't know yet —
  // `normalizeIndicatorStyle` falls back to 'kaomoji' for those — but the
  // wire type is documented as `string` so consumers don't get a false
  // narrowing-and-autocomplete contract on a value that requires runtime
  // validation anyway.
  tui_status_indicator?: string
}

export interface ConfigVoiceConfig {
  // Raw `yaml.safe_load()` value from config; may be non-string if hand-edited.
  // Callers must normalize/validate at runtime (parseVoiceRecordKey()).
  record_key?: unknown
}

export interface ConfigFullResponse {
  config?: { display?: ConfigDisplayConfig; voice?: ConfigVoiceConfig; paste_collapse_threshold?: number; paste_collapse_char_threshold?: number }
}

export interface ConfigMtimeResponse {
  mtime?: number
}

export interface ConfigGetValueResponse {
  choices?: GatewaySkinChoice[]
  display?: string
  home?: string
  skin?: GatewaySkin
  value?: string
}

export interface ConfigSetResponse {
  choices?: GatewaySkinChoice[]
  confirm_message?: string
  confirm_required?: boolean
  credential_warning?: string
  history_reset?: boolean
  info?: SessionInfo
  skin?: GatewaySkin
  value?: string
  warning?: string
}

export interface SetupStatusResponse {
  provider_readiness?: Array<{
    credential_status?: string
    dependency_status?: string
    key_env?: string
    name?: string
    provider_import_status?: string
    ready?: boolean
    setup_hint?: string
    slug?: string
  }>
  provider_configured?: boolean
  provider_mode?: 'fake' | 'real' | string
  ready_provider_profiles?: string[]
  real_provider_configured?: boolean
  workspace_capabilities?: WorkspaceCapabilitiesInfo
  workspace_profile?: WorkspaceProfileInfo
}

// ── Session lifecycle ────────────────────────────────────────────────

export interface SessionCreateParams {
  cols?: number
  cwd?: string
  model?: string
  mcp_trust_digest?: string
  overlays?: RaygentPresetOverlay[]
  preset?: RaygentPreset
  preset_options?: RaygentPresetOptions
  provider?: unknown
  provider_profile?: string
  runtime_profile?: SessionRuntimeProfile
  session_id?: string
}

export type RaygentPreset = string

export type RaygentPresetOverlay =
  | 'artifacts'
  | 'compaction'
  | 'events'
  | 'session_index'
  | 'task_output'
  | 'transcripts'

export interface RaygentPresetOptions {
  acknowledgements?: Partial<Record<RaygentAcknowledgementName, boolean>>
  memory_dir?: string
}

export type RaygentAcknowledgementName =
  | 'agents'
  | 'filesystem_mutation'
  | 'full_agent'
  | 'mcp'
  | 'shell'
  | 'worktree'

export interface RaygentDeveloperAuthorityLevel {
  acknowledgements?: RaygentAcknowledgementName[]
  name?: string
  requires_wiring?: string[]
  safety_notes?: string[]
  summary?: string
  title?: string
  wired?: string[]
}

export interface RaygentFullAgentManifest {
  excluded?: string[]
  requires_wiring?: string[]
  version?: string
  wired?: string[]
}

export interface RaygentPresetDescriptor {
  developer_authority_ladder?: RaygentDeveloperAuthorityLevel[]
  capabilities?: string[]
  compatible?: boolean
  context_policy?: string
  context_profile?: string
  create_flags?: string
  disabled_reason?: string
  enable_bash?: boolean
  id: string
  label?: string
  preset_overlays?: string[]
  required_options?: string[]
  requirement_reason?: string
  requires_acknowledgement?: boolean
  requires_explicit_permission_options?: boolean
  resolved_capabilities?: string[]
  resolved_required_options?: string[]
  resolved_safety_notes?: string[]
  full_agent_manifest?: RaygentFullAgentManifest
  acknowledgement_descriptions?: Partial<Record<RaygentAcknowledgementName, string>>
  acknowledgements?: RaygentAcknowledgementName[]
  recommended?: string[]
  safety_notes?: string[]
  source?: string
  summary?: string
  supported?: boolean
  tool_names?: string[]
  tool_policy?: string
}

export interface SessionRuntimeProfile {
  context?: 'environment' | 'none' | 'project'
  enable_bash?: boolean
  enable_goal_runtime?: boolean
  goal_runtime_install_on_create?: boolean
  permission_mode?: 'acceptEdits' | 'default' | 'dontAsk' | 'plan'
  tools?: 'file' | 'none' | 'project' | 'readonly'
}

export interface SessionCreateResponse {
  info?: SessionInfo & { config_warning?: string; credential_warning?: string }
  session_id: string
}

export interface SessionResumeResponse {
  approval_revision?: number
  recovery?: SessionRecoveryInfo
  inflight?: null | SessionInflightTurn
  info?: SessionInfo
  message_count?: number
  messages: GatewayTranscriptMessage[]
  pending_approvals?: ApprovalRequestPayload[]
  resumed?: string
  running?: boolean
  session_id: string
  started_at?: number
  status?: LiveSessionStatus
}

export type LiveSessionStatus = 'idle' | 'starting' | 'waiting' | 'working'

export interface SessionActiveItem {
  current?: boolean
  id: string
  last_active?: number
  message_count?: number
  model?: string
  pending_approval_count?: number
  preview?: string
  session_key?: string
  started_at?: number
  status: LiveSessionStatus
  title?: string
}

export interface SessionActiveListResponse {
  sessions?: SessionActiveItem[]
}

export interface SessionInflightTurn {
  assistant?: string
  streaming?: boolean
  user?: string
}

export interface SessionActivateResponse {
  approval_revision?: number
  inflight?: null | SessionInflightTurn
  info?: SessionInfo
  message_count?: number
  messages: GatewayTranscriptMessage[]
  pending_approvals?: ApprovalRequestPayload[]
  running?: boolean
  session_id: string
  session_key?: string
  started_at?: number
  status?: LiveSessionStatus
}

export type SessionCatalogStatus = 'cataloged' | 'closed' | 'deleted' | 'live' | 'recovery_staged' | string

export interface SessionIndexInfo {
  agent_id?: string
  branch_key?: string
  branch_kind?: 'main' | 'sidechain' | string
  compact_boundary_count?: number
  content_replacement_count?: number
  first_entry_at?: number | null
  last_entry_at?: number | null
  lineage_root_session_id?: string
  parent_session_id?: string
  runtime_session_id?: string
  source?: string
  source_path_present?: boolean
  stream_event_count?: number
  warning_count?: number
}

export interface SessionRuntimeEventSummary {
  abort_count?: number
  compact_boundary_count?: number
  event_count?: number
  first_event_at?: number | null
  last_effective_model?: string
  last_event_at?: number | null
  last_terminal_reason?: string
  model_stream_count?: number
  terminal_count?: number
  usage?: Partial<SessionUsageResponse>
}

export interface SessionRuntimeTaskSummary {
  active_count?: number
  blocked_count?: number
  failed_count?: number
  running_count?: number
  status_counts?: Record<string, number>
  task_count?: number
  task_ids?: string[]
  terminal_count?: number
}

export interface SessionSearchMatch {
  agent_id?: string
  created_at?: number | null
  entry_id?: string
  is_sidechain?: boolean
  role?: string
  score?: number
  snippet?: string
  snippet_truncated?: boolean
}

export interface SessionListItem {
  catalog_backed?: boolean
  deletable?: boolean
  id: string
  index?: SessionIndexInfo
  index_status?: 'catalog_cache' | 'indexed' | 'not_indexed' | string
  last_active?: number
  message_count: number
  model?: string
  preview: string
  provider_profile?: string
  recoverable?: boolean
  recovery_status?: string
  runtime_events?: SessionRuntimeEventSummary
  runtime_tasks?: SessionRuntimeTaskSummary
  runtime_profile?: Record<string, unknown>
  search_match_count?: number
  search_matches?: SessionSearchMatch[]
  session_key?: string
  source?: string
  started_at: number
  status?: SessionCatalogStatus
  title: string
  usage?: Partial<SessionUsageResponse>
  workspace_profile_hash?: string
}

export interface SessionListResponse {
  query?: string
  sessions?: SessionListItem[]
  truncated?: boolean
  warning?: string
}

export interface SessionActivityEvent {
  agent_id?: string
  created_at?: null | number
  event_id?: string
  iteration?: null | number
  kind: string
  label: string
  parent_event_id?: string
  payload?: Record<string, unknown>
  runtime_session_id?: string
  sequence: number
  session_id?: string
  turn_id?: string
  turn_index?: null | number
}

export interface SessionActivityResponse {
  after_sequence?: null | number
  agent_id?: string
  events?: SessionActivityEvent[]
  last_sequence?: null | number
  limit?: number
  runtime_session_id?: string
  scanned?: number
  session_id?: string
  truncated?: boolean
  warning?: string
}

export interface SessionDeleteResponse {
  deleted: string
}

export interface SessionMostRecentResponse {
  session_id?: null | string
  source?: string
  started_at?: number
  title?: string
}

export interface SessionTitleResponse {
  pending?: boolean
  session_key?: string
  title?: string
}

export interface SessionSaveResponse {
  file?: string
  format?: string
  message_count?: number
  source?: string
  warnings?: string[]
}

export interface SessionLastAssistantResponse {
  available?: boolean
  session_id?: string
  source?: string
  text?: string
  warnings?: string[]
}

export interface SessionCopyTextResponse {
  assistant_ordinal?: number
  available?: boolean
  session_id?: string
  source?: string
  text?: string
}

export interface SessionUndoResponse {
  removed?: number
}

export interface SessionUsageResponse {
  budget_exceeded?: boolean
  budget_max_turns?: number
  budget_max_usd?: number
  cache_read?: number
  cache_write?: number
  calls?: number
  compressions?: number
  context_max?: number
  context_percent?: number
  context_used?: number
  cost_source?: string
  cost_status?: string
  cost_usd?: number
  input?: number
  last_result_subtype?: string
  model?: string
  output?: number
  total?: number
}

export interface SessionStatusResponse {
  output?: string
}

export interface SessionCompressResponse {
  after_messages?: number
  after_tokens?: number
  before_messages?: number
  before_tokens?: number
  info?: SessionInfo
  messages?: GatewayTranscriptMessage[]
  removed?: number
  summary?: {
    headline?: string
    noop?: boolean
    note?: null | string
    token_line?: string
  }
  usage?: Usage
}

export interface SessionBranchResponse {
  session_id?: string
  title?: string
}

export interface SessionCloseResponse {
  closed?: boolean
  ok?: boolean
}

export interface SessionRecoveryRuntimeEvents {
  compact_boundary_count?: number
  completed_tool_count?: number
  event_count?: number
  existing_settlement_count?: number
  interrupted_stream_count?: number
  interrupted_tool_count?: number
  interrupted_work_count?: number
  last_sequence?: number | null
  last_terminal_reason?: string
  pending_permission_count?: number
  settlement_events_written_count?: number
  warning_count?: number
  warnings?: string[]
}

export interface SessionRecoveryInfo {
  compact_boundary_count?: number
  content_replacement_count?: number
  last_message_entry_present?: boolean
  message_count?: number
  plan_status?: string
  replay_backed?: boolean
  runtime_events?: SessionRecoveryRuntimeEvents
  status?: string
  task_output_status_count?: number
  transcript_path_present?: boolean
  warning_count?: number
  warnings?: string[]
  worktree_status_count?: number
}

export interface SessionInterruptResponse {
  ok?: boolean
}

// ── Prompt / submission ──────────────────────────────────────────────

export interface PromptSubmitResponse {
  ok?: boolean
}

export interface BackgroundStartResponse {
  task_id?: string
}

export interface ClarifyRespondResponse {
  ok?: boolean
}

export interface ApprovalRespondResponse {
  approval_revision?: number
  choice?: string
  decision?: 'allow' | 'deny' | string
  ok?: boolean
  reply_kind?: string
  request_id?: string
  rule_count?: number
  scope?: string
  warning?: string
}

export interface ApprovalEventChoice {
  id?: string
  kind?: string
  label?: string
  requires_feedback?: boolean
  requiresFeedback?: boolean
  rule_count?: number
  rules?: unknown[]
  scope?: string
}

export interface ApprovalRequestPayload {
  approval_revision?: number
  allow_permanent?: boolean
  allow_session?: boolean
  choices?: ApprovalEventChoice[]
  command: string
  description: string
  operation_kind?: string
  request_id?: string
}

export interface ApprovalRetiredPayload {
  approval_revision: number
  request_id: string
}

export interface PermissionRuleRecord {
  behavior?: string
  created_at?: number | null
  policy_id?: string
  request_id?: string
  rule?: string
  scope?: string
  source?: string
}

export interface PermissionRulesResponse {
  enabled?: boolean
  revoke_supported?: boolean
  revoke_unavailable_reason?: string
  rules?: PermissionRuleRecord[]
  session_id?: string
  warning?: string
}

export interface PermissionRuleRevokeResponse {
  message?: string
  ok?: boolean
  supported?: boolean
}

export interface SudoRespondResponse {
  ok?: boolean
}

export interface SecretRespondResponse {
  ok?: boolean
}

// ── Shell / clipboard / input ────────────────────────────────────────

export interface ShellExecResponse {
  code: number
  stderr?: string
  stdout?: string
}

export interface ClipboardPasteResponse {
  attached?: boolean
  count?: number
  height?: number
  message?: string
  token_estimate?: number
  width?: number
}

export interface InputDetectDropResponse {
  height?: number
  is_image?: boolean
  matched?: boolean
  name?: string
  text?: string
  token_estimate?: number
  width?: number
}

export interface TerminalResizeResponse {
  ok?: boolean
}

// ── Image attach ─────────────────────────────────────────────────────

export interface ImageAttachResponse {
  height?: number
  name?: string
  remainder?: string
  token_estimate?: number
  width?: number
}

// ── Voice ────────────────────────────────────────────────────────────

export interface VoiceToggleResponse {
  audio_available?: boolean
  available?: boolean
  details?: string
  enabled?: boolean
  record_key?: string
  stt_available?: boolean
  tts?: boolean
}

export interface VoiceRecordResponse {
  status?: 'busy' | 'recording' | 'stopped'
  text?: string
}

// ── Tools ────────────────────────────────────────────────────────────

export interface ToolsConfigureResponse {
  action?: 'disable' | 'enable'
  changed?: string[]
  message?: string
  requested?: string[]
  reset?: boolean
  session_id?: string
  status?: 'unsupported' | string
}

// ── Model picker ─────────────────────────────────────────────────────

export interface ModelOptionProvider {
  auth_type?: string
  authenticated?: boolean
  credential_status?: string
  dependency_status?: string
  is_current?: boolean
  key_env?: string
  models?: string[]
  name: string
  provider_import?: string
  provider_import_status?: string
  provider_sdk_policy?: string
  ready?: boolean
  setup_hint?: string
  slug: string
  total_models?: number
  warning?: string
}

export interface ModelOptionsResponse {
  mcp_trust?: {
    config_digest: string
    servers: string[]
  }
  model?: string
  provider?: string
  providers?: ModelOptionProvider[]
  presets?: RaygentPresetDescriptor[]
}

export interface PresetOptionsResponse {
  presets?: RaygentPresetDescriptor[]
}

// ── MCP ──────────────────────────────────────────────────────────────

export interface ReloadMcpResponse {
  active_mcp_servers?: SessionInfo['mcp_servers']
  configured_mcp_servers?: SessionInfo['mcp_servers']
  message?: string
  scope?: 'next_session' | string
  session_id?: string
  status?: 'configuration_refreshed' | string
}

export interface ReloadEnvResponse {
  updated?: number
}

export interface ProcessStopResponse {
  killed?: number
}

export interface BrowserManageResponse {
  connected?: boolean
  messages?: string[]
  url?: string
}

export interface RollbackCheckpoint {
  checkpoint_id?: string
  created_at?: number
  hash: string
  message?: string
  sequence?: number
  status?: string
  timestamp?: string
}

export interface RollbackCheckpointStatus {
  active_count?: number
  pruned_count?: number
  store_exists?: boolean
  warning_count?: number
  warnings?: string[]
}

export interface RollbackChange {
  path?: string
  status?: string
}

export interface RollbackListResponse {
  checkpoints?: RollbackCheckpoint[]
  enabled?: boolean
  session_id?: string
  status?: RollbackCheckpointStatus
  warning?: string
}

export interface RollbackDiffResponse {
  changes?: RollbackChange[]
  checkpoint_id?: string
  delete_created?: boolean
  diff?: string
  enabled?: boolean
  found?: boolean
  hash?: string
  message?: string
  rendered?: string
  session_id?: string
  stat?: string
  warning?: string
}

export interface RollbackRestoreResponse {
  changes?: RollbackChange[]
  checkpoint_id?: string
  delete_created?: boolean
  enabled?: boolean
  error?: string
  hash?: string
  history_removed?: number
  latest?: boolean
  message?: string
  reason?: string
  restored_to?: string
  session_id?: string
  success?: boolean
  warning?: string
}

// ── Artifact browser ────────────────────────────────────────────────

export interface ArtifactEntry {
  artifact_id?: string
  bytes_total?: number
  checkpoint_id?: string
  id: string
  kind: 'checkpoint_diff' | 'task_output' | string
  label?: string
  message?: string
  sequence?: number
  status?: string
  store_kind?: string
  task_id?: string
  task_type?: string
  timestamp?: string
  tool_use_id?: string
}

export interface ArtifactListResponse {
  enabled?: boolean
  entries?: ArtifactEntry[]
  session_id?: string
  sources?: { checkpoints?: boolean; task_output?: boolean }
  truncated?: boolean
  warning?: string
  warnings?: string[]
}

export interface ArtifactOpenResponse {
  bytes_read?: number
  bytes_total?: number
  changes?: RollbackChange[]
  checkpoint_id?: string
  diff?: string
  enabled?: boolean
  entry?: ArtifactEntry
  found?: boolean
  id?: string
  kind?: 'checkpoint_diff' | 'task_output' | string
  message?: string
  mode?: 'range' | 'tail' | string
  next_offset?: number
  rendered?: string
  session_id?: string
  start_offset?: number
  stat?: string
  status?: string
  task_id?: string
  text?: string
  truncated_after?: boolean
  truncated_before?: boolean
  warning?: string
}

// ── Subagent events ──────────────────────────────────────────────────

export interface SubagentEventPayload {
  agent_type?: string
  api_calls?: number
  cost_usd?: number
  depth?: number
  duration_seconds?: number
  files_read?: string[]
  files_written?: string[]
  goal: string
  input_tokens?: number
  iteration?: number
  model?: string
  output_tail?: { is_error?: boolean; preview?: string; tool?: string }[]
  output_tokens?: number
  parent_id?: null | string
  reasoning_tokens?: number
  status?: SubagentStatus
  subagent_id?: string
  summary?: string
  task_count?: number
  task_index: number
  text?: string
  tool_count?: number
  tool_name?: string
  tool_preview?: string
  toolsets?: string[]
}

// ── Delegation control RPCs ──────────────────────────────────────────

export interface DelegationStatusResponse {
  active?: {
    agent_type?: string
    depth?: number
    durable?: boolean
    goal?: string
    model?: null | string
    parent_id?: null | string
    started_at?: number
    status?: string
    subagent_id?: string
    task_id?: string
    tool_count?: number
    toolsets?: string[]
    updated_at?: number
  }[]
  durable?: boolean
  max_concurrent_children?: number
  max_spawn_depth?: number
  pause_supported?: boolean
  paused?: boolean
  session_id?: string
}

export interface DelegationPauseResponse {
  pause_supported?: boolean
  paused?: boolean
  requested_paused?: boolean
  session_id?: string
  warning?: string
}

export interface SubagentInterruptResponse {
  found?: boolean
  status?: string
  stopped?: boolean
  subagent_id?: string
  session_id?: string
  warning?: string
}

// ── Spawn-tree snapshots ─────────────────────────────────────────────

export interface SpawnTreeListEntry {
  count: number
  finished_at?: number
  label?: string
  session_id?: string
  started_at?: number | null
  token: string
}

export interface SpawnTreeListResponse {
  entries?: SpawnTreeListEntry[]
  session_id?: string
}

export interface SpawnTreeLoadResponse {
  finished_at?: number
  label?: string
  session_id?: string
  started_at?: null | number
  subagents?: unknown[]
  token?: string
}

export type GatewayEvent =
  | {
      payload?: {
        capabilities?: string[]
        gateway?: string
        protocol?: string
        rendering?: GatewayRenderingCapabilities
        skin?: GatewaySkin
        version?: string
      }
      session_id?: string
      type: 'gateway.ready'
    }
  | { payload?: GatewaySkin; session_id?: string; type: 'skin.changed' }
  | { payload: SessionInfo; session_id?: string; type: 'session.info' }
  | { payload?: { text?: string }; session_id?: string; type: 'thinking.delta' }
  | { payload?: undefined; session_id?: string; type: 'message.start' }
  | { payload?: { kind?: string; text?: string }; session_id?: string; type: 'status.update' }
  | {
      payload?: {
        id?: string
        key?: string
        kind?: 'sticky' | 'ttl'
        level?: 'error' | 'info' | 'success' | 'warn'
        text?: string
        ttl_ms?: null | number
      }
      session_id?: string
      type: 'notification.show'
    }
  | { payload?: { key?: string }; session_id?: string; type: 'notification.clear' }
  | { payload?: { state?: 'idle' | 'listening' | 'transcribing' }; session_id?: string; type: 'voice.status' }
  | { payload?: { no_speech_limit?: boolean; text?: string }; session_id?: string; type: 'voice.transcript' }
  | { payload?: { reason?: string }; session_id?: string; type: 'dashboard.new_session_requested' }
  | { payload: { line: string }; session_id?: string; type: 'gateway.stderr' }
  | {
      payload?: { level?: 'info' | 'warn' | 'error'; message?: string }
      session_id?: string
      type: 'browser.progress'
    }
  | {
      payload?: { cwd?: string; python?: string; stderr_tail?: string }
      session_id?: string
      type: 'gateway.start_timeout'
    }
  | { payload?: { preview?: string }; session_id?: string; type: 'gateway.protocol_error' }
  | { payload?: { text?: string; verbose?: boolean }; session_id?: string; type: 'reasoning.delta' | 'reasoning.available' }
  | { payload: { name?: string; preview?: string; tool_id?: string }; session_id?: string; type: 'tool.progress' }
  | { payload: { name?: string }; session_id?: string; type: 'tool.generating' }
  | {
      payload: { args_text?: string; context?: string; name?: string; tool_id: string; todos?: unknown[] }
      session_id?: string
      type: 'tool.start'
    }
  | {
      payload: {
        duration_s?: number
        error?: string
        inline_diff?: string
        name?: string
        result_text?: string
        summary?: string
        tool_id: string
        todos?: unknown[]
      }
      session_id?: string
      type: 'tool.complete'
    }
  | {
      payload: { choices: string[] | null; question: string; request_id: string }
      session_id?: string
      type: 'clarify.request'
    }
  | {
      payload: ApprovalRequestPayload
      session_id?: string
      type: 'approval.request'
    }
  | {
      payload: ApprovalRetiredPayload
      session_id?: string
      type: 'approval.retired'
    }
  | { payload: { request_id: string }; session_id?: string; type: 'sudo.request' }
  | { payload: { env_var: string; prompt: string; request_id: string }; session_id?: string; type: 'secret.request' }
  | { payload: { task_id: string; text: string }; session_id?: string; type: 'background.complete' }
  | { payload?: { text?: string }; session_id?: string; type: 'review.summary' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.spawn_requested' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.start' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.thinking' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.tool' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.progress' }
  | { payload: SubagentEventPayload; session_id?: string; type: 'subagent.complete' }
  | { payload: Usage; session_id?: string; type: 'usage.update' }
  | { payload: { rendered?: string; text?: string }; session_id?: string; type: 'message.delta' }
  | {
      payload?: { reasoning?: string; rendered?: string; text?: string; usage?: Usage }
      session_id?: string
      type: 'message.complete'
    }
  | { payload?: { message?: string }; session_id?: string; type: 'error' }
