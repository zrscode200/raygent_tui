import type { DisplayCapability, DisplayCapabilityReason } from '../displayTypes.js'
import type { DisplayToolBlock } from '../domain/display.js'

const CONTEXT_TOOLS = new Set([
  'find',
  'glob',
  'grep',
  'list',
  'list_files',
  'ls',
  'read',
  'read_file',
  'search',
  'search_files'
])

const TOOL_VOICE: Record<string, { action: string; active: string; completed: string }> = {
  bash: { action: 'Run', active: 'Running', completed: 'Ran' },
  edit: { action: 'Edit', active: 'Editing', completed: 'Edited' },
  find: { action: 'Find', active: 'Finding', completed: 'Found' },
  glob: { action: 'Search', active: 'Searching', completed: 'Searched' },
  grep: { action: 'Search', active: 'Searching', completed: 'Searched' },
  list: { action: 'List', active: 'Listing', completed: 'Listed' },
  list_files: { action: 'List', active: 'Listing', completed: 'Listed' },
  ls: { action: 'List', active: 'Listing', completed: 'Listed' },
  read: { action: 'Read', active: 'Reading', completed: 'Read' },
  read_file: { action: 'Read', active: 'Reading', completed: 'Read' },
  search: { action: 'Search', active: 'Searching', completed: 'Searched' },
  search_files: { action: 'Search', active: 'Searching', completed: 'Searched' },
  shell: { action: 'Run', active: 'Running', completed: 'Ran' },
  webfetch: { action: 'Fetch', active: 'Fetching', completed: 'Fetched' },
  web_fetch: { action: 'Fetch', active: 'Fetching', completed: 'Fetched' },
  write: { action: 'Write', active: 'Writing', completed: 'Wrote' }
}

const normalizedToolName = (name: string) => name.trim().toLowerCase().replace(/[\s.-]+/g, '_')

const humanToolName = (name: string) =>
  name
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

const targetFromFields = (block: DisplayToolBlock): string | undefined => {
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
  block.targets[0]?.identity || targetFromFields(block)

const outcomeField = (block: DisplayToolBlock): string | undefined => {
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

const statusOutcome = (block: DisplayToolBlock): string | undefined => {
  if (!block.status || block.status === 'completed') {
    return undefined
  }

  return block.status.replaceAll('_', ' ')
}

const mutationOutcome = (block: DisplayToolBlock): string | undefined => {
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
  const normalized = normalizedToolName(block.toolName)
  const voice = TOOL_VOICE[normalized]
  const target = primaryDisplayTarget(block)
  const fallbackName = humanToolName(block.toolName)
  const plannedAction = [voice?.action ?? fallbackName, target].filter(Boolean).join(' ')
  const activeSubject = target ?? (voice ? '' : fallbackName)
  const activeAction = [voice?.active ?? 'Running', activeSubject].filter(Boolean).join(' ')
  const completedAction = [voice?.completed ?? 'Completed', activeSubject].filter(Boolean).join(' ')

  const summary =
    block.stage === 'queued'
      ? `Queued · ${plannedAction}`
      : block.stage === 'prepared'
        ? `Prepared · ${plannedAction}`
        : block.stage === 'running'
          ? activeAction
          : completedAction

  const outcome = mutationOutcome(block) ?? statusOutcome(block) ?? outcomeField(block)

  return {
    duration: formatDisplayDuration(block.durationMs),
    outcome,
    summary: summary || fallbackName || 'Tool'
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

export const isContextGatheringTool = (block: DisplayToolBlock): boolean => {
  const normalized = normalizedToolName(block.toolName)

  return (
    CONTEXT_TOOLS.has(normalized) &&
    block.mutations.length === 0 &&
    (!block.status || block.status === 'completed')
  )
}

export const capabilityLabel = (name: string) => name.replaceAll('_', ' ')

export const capabilityReasonLabel = (reason: DisplayCapabilityReason | undefined) =>
  (reason ?? 'not_available').replaceAll('_', ' ')

export const unavailableCapability = (capability: DisplayCapability): boolean => !capability.enabled
