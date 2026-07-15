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
  agent: { completed: 'Delegated', label: 'Agent', live: 'Delegating' },
  bash: { completed: 'Ran', label: 'Bash', live: 'Running' },
  browser: { completed: 'Browsed', label: 'Browser', live: 'Browsing' },
  clarify: { completed: 'Asked', label: 'Clarify', live: 'Asking' },
  createfile: { completed: 'Created', label: 'Create File', live: 'Creating' },
  delegatetask: { completed: 'Delegated', label: 'Delegate Task', live: 'Delegating' },
  deletefile: { completed: 'Deleted', label: 'Delete File', live: 'Deleting' },
  edit: { completed: 'Edited', label: 'Edit', live: 'Editing' },
  executecode: { completed: 'Ran', label: 'Execute Code', live: 'Running' },
  glob: { completed: 'Listed', label: 'Glob', live: 'Listing' },
  grep: { completed: 'Searched', label: 'Grep', live: 'Searching' },
  imagegenerate: { completed: 'Generated', label: 'Image Generation', live: 'Generating' },
  listfiles: { completed: 'Listed', label: 'List Files', live: 'Listing' },
  mcp: { completed: 'Called', label: 'MCP', live: 'Calling' },
  memory: { completed: 'Updated', label: 'Memory', live: 'Updating' },
  multiedit: { completed: 'Edited', label: 'Multi Edit', live: 'Editing' },
  patch: { completed: 'Patched', label: 'Patch', live: 'Patching' },
  read: { completed: 'Read', label: 'Read', live: 'Reading' },
  readfile: { completed: 'Read', label: 'Read File', live: 'Reading' },
  runcommand: { completed: 'Ran', label: 'Run Command', live: 'Running' },
  searchcode: { completed: 'Searched', label: 'Search Code', live: 'Searching' },
  searchfiles: { completed: 'Searched', label: 'Search Files', live: 'Searching' },
  terminal: { completed: 'Ran', label: 'Terminal', live: 'Running' },
  webextract: { completed: 'Extracted', label: 'Web Extract', live: 'Extracting' },
  websearch: { completed: 'Searched', label: 'Web Search', live: 'Searching' },
  write: { completed: 'Wrote', label: 'Write', live: 'Writing' },
  writefile: { completed: 'Wrote', label: 'Write File', live: 'Writing' }
}

const normalizeToolName = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '')

const fallbackToolVoice = (name: string): ToolVoice => {
  const label = name
    .split(/[_-]+/)
    .filter(Boolean)
    .map(part => part[0]!.toUpperCase() + part.slice(1))
    .join(' ') || name

  return { completed: `Completed ${label}`, label, live: `Running ${label}` }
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
