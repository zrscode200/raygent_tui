import type { DisplayCapability, DisplayCapabilityReason } from '../displayTypes.js'
import type {
  DisplayChildBlock,
  DisplayGapBlock,
  DisplayIssue,
  DisplayReasoningBlock,
  DisplayToolBlock
} from '../domain/display.js'

export type OperationalStatusFact =
  | { kind: 'closing'; target: string }
  | { kind: 'failed'; next?: string; target: string }
  | { kind: 'interrupted' }
  | { kind: 'interrupting' }
  | { kind: 'queued'; target?: string }
  | { kind: 'ready' }
  | { kind: 'recovering'; target: string }
  | { kind: 'resuming'; target: string }
  | { kind: 'starting'; target: string }
  | { kind: 'waiting'; dependency: string }
  | { kind: 'working'; target: string }

export interface ToolVoice {
  action: string
  completed: string
  label: string
  live: string
}

export type OperationalNoticeFact =
  | { detail: string; kind: 'attention'; target: string }
  | { kind: 'completed'; outcome?: string; target: string }
  | { detail?: string; kind: 'failed'; next?: string; target: string }
  | { kind: 'launching'; target: string }
  | { kind: 'loading'; target: string }
  | { kind: 'unavailable'; next?: string; target: string }

const sentenceTarget = (value: string) => value.trim().replace(/\s+/g, ' ')

export const statusText = (fact: OperationalStatusFact): string => {
  switch (fact.kind) {
    case 'ready':
      return 'Ready'

    case 'starting':
      return `Starting ${sentenceTarget(fact.target)}`

    case 'working':
      return `${sentenceTarget(fact.target)} in progress`

    case 'waiting':
      return `Waiting for ${sentenceTarget(fact.dependency)}`

    case 'queued':
      return fact.target ? `Queued ${sentenceTarget(fact.target)}` : 'Queued for next turn'

    case 'resuming':
      return `Resuming ${sentenceTarget(fact.target)}`

    case 'recovering':
      return `Recovering ${sentenceTarget(fact.target)}`

    case 'closing':
      return `Closing ${sentenceTarget(fact.target)}`

    case 'interrupting':
      return 'Interrupting current turn'

    case 'interrupted':
      return 'Turn interrupted'
    case 'failed': {
      const target = sentenceTarget(fact.target)

      return fact.next ? `${target} failed · ${sentenceTarget(fact.next)}` : `${target} failed`
    }
  }
}

export const operationalText = (fact: OperationalNoticeFact): string => {
  const target = sentenceTarget(fact.target)

  switch (fact.kind) {
    case 'attention':
      return `${target} needs attention · ${sentenceTarget(fact.detail)}`

    case 'launching':
      return `Launching ${target}`

    case 'loading':
      return `Loading ${target}`

    case 'completed':
      return `${target} complete${fact.outcome ? ` · ${sentenceTarget(fact.outcome)}` : ''}`

    case 'unavailable':
      return `${target} unavailable${fact.next ? ` · ${sentenceTarget(fact.next)}` : ''}`

    case 'failed':
      return [
        `${target} failed`,
        fact.detail ? sentenceTarget(fact.detail) : '',
        fact.next ? sentenceTarget(fact.next) : ''
      ].filter(Boolean).join(' · ')
  }
}

export const VOICE_STATUS = {
  analyzingToolOutput: statusText({ kind: 'working', target: 'Tool output analysis' }),
  closingSession: statusText({ kind: 'closing', target: 'session' }),
  compressingContext: statusText({ kind: 'working', target: 'Context compression' }),
  gatewayExited: statusText({ kind: 'failed', next: 'restart to continue', target: 'Gateway' }),
  gatewayTimeout: statusText({ kind: 'failed', next: 'open /logs', target: 'Gateway startup' }),
  goalComplete: '✓ Goal complete',
  goalContinuing: '↻ Goal continuing',
  goalPaused: '⏸ Goal paused',
  interrupted: statusText({ kind: 'interrupted' }),
  interrupting: statusText({ kind: 'interrupting' }),
  interpolating: statusText({ kind: 'working', target: 'Input expansion' }),
  protocolWarning: statusText({ kind: 'failed', next: 'open /logs', target: 'Gateway protocol' }),
  queued: statusText({ kind: 'queued' }),
  ready: statusText({ kind: 'ready' }),
  recoveringSession: statusText({ kind: 'recovering', target: 'session' }),
  resumingRecentSession: statusText({ kind: 'resuming', target: 'most recent session' }),
  resumingSession: statusText({ kind: 'resuming', target: 'session' }),
  runningTurn: statusText({ kind: 'working', target: 'Turn' }),
  setupRequired: statusText({ kind: 'waiting', dependency: 'provider setup' }),
  setupRunning: statusText({ kind: 'working', target: 'Setup' }),
  startingAgent: statusText({ kind: 'starting', target: 'agent' }),
  startingGateway: statusText({ kind: 'starting', target: 'gateway' }),
  startingSession: statusText({ kind: 'starting', target: 'session' }),
  switchingSession: statusText({ kind: 'working', target: 'Session switch' }),
  waitingApproval: statusText({ kind: 'waiting', dependency: 'approval' }),
  waitingInput: statusText({ kind: 'waiting', dependency: 'input' }),
  waitingSecret: statusText({ kind: 'waiting', dependency: 'secret input' }),
  waitingSudo: statusText({ kind: 'waiting', dependency: 'sudo password' })
} as const

export const statusFromGateway = (kind: unknown, text: unknown, busy: boolean): string => {
  if (kind === 'busy') {
    return VOICE_STATUS.runningTurn
  }

  if (kind === 'idle') {
    return VOICE_STATUS.ready
  }

  if (kind === 'compressing') {
    return VOICE_STATUS.compressingContext
  }

  // Activity and legacy status values are bounded backend facts. Group 7
  // replaces this transport shape; until then they remain data rather than
  // being rephrased or inferred by the TUI.
  if ((kind === 'activity' || kind === 'status') && typeof text === 'string' && text.trim()) {
    return text.trim()
  }

  return busy ? VOICE_STATUS.runningTurn : VOICE_STATUS.ready
}

const TOOL_VOCABULARY: Record<string, ToolVoice> = {
  agent: { action: 'Delegate', completed: 'Delegated', label: 'Agent', live: 'Delegating' },
  bash: { action: 'Run', completed: 'Ran', label: 'Bash', live: 'Running' },
  browser: { action: 'Browse', completed: 'Browsed', label: 'Browser', live: 'Browsing' },
  clarify: { action: 'Ask', completed: 'Asked', label: 'Clarify', live: 'Asking' },
  createfile: { action: 'Create', completed: 'Created', label: 'Create File', live: 'Creating' },
  delegatetask: { action: 'Delegate', completed: 'Delegated', label: 'Delegate Task', live: 'Delegating' },
  deletefile: { action: 'Delete', completed: 'Deleted', label: 'Delete File', live: 'Deleting' },
  edit: { action: 'Edit', completed: 'Edited', label: 'Edit', live: 'Editing' },
  executecode: { action: 'Run', completed: 'Ran', label: 'Execute Code', live: 'Running' },
  find: { action: 'Find', completed: 'Found', label: 'Find', live: 'Finding' },
  glob: { action: 'List', completed: 'Listed', label: 'Glob', live: 'Listing' },
  grep: { action: 'Search', completed: 'Searched', label: 'Grep', live: 'Searching' },
  imagegenerate: { action: 'Generate', completed: 'Generated', label: 'Image Generation', live: 'Generating' },
  list: { action: 'List', completed: 'Listed', label: 'List', live: 'Listing' },
  listfiles: { action: 'List', completed: 'Listed', label: 'List Files', live: 'Listing' },
  ls: { action: 'List', completed: 'Listed', label: 'List', live: 'Listing' },
  mcp: { action: 'Call', completed: 'Called', label: 'MCP', live: 'Calling' },
  memory: { action: 'Update', completed: 'Updated', label: 'Memory', live: 'Updating' },
  multiedit: { action: 'Edit', completed: 'Edited', label: 'Multi Edit', live: 'Editing' },
  patch: { action: 'Patch', completed: 'Patched', label: 'Patch', live: 'Patching' },
  read: { action: 'Read', completed: 'Read', label: 'Read', live: 'Reading' },
  readfile: { action: 'Read', completed: 'Read', label: 'Read File', live: 'Reading' },
  runcommand: { action: 'Run', completed: 'Ran', label: 'Run Command', live: 'Running' },
  search: { action: 'Search', completed: 'Searched', label: 'Search', live: 'Searching' },
  searchcode: { action: 'Search', completed: 'Searched', label: 'Search Code', live: 'Searching' },
  searchfiles: { action: 'Search', completed: 'Searched', label: 'Search Files', live: 'Searching' },
  shell: { action: 'Run', completed: 'Ran', label: 'Shell', live: 'Running' },
  terminal: { action: 'Run', completed: 'Ran', label: 'Terminal', live: 'Running' },
  webextract: { action: 'Extract', completed: 'Extracted', label: 'Web Extract', live: 'Extracting' },
  webfetch: { action: 'Fetch', completed: 'Fetched', label: 'Web Fetch', live: 'Fetching' },
  websearch: { action: 'Search', completed: 'Searched', label: 'Web Search', live: 'Searching' },
  write: { action: 'Write', completed: 'Wrote', label: 'Write', live: 'Writing' },
  writefile: { action: 'Write', completed: 'Wrote', label: 'Write File', live: 'Writing' }
}

const normalizeToolName = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '')

const fallbackToolVoice = (name: string): ToolVoice => {
  const label = name
    .split(/[_-]+/)
    .filter(Boolean)
    .map(part => part[0]!.toUpperCase() + part.slice(1))
    .join(' ') || name

  return { action: label, completed: `Completed ${label}`, label, live: `Running ${label}` }
}

export const toolVoice = (name: string): ToolVoice =>
  TOOL_VOCABULARY[normalizeToolName(name)] ?? fallbackToolVoice(name)

const LIVE_TOOL_PREFIXES = new Set([...Object.values(TOOL_VOCABULARY).map(voice => voice.live), 'Running'])

export const isLiveToolText = (text: string) =>
  [...LIVE_TOOL_PREFIXES].some(prefix => text === prefix || text.startsWith(`${prefix} `))

export const liveToolText = (name: string, target = '') => {
  const voice = toolVoice(name)
  const resolved = sentenceTarget(target)

  return resolved ? `${voice.live} ${resolved}` : voice.live
}

export const completedToolText = (name: string, target = '', outcome = '') => {
  const voice = toolVoice(name)
  const subject = sentenceTarget(target)
  const result = sentenceTarget(outcome)

  return `${voice.completed}${subject ? ` ${subject}` : ''}${result ? ` · ${result}` : ''}`
}

const DISPLAY_CONTEXT_TOOLS = new Set([
  'find',
  'glob',
  'grep',
  'list',
  'listfiles',
  'ls',
  'read',
  'readfile',
  'search',
  'searchfiles'
])

const displayTargetFromFields = (block: DisplayToolBlock): string | undefined => {
  const preferred = ['path', 'file', 'command', 'query', 'pattern', 'url', 'resource']

  for (const name of preferred) {
    const field = block.fields.find(candidate => candidate.name.toLowerCase() === name)

    if (field && typeof field.value === 'string' && field.value.trim()) {
      return field.value.trim()
    }
  }

  return undefined
}

export const primaryDisplayTarget = (block: DisplayToolBlock): string | undefined =>
  block.targets[0]?.identity || displayTargetFromFields(block)

const displayOutcomeField = (block: DisplayToolBlock): string | undefined => {
  const names = ['line_count', 'lines', 'match_count', 'matches', 'exit_code', 'count']

  for (const name of names) {
    const field = block.fields.find(candidate => candidate.name.toLowerCase() === name)

    if (!field || Array.isArray(field.value)) {
      continue
    }

    const label = name === 'exit_code' ? 'exit' : name.replaceAll('_', ' ')

    return `${label} ${String(field.value)}`
  }

  return undefined
}

const displayStatusOutcome = (block: DisplayToolBlock): string | undefined => {
  if (!block.status || block.status === 'completed') {
    return undefined
  }

  return block.status.replaceAll('_', ' ')
}

const displayMutationOutcome = (block: DisplayToolBlock): string | undefined => {
  if (!block.mutations.length) {
    return undefined
  }

  const totals = block.mutations.reduce(
    (sum, mutation) => ({ added: sum.added + mutation.added_lines, removed: sum.removed + mutation.removed_lines }),
    { added: 0, removed: 0 }
  )

  return `+${totals.added} -${totals.removed}`
}

export const formatDisplayDuration = (durationMs?: number): string | undefined => {
  if (durationMs === undefined) {
    return undefined
  }

  if (durationMs < 1000) {
    return `${Math.max(0, Math.round(durationMs))}ms`
  }

  const seconds = durationMs / 1000

  return seconds < 10 ? `${seconds.toFixed(1)}s` : `${Math.round(seconds)}s`
}

export const displayToolHeadline = (block: DisplayToolBlock) => {
  const voice = toolVoice(block.toolName)
  const target = primaryDisplayTarget(block)
  const plannedAction = [voice.action, target].filter(Boolean).join(' ')
  const activeSubject = target ?? ''
  const activeAction = [voice.live, activeSubject].filter(Boolean).join(' ')
  const completedSubject = target ?? ''
  const completedAction = [voice.completed, completedSubject].filter(Boolean).join(' ')

  const summary =
    block.stage === 'queued'
      ? `Queued · ${plannedAction}`
      : block.stage === 'prepared'
        ? `Prepared · ${plannedAction}`
        : block.stage === 'running'
          ? activeAction
          : block.status === 'completed'
            ? completedAction
            : plannedAction

  const outcome =
    block.stage === 'settled' && block.status !== 'completed'
      ? displayStatusOutcome(block)
      : displayMutationOutcome(block) ?? displayOutcomeField(block)

  return {
    duration: formatDisplayDuration(block.durationMs),
    outcome,
    summary: summary || voice.label || 'Tool'
  }
}

export const displayToolStatus = (block: DisplayToolBlock) => {
  if (block.stage !== 'settled') {
    return block.stage === 'running'
      ? { glyph: '●', tone: 'active' as const }
      : block.stage === 'prepared'
        ? { glyph: '◇', tone: 'pending' as const }
        : { glyph: '○', tone: 'pending' as const }
  }

  if (block.status === 'completed') {
    return { glyph: '✓', tone: 'success' as const }
  }

  if (block.status === 'denied' || block.status === 'interrupted' || block.status === 'sibling_cancelled') {
    return { glyph: '!', tone: 'warning' as const }
  }

  return { glyph: '×', tone: 'error' as const }
}

export const isContextGatheringTool = (block: DisplayToolBlock): boolean =>
  DISPLAY_CONTEXT_TOOLS.has(normalizeToolName(block.toolName)) &&
  block.mutations.length === 0 &&
  (!block.status || block.status === 'completed')

export const displayContextHeadline = (active: boolean, count: number) =>
  `${active ? 'Gathering context' : 'Gathered context'} (${count})`

export const displayReasoningHeadline = (block: DisplayReasoningBlock) => ({
  outcome: block.stage === 'settled' ? block.status : undefined,
  summary: 'Thinking'
})

export const displayReasoningEmptyText = (
  block: DisplayReasoningBlock,
  unavailableReason?: string
) => {
  if (block.stage === 'active') {
    return 'waiting for displayable reasoning'
  }

  if (block.replayed) {
    return `text unavailable after restart${unavailableReason ? ` · ${unavailableReason.replaceAll('_', ' ')}` : ''}`
  }

  return 'no displayable reasoning text'
}

export const displayChildHeadline = (block: DisplayChildBlock) => {
  const state =
    block.stage !== 'settled'
      ? 'running'
      : block.status === 'completed'
        ? 'completed'
        : (block.status ?? 'settled').replaceAll('_', ' ')

  return `Child ${state} · ${block.name}`
}

export const displayGapHeadline = (block: DisplayGapBlock) =>
  `Display gap · ${block.reason.replaceAll('_', ' ')} · sequences ${block.fromSequence}-${block.toSequence}`

export const displayIssueText = (issue: DisplayIssue) => {
  if (issue.code === 'anchor_mismatch') {
    return 'Display history gap · transcript anchors did not match'
  }

  if (issue.code === 'replay_incomplete') {
    return 'Display history incomplete · settled replay ended early'
  }

  if (issue.code === 'replay_warning') {
    return `Display history gap · ${issue.replayWarningCode?.replaceAll('_', ' ') ?? 'replay warning'}`
  }

  if (issue.code === 'diagnostic') {
    return `Display stream unavailable · ${issue.diagnosticCode?.replaceAll('_', ' ') ?? 'transport failure'}`
  }

  if (issue.code === 'session_mismatch') {
    return 'Display event ignored · wrong session'
  }

  if (issue.code === 'stale_sequence') {
    return 'Display event ignored · stale sequence'
  }

  if (issue.code === 'lifecycle_violation') {
    return 'Display event ignored · conflicting lifecycle'
  }

  return 'Display chronology gap · missing sequence'
}

export const displayCapabilitiesHeadline = (count: number) =>
  `Display details limited · ${count} ${count === 1 ? 'capability' : 'capabilities'}`

export const capabilityLabel = (name: string) => name.replaceAll('_', ' ')

export const capabilityReasonLabel = (reason: DisplayCapabilityReason | undefined) =>
  (reason ?? 'not_available').replaceAll('_', ' ')

export const displayCapabilityState = (capability: DisplayCapability) =>
  capability.available ? 'disabled' : 'unavailable'

export const unavailableCapability = (capability: DisplayCapability): boolean => !capability.enabled

export const emptyStateText = (subject: string) => `No ${sentenceTarget(subject)}`

// Private sanitation only: old provider adapters could interleave these
// one-word status artifacts with displayable reasoning. They are never used as
// current UI copy.
export const LEGACY_REASONING_STATUS_WORDS = [
  'pondering',
  'contemplating',
  'musing',
  'cogitating',
  'ruminating',
  'deliberating',
  'mulling',
  'reflecting',
  'processing',
  'reasoning',
  'analyzing',
  'computing',
  'synthesizing',
  'formulating',
  'brainstorming'
] as const
