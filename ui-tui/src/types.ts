import type { DisplaySessionInfo } from './displayTypes.js'
import type { DisplayIssue } from './domain/display.js'

export interface ActiveTool {
  context?: string
  id: string
  name: string
  verboseArgs?: string
  startedAt?: number
}

export interface TodoItem {
  content: string
  id: string
  status: 'cancelled' | 'completed' | 'in_progress' | 'pending'
}

export interface ActivityItem {
  id: number
  text: string
  tone: 'error' | 'info' | 'warn'
}

export type SubagentStatus = 'completed' | 'error' | 'failed' | 'interrupted' | 'queued' | 'running' | 'timeout'

export interface SubagentProgress {
  agentType?: string
  apiCalls?: number
  costUsd?: number
  depth: number
  durationSeconds?: number
  filesRead?: string[]
  filesWritten?: string[]
  goal: string
  id: string
  index: number
  inputTokens?: number
  iteration?: number
  model?: string
  notes: string[]
  outputTail?: SubagentOutputEntry[]
  outputTokens?: number
  parentId: null | string
  reasoningTokens?: number
  startedAt?: number
  status: SubagentStatus
  summary?: string
  taskCount: number
  thinking: string[]
  toolCount: number
  tools: string[]
  toolsets?: string[]
}

export interface SubagentOutputEntry {
  isError: boolean
  preview: string
  tool: string
}

export interface SubagentNode {
  aggregate: SubagentAggregate
  children: SubagentNode[]
  item: SubagentProgress
}

export interface SubagentAggregate {
  activeCount: number
  costUsd: number
  descendantCount: number
  filesTouched: number
  hotness: number
  inputTokens: number
  maxDepthFromHere: number
  outputTokens: number
  totalDuration: number
  totalTools: number
}

export interface DelegationStatus {
  active: {
    depth?: number
    goal?: string
    model?: null | string
    parent_id?: null | string
    started_at?: number
    status?: string
    subagent_id?: string
    tool_count?: number
  }[]
  max_concurrent_children?: number
  max_spawn_depth?: number
  paused: boolean
}

export interface ApprovalReq {
  approvalRevision?: number
  // false when the backend won't honor a permanent allow (tirith warning) → hide "Always allow".
  allowPermanent?: boolean
  // false when the backend can only honor current-request approval.
  allowSession?: boolean
  choices?: ApprovalChoice[]
  command: string
  description: string
  queueDepth?: number
  requestId?: string
  sessionId?: string
}

export interface ApprovalChoice {
  id: string
  kind?: string
  label: string
  requiresFeedback?: boolean
  ruleCount?: number
  rules?: string[]
  scope?: string
}

export interface ConfirmReq {
  cancelLabel?: string
  confirmLabel?: string
  danger?: boolean
  detail?: string
  onConfirm: () => void
  title: string
}

export interface ClarifyReq {
  choices: string[] | null
  question: string
  requestId: string
}

export interface Msg {
  assistantOrdinal?: number
  displayBlockKeys?: string[]
  displayGroup?: 'context'
  displayIssue?: DisplayIssue
  info?: SessionInfo
  kind?: 'diff' | 'display' | 'display-capabilities' | 'display-issue' | 'intro' | 'panel' | 'slash' | 'trail'
  panelData?: PanelData
  role: Role
  text: string
  thinking?: string
  thinkingTokens?: number
  toolTokens?: number
  tools?: string[]
  todos?: TodoItem[]
  todoIncomplete?: boolean
  todoCollapsedByDefault?: boolean
}

export type Role = 'assistant' | 'system' | 'tool' | 'user'
export type DetailsMode = 'hidden' | 'collapsed' | 'expanded'
export type ThinkingMode = 'collapsed' | 'truncated' | 'full'

// Per-section overrides for the agent details accordion.  Resolution order
// at lookup time is: explicit `display.sections.<name>` → built-in
// SECTION_DEFAULTS → global `details_mode`.  Today the built-in defaults
// expand `thinking`/`tools` and hide `activity`; `subagents` falls through
// to the global mode.  Any explicit value still wins for that one section.
export type SectionName = 'thinking' | 'tools' | 'subagents' | 'activity'
export type SectionVisibility = Partial<Record<SectionName, DetailsMode>>

export interface McpServerStatus {
  connected: boolean
  disabled?: boolean
  status?: 'configured' | 'connecting' | 'connected' | 'disabled' | 'failed'
  name: string
  tools: number
  transport: string
  warning?: string
}

export interface SessionInfo {
  cwd?: string
  display?: DisplaySessionInfo
  fast?: boolean
  lazy?: boolean
  mcp_servers?: McpServerStatus[]
  model: string
  profile_name?: string
  reasoning_effort?: string
  release_date?: string
  runtime_profile?: {
    context?: string
    enable_bash?: boolean
    enable_goal_runtime?: boolean
    goal_runtime_install_on_create?: boolean
    permission_mode?: string
    preset?: string
    preset_capabilities?: string[]
    preset_options?: {
      acknowledgements?: Record<string, boolean>
    }
    preset_overlays?: string[]
    tools?: string
  }
  service_tier?: string
  skills: Record<string, string[]>
  system_prompt?: string
  tool_inventory?: {
    available?: boolean
    count?: null | number
    names?: string[]
    source?: string
    truncated?: boolean
    warning?: string
  }
  tools: Record<string, string[]>
  update_behind?: number | null
  update_command?: string
  usage?: Usage
  version?: string
  workspace_capabilities?: WorkspaceCapabilitiesInfo
  workspace_profile?: WorkspaceProfileInfo
}

export interface WorkspaceProfileInfo {
  config_present?: boolean
  config_relpath?: string
  errors?: string[]
  instruction_files?: string[]
  name?: string
  session_defaults?: Record<string, unknown>
  valid?: boolean
  warnings?: string[]
}

export interface WorkspaceCapabilitiesInfo {
  agents?: {
    directories?: string[]
    enabled?: boolean
    items?: WorkspaceAgentInfo[]
  }
  errors?: string[]
  skills?: {
    directories?: string[]
    enabled?: boolean
    items?: WorkspaceSkillInfo[]
  }
  valid?: boolean
  warnings?: string[]
}

export interface WorkspaceSkillInfo {
  aliases?: string[]
  allowed_tools?: string[]
  context?: string
  description?: string
  disabled_reason?: string
  display_name?: string
  model_invocable?: boolean
  name?: string
  relpath?: string
  source?: string
  user_invocable?: boolean
  when_to_use?: string
}

export interface WorkspaceAgentInfo {
  agent_type?: string
  context_policy?: string
  description?: string
  disabled_reason?: string
  disallowed_tools?: string[]
  model?: string
  permission_mode?: string
  relpath?: string
  skills?: string[]
  source?: string
  system_prompt_present?: boolean
  tools?: string[]
}

export interface Usage {
  budget_exceeded?: boolean
  budget_max_turns?: number
  budget_max_usd?: number
  calls: number
  cache_read?: number
  cache_write?: number
  compressions?: number
  context_max?: number
  context_percent?: number
  context_used?: number
  cost_source?: string
  cost_status?: string
  cost_usd?: number
  input: number
  last_result_subtype?: string
  output: number
  reasoning?: number
  total: number
}

export interface SudoReq {
  requestId: string
}

export interface SecretReq {
  envVar: string
  prompt: string
  requestId: string
}

export interface PanelData {
  sections: PanelSection[]
  title: string
}

export interface PanelSection {
  items?: string[]
  rows?: [string, string][]
  text?: string
  title?: string
}

export interface SlashCatalog {
  canon: Record<string, string>
  categories: SlashCategory[]
  pairs: [string, string][]
  skillCount: number
  sub: Record<string, string[]>
}

export interface SlashCategory {
  name: string
  pairs: [string, string][]
}
