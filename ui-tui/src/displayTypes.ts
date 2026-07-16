export const DISPLAY_SCHEMA_VERSION = 1 as const

const MAX_IDENTITY_CHARS = 512
const MAX_SCALAR_CHARS = 512
const MAX_EXCERPT_CHARS = 65_536
const MAX_DELTA_CHARS = 4096
const MAX_COLLECTION_ITEMS = 16
const MAX_REPLAY_RECORDS = 5000
const MAX_REPLAY_WARNINGS = 32

export type DisplayProvenance =
  | 'kernel_derived'
  | 'model_intent'
  | 'permission_effective'
  | 'provider_displayable'
  | 'tool'
export type DisplayTargetKind = 'command' | 'external_path' | 'resource' | 'unknown' | 'url' | 'workspace_path'
export type DisplayMutationOperation = 'create' | 'delete' | 'modify' | 'rename'
export type DisplayUnavailableReason =
  | 'not_available'
  | 'not_provided'
  | 'not_supported'
  | 'not_yet_wired'
  | 'policy_rejected'
  | 'redacted'
  | 'sanitization_failed'
export type DisplayReasoningOrigin = 'provider_reasoning_content' | 'provider_reasoning_summary'
export type DisplayReasoningStatus = 'aborted' | 'completed' | 'failed' | 'interrupted'
export type DisplayToolStatus =
  | 'aborted'
  | 'completed'
  | 'denied'
  | 'failed'
  | 'fallback_discarded'
  | 'interrupted'
  | 'sibling_cancelled'
  | 'unknown_tool'
  | 'validation_error'
export type DisplayToolErrorKind = 'execution' | 'interrupted' | 'permission' | 'unknown_tool' | 'validation'
export type DisplayChildStatus = 'aborted' | 'completed' | 'failed' | 'interrupted'
export type DisplayGapReason =
  | 'publication_unavailable'
  | 'reserved_sequence_unused'
  | 'subscriber_overflow'
  | 'writer_overflow'
export type DisplayTranscriptRole = 'assistant' | 'system' | 'tool' | 'user'
export type DisplayCapabilityReason =
  | 'closed'
  | 'disabled'
  | 'not_yet_wired'
  | 'queue_overflow'
  | 'sequence_exhausted'
  | 'store_unavailable'
  | 'transcript_unavailable'
  | 'writer_conflict'
  | 'writer_failed'

export type DisplayScalar = boolean | number | string
export type DisplayFieldValue = DisplayScalar | DisplayScalar[]

export interface DisplayScope {
  agent_id?: null | string
  depth: number
  parent_agent_id?: null | string
  parent_tool_use_id?: null | string
  root_session_id: string
  runtime_session_id: string
  task_id?: null | string
  turn_id?: null | string
}

export interface DisplayField {
  name: string
  provenance: DisplayProvenance
  value: DisplayFieldValue
}

export interface DisplayTarget {
  identity: string
  kind: DisplayTargetKind
  outside_workspace: boolean
  workspace_relative: boolean
}

export interface DisplayExcerpt {
  original_char_count: number
  retained_line_count: number
  text: string
  truncated: boolean
}

export interface DisplayMutation {
  added_lines: number
  diff?: DisplayExcerpt | null
  operation: DisplayMutationOperation
  removed_lines: number
  target: DisplayTarget
}

export interface DisplayUnavailable {
  field?: null | string
  reason: DisplayUnavailableReason
}

export interface DisplayAssistantDeltaPayload {
  index?: null | number
  is_final: boolean
  stream_id: string
  text: string
}

export interface DisplayReasoningStartedPayload {
  origin: DisplayReasoningOrigin
  reasoning_id: string
}

export interface DisplayReasoningDeltaPayload extends DisplayReasoningStartedPayload {
  text: string
}

export interface DisplayReasoningSettledPayload extends DisplayReasoningStartedPayload {
  char_count: number
  status: DisplayReasoningStatus
  text_persisted: boolean
}

export interface DisplayToolQueuedPayload {
  tool_name: string
  tool_use_id: string
}

export interface DisplayToolPreparedPayload extends DisplayToolQueuedPayload {
  fields: DisplayField[]
  revision: number
  targets: DisplayTarget[]
  unavailable: DisplayUnavailable[]
}

export type DisplayToolRunningPayload = DisplayToolPreparedPayload

export interface DisplayToolProgressPayload extends DisplayToolQueuedPayload {
  fields: DisplayField[]
  message?: DisplayExcerpt | null
}

export interface DisplayToolSettledPayload extends DisplayToolQueuedPayload {
  duration_ms?: null | number
  error_kind?: DisplayToolErrorKind | null
  fields: DisplayField[]
  mutations: DisplayMutation[]
  result?: DisplayExcerpt | null
  status: DisplayToolStatus
  unavailable: DisplayUnavailable[]
}

export interface DisplayChildStartedPayload {
  child_id: string
  goal?: DisplayExcerpt | null
  name: string
}

export interface DisplayChildSettledPayload {
  child_id: string
  duration_ms?: null | number
  error_kind?: null | string
  name: string
  status: DisplayChildStatus
  summary?: DisplayExcerpt | null
}

export interface DisplayStreamGapPayload {
  dropped_event_types: string[]
  from_sequence: number
  reason: DisplayGapReason
  to_sequence: number
}

interface DisplayEventBase {
  event_id: string
  occurred_at: number
  schema_version: 1
  scope: DisplayScope
  sequence: number
}

interface DisplaySettledEventBase extends DisplayEventBase {
  settlement_id: string
}

export type DisplayEvent =
  | (DisplayEventBase & { payload: DisplayAssistantDeltaPayload; type: 'assistant.delta' })
  | (DisplayEventBase & { payload: DisplayReasoningStartedPayload; type: 'reasoning.started' })
  | (DisplayEventBase & { payload: DisplayReasoningDeltaPayload; type: 'reasoning.delta' })
  | (DisplaySettledEventBase & { payload: DisplayReasoningSettledPayload; type: 'reasoning.settled' })
  | (DisplayEventBase & { payload: DisplayToolQueuedPayload; type: 'tool.queued' })
  | (DisplayEventBase & { payload: DisplayToolPreparedPayload; type: 'tool.prepared' })
  | (DisplayEventBase & { payload: DisplayToolRunningPayload; type: 'tool.running' })
  | (DisplayEventBase & { payload: DisplayToolProgressPayload; type: 'tool.progress' })
  | (DisplaySettledEventBase & { payload: DisplayToolSettledPayload; type: 'tool.settled' })
  | (DisplayEventBase & { payload: DisplayChildStartedPayload; type: 'child.started' })
  | (DisplaySettledEventBase & { payload: DisplayChildSettledPayload; type: 'child.settled' })
  | (DisplayEventBase & { payload: DisplayStreamGapPayload; type: 'stream.gap' })

export type DisplaySettledEvent = Extract<DisplayEvent, { type: 'child.settled' | 'reasoning.settled' | 'tool.settled' }>
export type DisplayReplayEvent = DisplaySettledEvent | Extract<DisplayEvent, { type: 'stream.gap' }>

export interface DisplayTranscriptAnchor {
  after_sequence: number
  anchor_id: string
  entry_id: string
  occurred_at: number
  role: DisplayTranscriptRole
  schema_version: 1
  scope: DisplayScope
}

export type DisplayReplayWarningCode =
  | 'invalid_record'
  | 'malformed_record'
  | 'non_monotonic_sequence'
  | 'replay_truncated'
  | 'unknown_record'
  | 'unsupported_schema'
  | 'wrong_session'

export interface DisplayReplayWarning {
  code: DisplayReplayWarningCode
  record_index?: number
  record_type?: string
}

export type DisplayReplayChronologyEntry =
  | { anchor: DisplayTranscriptAnchor; kind: 'anchor' }
  | { event: DisplayReplayEvent; kind: 'event' }

export type DisplayReplayResponse =
  | { available: false; reason: DisplayCapabilityReason }
  | {
      available: true
      chronology: DisplayReplayChronologyEntry[]
      complete: boolean
      high_watermark: number
      record_count: number
      root_session_id: string
      warnings: DisplayReplayWarning[]
    }

export interface DisplayCapability {
  available: boolean
  enabled: boolean
  reason?: DisplayCapabilityReason
  supported: boolean
}

export interface DisplayCapabilities {
  child_streams: DisplayCapability
  live_reasoning: DisplayCapability
  mutation_diffs: DisplayCapability
  reasoning_persistence: DisplayCapability
  result_excerpts: DisplayCapability
  settled_replay: DisplayCapability
  tool_previews: DisplayCapability
}

export interface DisplaySessionInfo {
  capabilities: DisplayCapabilities
  schema_version: 1
  transport: 'typed_v1'
}

export interface GatewayDisplayEvent {
  payload: DisplayEvent
  session_id: string
  type: 'display.event'
}

export type DisplayDiagnosticCode =
  | 'consumer_callback_failed'
  | 'invalid_event'
  | 'session_close_failed'
  | 'subscribe_failed'
  | 'subscription_failed'

export interface GatewayDisplayDiagnostic {
  payload: { code: DisplayDiagnosticCode }
  session_id?: string
  type: 'display.diagnostic'
}

export class DisplayProtocolError extends Error {
  constructor() {
    super('invalid typed display payload')
    this.name = 'DisplayProtocolError'
  }
}

const PROVENANCE = ['kernel_derived', 'model_intent', 'permission_effective', 'provider_displayable', 'tool'] as const
const TARGET_KINDS = ['command', 'external_path', 'resource', 'unknown', 'url', 'workspace_path'] as const
const MUTATION_OPERATIONS = ['create', 'delete', 'modify', 'rename'] as const

const UNAVAILABLE_REASONS = [
  'not_available',
  'not_provided',
  'not_supported',
  'not_yet_wired',
  'policy_rejected',
  'redacted',
  'sanitization_failed'
] as const

const REASONING_ORIGINS = ['provider_reasoning_content', 'provider_reasoning_summary'] as const
const REASONING_STATUSES = ['aborted', 'completed', 'failed', 'interrupted'] as const

const TOOL_STATUSES = [
  'aborted',
  'completed',
  'denied',
  'failed',
  'fallback_discarded',
  'interrupted',
  'sibling_cancelled',
  'unknown_tool',
  'validation_error'
] as const

const TOOL_ERROR_KINDS = ['execution', 'interrupted', 'permission', 'unknown_tool', 'validation'] as const
const CHILD_STATUSES = ['aborted', 'completed', 'failed', 'interrupted'] as const

const GAP_REASONS = [
  'publication_unavailable',
  'reserved_sequence_unused',
  'subscriber_overflow',
  'writer_overflow'
] as const

const TRANSCRIPT_ROLES = ['assistant', 'system', 'tool', 'user'] as const

const CAPABILITY_REASONS = [
  'closed',
  'disabled',
  'not_yet_wired',
  'queue_overflow',
  'sequence_exhausted',
  'store_unavailable',
  'transcript_unavailable',
  'writer_conflict',
  'writer_failed'
] as const

const REPLAY_WARNING_CODES = [
  'invalid_record',
  'malformed_record',
  'non_monotonic_sequence',
  'replay_truncated',
  'unknown_record',
  'unsupported_schema',
  'wrong_session'
] as const

const DIAGNOSTIC_CODES = [
  'consumer_callback_failed',
  'invalid_event',
  'session_close_failed',
  'subscribe_failed',
  'subscription_failed'
] as const

type WireObject = Record<string, unknown>

const fail = (): never => {
  throw new DisplayProtocolError()
}

const objectValue = (value: unknown): WireObject => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return fail()
  }

  return value as WireObject
}

const exactKeys = (value: WireObject, required: readonly string[], optional: readonly string[] = []) => {
  const allowed = new Set([...required, ...optional])

  if (required.some(key => !(key in value)) || Object.keys(value).some(key => !allowed.has(key))) {
    fail()
  }
}

const stringValue = (value: unknown, max = MAX_IDENTITY_CHARS, allowEmpty = false): string => {
  if (typeof value !== 'string' || value.length > max || (!allowEmpty && !value.trim())) {
    return fail()
  }

  return value
}

const optionalString = (value: unknown, max = MAX_IDENTITY_CHARS): null | string | undefined =>
  value === undefined ? undefined : value === null ? null : stringValue(value, max)

const numberValue = (value: unknown, min = 0): number => {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < min) {
    return fail()
  }

  return value
}

const integerValue = (value: unknown, min = 0): number => {
  const parsed = numberValue(value, min)

  return Number.isInteger(parsed) ? parsed : fail()
}

const optionalInteger = (value: unknown, min = 0): null | number | undefined =>
  value === undefined ? undefined : value === null ? null : integerValue(value, min)

const booleanValue = (value: unknown): boolean => (typeof value === 'boolean' ? value : fail())

const enumValue = <T extends string>(value: unknown, choices: readonly T[]): T =>
  typeof value === 'string' && choices.includes(value as T) ? (value as T) : fail()

const arrayValue = <T>(value: unknown, parser: (item: unknown) => T, max = MAX_COLLECTION_ITEMS): T[] => {
  if (!Array.isArray(value) || value.length > max) {
    return fail()
  }

  return value.map(parser)
}

const optionalObject = <T>(value: unknown, parser: (item: unknown) => T): null | T | undefined =>
  value === undefined ? undefined : value === null ? null : parser(value)

const parseScope = (value: unknown): DisplayScope => {
  const raw = objectValue(value)

  exactKeys(raw, ['root_session_id', 'runtime_session_id', 'depth'], [
    'turn_id',
    'agent_id',
    'parent_agent_id',
    'parent_tool_use_id',
    'task_id'
  ])

  return {
    root_session_id: stringValue(raw.root_session_id),
    runtime_session_id: stringValue(raw.runtime_session_id),
    depth: integerValue(raw.depth),
    ...(raw.turn_id !== undefined && { turn_id: optionalString(raw.turn_id) }),
    ...(raw.agent_id !== undefined && { agent_id: optionalString(raw.agent_id) }),
    ...(raw.parent_agent_id !== undefined && { parent_agent_id: optionalString(raw.parent_agent_id) }),
    ...(raw.parent_tool_use_id !== undefined && { parent_tool_use_id: optionalString(raw.parent_tool_use_id) }),
    ...(raw.task_id !== undefined && { task_id: optionalString(raw.task_id) })
  }
}

const parseScalar = (value: unknown): DisplayScalar => {
  if (typeof value === 'string') {
    return stringValue(value, MAX_SCALAR_CHARS, true)
  }

  if (typeof value === 'number') {
    return numberValue(value, -Number.MAX_VALUE)
  }

  if (typeof value === 'boolean') {
    return value
  }

  return fail()
}

const parseField = (value: unknown): DisplayField => {
  const raw = objectValue(value)

  exactKeys(raw, ['name', 'value', 'provenance'])

  return {
    name: stringValue(raw.name, MAX_SCALAR_CHARS),
    value: Array.isArray(raw.value) ? arrayValue(raw.value, parseScalar) : parseScalar(raw.value),
    provenance: enumValue(raw.provenance, PROVENANCE)
  }
}

const parseTarget = (value: unknown): DisplayTarget => {
  const raw = objectValue(value)

  exactKeys(raw, ['kind', 'identity', 'workspace_relative', 'outside_workspace'])
  const workspaceRelative = booleanValue(raw.workspace_relative)
  const outsideWorkspace = booleanValue(raw.outside_workspace)

  if (workspaceRelative && outsideWorkspace) {
    fail()
  }

  return {
    kind: enumValue(raw.kind, TARGET_KINDS),
    identity: stringValue(raw.identity, MAX_SCALAR_CHARS),
    workspace_relative: workspaceRelative,
    outside_workspace: outsideWorkspace
  }
}

const parseExcerpt = (value: unknown): DisplayExcerpt => {
  const raw = objectValue(value)

  exactKeys(raw, ['text', 'truncated', 'original_char_count', 'retained_line_count'])
  const text = stringValue(raw.text, MAX_EXCERPT_CHARS, true)
  const truncated = booleanValue(raw.truncated)
  const originalCharCount = integerValue(raw.original_char_count)

  if (originalCharCount < text.length || (!truncated && originalCharCount !== text.length)) {
    fail()
  }

  return {
    text,
    truncated,
    original_char_count: originalCharCount,
    retained_line_count: integerValue(raw.retained_line_count)
  }
}

const parseMutation = (value: unknown): DisplayMutation => {
  const raw = objectValue(value)

  exactKeys(raw, ['target', 'operation', 'added_lines', 'removed_lines'], ['diff'])

  return {
    target: parseTarget(raw.target),
    operation: enumValue(raw.operation, MUTATION_OPERATIONS),
    added_lines: integerValue(raw.added_lines),
    removed_lines: integerValue(raw.removed_lines),
    ...(raw.diff !== undefined && { diff: optionalObject(raw.diff, parseExcerpt) })
  }
}

const parseUnavailable = (value: unknown): DisplayUnavailable => {
  const raw = objectValue(value)

  exactKeys(raw, ['reason'], ['field'])

  return {
    reason: enumValue(raw.reason, UNAVAILABLE_REASONS),
    ...(raw.field !== undefined && { field: optionalString(raw.field, MAX_SCALAR_CHARS) })
  }
}

const parseToolIdentity = (raw: WireObject): DisplayToolQueuedPayload => ({
  tool_use_id: stringValue(raw.tool_use_id),
  tool_name: stringValue(raw.tool_name, MAX_SCALAR_CHARS)
})

const parsePrepared = (value: unknown): DisplayToolPreparedPayload => {
  const raw = objectValue(value)

  exactKeys(raw, ['tool_use_id', 'tool_name', 'revision', 'fields', 'targets', 'unavailable'])

  return {
    ...parseToolIdentity(raw),
    revision: integerValue(raw.revision, 1),
    fields: arrayValue(raw.fields, parseField),
    targets: arrayValue(raw.targets, parseTarget),
    unavailable: arrayValue(raw.unavailable, parseUnavailable)
  }
}

const parsePayload = (type: DisplayEvent['type'], value: unknown): DisplayEvent['payload'] => {
  const raw = objectValue(value)

  switch (type) {
    case 'assistant.delta':
      exactKeys(raw, ['stream_id', 'text', 'is_final'], ['index'])

      return {
        stream_id: stringValue(raw.stream_id),
        text: stringValue(raw.text, MAX_DELTA_CHARS),
        is_final: booleanValue(raw.is_final),
        ...(raw.index !== undefined && { index: optionalInteger(raw.index) })
      }

    case 'reasoning.started':
      exactKeys(raw, ['reasoning_id', 'origin'])

      return {
        reasoning_id: stringValue(raw.reasoning_id),
        origin: enumValue(raw.origin, REASONING_ORIGINS)
      }

    case 'reasoning.delta':
      exactKeys(raw, ['reasoning_id', 'origin', 'text'])

      return {
        reasoning_id: stringValue(raw.reasoning_id),
        origin: enumValue(raw.origin, REASONING_ORIGINS),
        text: stringValue(raw.text, MAX_DELTA_CHARS)
      }

    case 'reasoning.settled':
      exactKeys(raw, ['reasoning_id', 'origin', 'status', 'char_count', 'text_persisted'])

      return {
        reasoning_id: stringValue(raw.reasoning_id),
        origin: enumValue(raw.origin, REASONING_ORIGINS),
        status: enumValue(raw.status, REASONING_STATUSES),
        char_count: integerValue(raw.char_count),
        text_persisted: booleanValue(raw.text_persisted)
      }

    case 'tool.queued':
      exactKeys(raw, ['tool_use_id', 'tool_name'])

      return parseToolIdentity(raw)

    case 'tool.prepared':

    case 'tool.running':
      return parsePrepared(raw)

    case 'tool.progress':
      exactKeys(raw, ['tool_use_id', 'tool_name', 'fields'], ['message'])

      return {
        ...parseToolIdentity(raw),
        fields: arrayValue(raw.fields, parseField),
        ...(raw.message !== undefined && { message: optionalObject(raw.message, parseExcerpt) })
      }

    case 'tool.settled':
      exactKeys(raw, ['tool_use_id', 'tool_name', 'status', 'fields', 'mutations', 'unavailable'], [
        'duration_ms',
        'result',
        'error_kind'
      ])

      return {
        ...parseToolIdentity(raw),
        status: enumValue(raw.status, TOOL_STATUSES),
        fields: arrayValue(raw.fields, parseField),
        mutations: arrayValue(raw.mutations, parseMutation),
        unavailable: arrayValue(raw.unavailable, parseUnavailable),
        ...(raw.duration_ms !== undefined && { duration_ms: optionalInteger(raw.duration_ms) }),
        ...(raw.result !== undefined && { result: optionalObject(raw.result, parseExcerpt) }),
        ...(raw.error_kind !== undefined && {
          error_kind:
            raw.error_kind === null ? null : enumValue(raw.error_kind, TOOL_ERROR_KINDS)
        })
      }

    case 'child.started':
      exactKeys(raw, ['child_id', 'name'], ['goal'])

      return {
        child_id: stringValue(raw.child_id),
        name: stringValue(raw.name, MAX_SCALAR_CHARS),
        ...(raw.goal !== undefined && { goal: optionalObject(raw.goal, parseExcerpt) })
      }

    case 'child.settled':
      exactKeys(raw, ['child_id', 'name', 'status'], ['duration_ms', 'summary', 'error_kind'])

      return {
        child_id: stringValue(raw.child_id),
        name: stringValue(raw.name, MAX_SCALAR_CHARS),
        status: enumValue(raw.status, CHILD_STATUSES),
        ...(raw.duration_ms !== undefined && { duration_ms: optionalInteger(raw.duration_ms) }),
        ...(raw.summary !== undefined && { summary: optionalObject(raw.summary, parseExcerpt) }),
        ...(raw.error_kind !== undefined && { error_kind: optionalString(raw.error_kind, MAX_SCALAR_CHARS) })
      }
    case 'stream.gap': {
      exactKeys(raw, ['from_sequence', 'to_sequence', 'reason', 'dropped_event_types'])
      const fromSequence = integerValue(raw.from_sequence, 1)
      const toSequence = integerValue(raw.to_sequence, fromSequence)

      return {
        from_sequence: fromSequence,
        to_sequence: toSequence,
        reason: enumValue(raw.reason, GAP_REASONS),
        dropped_event_types: arrayValue(raw.dropped_event_types, item => stringValue(item, MAX_SCALAR_CHARS))
      }
    }
  }
}

export const parseDisplayEvent = (value: unknown, expectedSessionId?: string): DisplayEvent => {
  const raw = objectValue(value)
  const type = stringValue(raw.type, MAX_SCALAR_CHARS) as DisplayEvent['type']

  const validTypes: DisplayEvent['type'][] = [
    'assistant.delta',
    'reasoning.started',
    'reasoning.delta',
    'reasoning.settled',
    'tool.queued',
    'tool.prepared',
    'tool.running',
    'tool.progress',
    'tool.settled',
    'child.started',
    'child.settled',
    'stream.gap'
  ]

  if (!validTypes.includes(type)) {
    fail()
  }

  const settled = type === 'reasoning.settled' || type === 'tool.settled' || type === 'child.settled'

  exactKeys(
    raw,
    ['schema_version', 'event_id', 'type', 'sequence', 'occurred_at', 'scope', 'payload', ...(settled ? ['settlement_id'] : [])]
  )

  if (raw.schema_version !== DISPLAY_SCHEMA_VERSION) {
    fail()
  }

  const scope = parseScope(raw.scope)

  if (expectedSessionId !== undefined && scope.root_session_id !== expectedSessionId) {
    fail()
  }

  const base = {
    schema_version: DISPLAY_SCHEMA_VERSION,
    event_id: stringValue(raw.event_id),
    type,
    sequence: integerValue(raw.sequence, 1),
    occurred_at: numberValue(raw.occurred_at),
    scope,
    payload: parsePayload(type, raw.payload)
  }

  if (!settled) {
    return base as DisplayEvent
  }

  const settlementId = stringValue(raw.settlement_id)

  if (!settlementId.startsWith('settlement-')) {
    fail()
  }

  return { ...base, settlement_id: settlementId } as DisplayEvent
}

export const parseDisplayTranscriptAnchor = (
  value: unknown,
  expectedSessionId?: string
): DisplayTranscriptAnchor => {
  const raw = objectValue(value)

  exactKeys(raw, ['schema_version', 'anchor_id', 'scope', 'entry_id', 'role', 'after_sequence', 'occurred_at'])

  if (raw.schema_version !== DISPLAY_SCHEMA_VERSION) {
    fail()
  }

  const scope = parseScope(raw.scope)

  if (expectedSessionId !== undefined && scope.root_session_id !== expectedSessionId) {
    fail()
  }

  return {
    schema_version: DISPLAY_SCHEMA_VERSION,
    anchor_id: stringValue(raw.anchor_id),
    scope,
    entry_id: stringValue(raw.entry_id),
    role: enumValue(raw.role, TRANSCRIPT_ROLES),
    after_sequence: integerValue(raw.after_sequence),
    occurred_at: numberValue(raw.occurred_at)
  }
}

export const parseDisplayReplay = (value: unknown, expectedSessionId: string): DisplayReplayResponse => {
  const raw = objectValue(value)

  if (raw.available === false) {
    exactKeys(raw, ['available', 'reason'])

    return { available: false, reason: enumValue(raw.reason, CAPABILITY_REASONS) }
  }

  exactKeys(raw, [
    'available',
    'root_session_id',
    'chronology',
    'complete',
    'warnings',
    'high_watermark',
    'record_count'
  ])

  if (raw.available !== true) {
    fail()
  }

  const rootSessionId = stringValue(raw.root_session_id)

  if (rootSessionId !== expectedSessionId) {
    fail()
  }

  const highWatermark = integerValue(raw.high_watermark)
  let previousSequence = 0

  const chronology = arrayValue(
    raw.chronology,
    item => {
      const entry = objectValue(item)
      const kind = enumValue(entry.kind, ['anchor', 'event'] as const)

      if (kind === 'anchor') {
        exactKeys(entry, ['kind', 'anchor'])
        const anchor = parseDisplayTranscriptAnchor(entry.anchor, expectedSessionId)

        if (anchor.after_sequence < previousSequence || anchor.after_sequence > highWatermark) {
          fail()
        }

        previousSequence = anchor.after_sequence

        return { kind, anchor } as DisplayReplayChronologyEntry
      }

      exactKeys(entry, ['kind', 'event'])
      const event = parseDisplayEvent(entry.event, expectedSessionId)

      if (
        (event.type !== 'reasoning.settled' &&
          event.type !== 'tool.settled' &&
          event.type !== 'child.settled' &&
          event.type !== 'stream.gap') ||
        event.sequence <= previousSequence ||
        event.sequence > highWatermark
      ) {
        fail()
      }

      previousSequence = event.sequence

      return { kind, event } as DisplayReplayChronologyEntry
    },
    MAX_REPLAY_RECORDS
  )

  const warnings = arrayValue(
    raw.warnings,
    item => {
      const warning = objectValue(item)

      exactKeys(warning, ['code'], ['record_index', 'record_type'])

      return {
        code: enumValue(warning.code, REPLAY_WARNING_CODES),
        ...(warning.record_index !== undefined && { record_index: integerValue(warning.record_index, 1) }),
        ...(warning.record_type !== undefined && {
          record_type: stringValue(warning.record_type, MAX_SCALAR_CHARS)
        })
      }
    },
    MAX_REPLAY_WARNINGS
  )

  const complete = booleanValue(raw.complete)
  const recordCount = integerValue(raw.record_count)

  if ((complete && warnings.length > 0) || recordCount < chronology.length) {
    fail()
  }

  return {
    available: true,
    root_session_id: rootSessionId,
    chronology,
    complete,
    warnings,
    high_watermark: highWatermark,
    record_count: recordCount
  }
}

const parseCapability = (value: unknown): DisplayCapability => {
  const raw = objectValue(value)

  exactKeys(raw, ['supported', 'available', 'enabled'], ['reason'])
  const supported = booleanValue(raw.supported)
  const available = booleanValue(raw.available)
  const enabled = booleanValue(raw.enabled)
  const reason = raw.reason === undefined ? undefined : enumValue(raw.reason, CAPABILITY_REASONS)

  if ((enabled && (!supported || !available || reason !== undefined)) || (!enabled && reason === undefined)) {
    fail()
  }

  return { supported, available, enabled, ...(reason !== undefined && { reason }) }
}

export const parseDisplaySessionInfo = (value: unknown): DisplaySessionInfo => {
  const raw = objectValue(value)

  exactKeys(raw, ['schema_version', 'transport', 'capabilities'])

  if (raw.schema_version !== DISPLAY_SCHEMA_VERSION || raw.transport !== 'typed_v1') {
    fail()
  }

  const capabilities = objectValue(raw.capabilities)

  exactKeys(capabilities, [
    'tool_previews',
    'result_excerpts',
    'mutation_diffs',
    'child_streams',
    'live_reasoning',
    'reasoning_persistence',
    'settled_replay'
  ])

  return {
    schema_version: DISPLAY_SCHEMA_VERSION,
    transport: 'typed_v1',
    capabilities: {
      tool_previews: parseCapability(capabilities.tool_previews),
      result_excerpts: parseCapability(capabilities.result_excerpts),
      mutation_diffs: parseCapability(capabilities.mutation_diffs),
      child_streams: parseCapability(capabilities.child_streams),
      live_reasoning: parseCapability(capabilities.live_reasoning),
      reasoning_persistence: parseCapability(capabilities.reasoning_persistence),
      settled_replay: parseCapability(capabilities.settled_replay)
    }
  }
}

export const parseDisplayGatewayEvent = (value: unknown): GatewayDisplayEvent => {
  const raw = objectValue(value)

  exactKeys(raw, ['type', 'payload', 'session_id'])

  if (raw.type !== 'display.event') {
    fail()
  }

  const sessionId = stringValue(raw.session_id)

  return {
    type: 'display.event',
    session_id: sessionId,
    payload: parseDisplayEvent(raw.payload, sessionId)
  }
}

export const parseDisplayGatewayDiagnostic = (value: unknown): GatewayDisplayDiagnostic => {
  const raw = objectValue(value)

  exactKeys(raw, ['type', 'payload'], ['session_id'])

  if (raw.type !== 'display.diagnostic') {
    fail()
  }

  const payload = objectValue(raw.payload)

  exactKeys(payload, ['code'])

  return {
    type: 'display.diagnostic',
    payload: { code: enumValue(payload.code, DIAGNOSTIC_CODES) },
    ...(raw.session_id !== undefined && { session_id: stringValue(raw.session_id) })
  }
}

export const safeDisplaySessionId = (value: unknown): string | undefined => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return undefined
  }

  const sessionId = (value as WireObject).session_id

  return typeof sessionId === 'string' && sessionId.trim() && sessionId.length <= MAX_IDENTITY_CHARS
    ? sessionId
    : undefined
}
