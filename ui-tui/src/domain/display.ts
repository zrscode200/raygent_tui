import type {
  DisplayChildSettledPayload,
  DisplayChildStartedPayload,
  DisplayDiagnosticCode,
  DisplayEvent,
  DisplayExcerpt,
  DisplayField,
  DisplayGapReason,
  DisplayMutation,
  DisplayReasoningOrigin,
  DisplayReasoningStatus,
  DisplayReplayResponse,
  DisplayReplayWarningCode,
  DisplayScope,
  DisplayTarget,
  DisplayToolErrorKind,
  DisplayToolSettledPayload,
  DisplayToolStatus,
  DisplayTranscriptAnchor,
  DisplayUnavailable
} from '../displayTypes.js'

const MAX_ISSUES = 64
const MAX_EVENT_IDS = 5000

export type DisplayIssueCode =
  | 'anchor_mismatch'
  | 'diagnostic'
  | 'lifecycle_violation'
  | 'replay_incomplete'
  | 'replay_warning'
  | 'sequence_gap'
  | 'session_mismatch'
  | 'stale_sequence'

export interface DisplayIssue {
  code: DisplayIssueCode
  diagnosticCode?: DisplayDiagnosticCode
  eventType?: DisplayEvent['type']
  replayWarningCode?: DisplayReplayWarningCode
  sequence?: number
  source: 'live' | 'replay' | 'transport'
}

export interface DisplayAnchorPlacement {
  afterSequence: number
  anchorId: string
  entryId: string
  messageIndex: number
  role: DisplayTranscriptAnchor['role']
}

interface DisplayBlockBase {
  firstSequence: number
  key: string
  lastSequence: number
  replayed: boolean
  scope: DisplayScope
}

export interface DisplayAssistantBlock extends DisplayBlockBase {
  canonicalized: boolean
  isFinal: boolean
  kind: 'assistant'
  nextIndex: null | number
  streamId: string
  text: string
}

export interface DisplayReasoningBlock extends DisplayBlockBase {
  charCount?: number
  kind: 'reasoning'
  origin: DisplayReasoningOrigin
  reasoningId: string
  stage: 'active' | 'settled'
  status?: DisplayReasoningStatus
  text: string
  textPersisted?: boolean
}

export interface DisplayToolBlock extends DisplayBlockBase {
  durationMs?: number
  errorKind?: DisplayToolErrorKind
  fields: DisplayField[]
  kind: 'tool'
  mutations: DisplayMutation[]
  progress: DisplayExcerpt[]
  result?: DisplayExcerpt
  revision: number
  stage: 'prepared' | 'queued' | 'running' | 'settled'
  status?: DisplayToolStatus
  targets: DisplayTarget[]
  toolName: string
  toolUseId: string
  unavailable: DisplayUnavailable[]
}

export interface DisplayChildBlock extends DisplayBlockBase {
  childId: string
  durationMs?: number
  errorKind?: string
  goal?: DisplayExcerpt
  kind: 'child'
  name: string
  stage: 'settled' | 'started'
  status?: DisplayChildSettledPayload['status']
  summary?: DisplayExcerpt
}

export interface DisplayGapBlock extends DisplayBlockBase {
  droppedEventTypes: string[]
  fromSequence: number
  kind: 'gap'
  reason: DisplayGapReason
  toSequence: number
}

export type DisplayBlock =
  | DisplayAssistantBlock
  | DisplayChildBlock
  | DisplayGapBlock
  | DisplayReasoningBlock
  | DisplayToolBlock

export interface DisplayChronologyState {
  anchorPlacements: DisplayAnchorPlacement[]
  anchors: DisplayTranscriptAnchor[]
  blocks: DisplayBlock[]
  complete: boolean
  eventIds: string[]
  highWatermark: number
  issues: DisplayIssue[]
  replayRecordCount: number
  replayStatus: 'available' | 'live' | 'not_loaded' | 'unavailable'
  replayUnavailableReason?: string
  sessionId: null | string
}

export const buildDisplayChronologyState = (sessionId: null | string = null): DisplayChronologyState => ({
  anchorPlacements: [],
  anchors: [],
  blocks: [],
  complete: true,
  eventIds: [],
  highWatermark: 0,
  issues: [],
  replayRecordCount: 0,
  replayStatus: sessionId ? 'not_loaded' : 'live',
  sessionId
})

const scopeKey = (scope: DisplayScope) =>
  JSON.stringify([
    scope.root_session_id,
    scope.runtime_session_id,
    scope.turn_id ?? null,
    scope.agent_id ?? null,
    scope.parent_agent_id ?? null,
    scope.parent_tool_use_id ?? null,
    scope.task_id ?? null,
    scope.depth
  ])

const lifecycleKey = (scope: DisplayScope, kind: string, identity: string) =>
  `${scopeKey(scope)}\u0000${kind}\u0000${identity}`

const issue = (state: DisplayChronologyState, next: DisplayIssue): DisplayChronologyState => ({
  ...state,
  complete: false,
  issues: [...state.issues, next].slice(-MAX_ISSUES)
})

const remember = (state: DisplayChronologyState, event: DisplayEvent): DisplayChronologyState => ({
  ...state,
  eventIds: [...state.eventIds, event.event_id].slice(-MAX_EVENT_IDS),
  highWatermark: event.sequence,
  replayStatus: state.replayStatus === 'not_loaded' ? 'live' : state.replayStatus
})

const replaceBlock = (blocks: DisplayBlock[], next: DisplayBlock): DisplayBlock[] => {
  const index = blocks.findIndex(block => block.key === next.key)

  if (index < 0) {
    return [...blocks, next]
  }

  const copy = [...blocks]

  copy[index] = next

  return copy
}

const withLifecycleViolation = (state: DisplayChronologyState, event: DisplayEvent, source: 'live' | 'replay') =>
  issue(remember(state, event), {
    code: 'lifecycle_violation',
    eventType: event.type,
    sequence: event.sequence,
    source
  })

const settledValue = <T>(value: null | T | undefined): T | undefined => value ?? undefined

const assistantBlock = (
  event: Extract<DisplayEvent, { type: 'assistant.delta' }>,
  existing: DisplayAssistantBlock | undefined,
  replayed: boolean
): DisplayAssistantBlock | null => {
  const { index, is_final: isFinal, stream_id: streamId, text } = event.payload

  if (existing?.isFinal) {
    return null
  }

  if (index !== null && index !== undefined) {
    const expected = existing?.nextIndex ?? 0

    if (index !== expected) {
      return null
    }
  }

  return {
    key: lifecycleKey(event.scope, 'assistant', streamId),
    kind: 'assistant',
    scope: event.scope,
    streamId,
    text: `${existing?.text ?? ''}${text}`,
    canonicalized: existing?.canonicalized ?? false,
    isFinal,
    nextIndex: index === null || index === undefined ? null : index + 1,
    firstSequence: existing?.firstSequence ?? event.sequence,
    lastSequence: event.sequence,
    replayed: existing?.replayed ?? replayed
  }
}

const newToolBlock = (
  event: Extract<DisplayEvent, { type: 'tool.queued' | 'tool.settled' }>,
  stage: DisplayToolBlock['stage'],
  replayed: boolean
): DisplayToolBlock => ({
  key: lifecycleKey(event.scope, 'tool', event.payload.tool_use_id),
  kind: 'tool',
  scope: event.scope,
  toolUseId: event.payload.tool_use_id,
  toolName: event.payload.tool_name,
  stage,
  revision: 0,
  fields: [],
  targets: [],
  unavailable: [],
  progress: [],
  mutations: [],
  firstSequence: event.sequence,
  lastSequence: event.sequence,
  replayed
})

const settleToolBlock = (
  existing: DisplayToolBlock,
  payload: DisplayToolSettledPayload,
  sequence: number
): DisplayToolBlock => ({
  ...existing,
  stage: 'settled',
  status: payload.status,
  durationMs: settledValue(payload.duration_ms),
  errorKind: settledValue(payload.error_kind),
  fields: payload.fields,
  result: settledValue(payload.result),
  mutations: payload.mutations,
  unavailable: payload.unavailable,
  lastSequence: sequence
})

const newChildBlock = (
  event: Extract<DisplayEvent, { type: 'child.settled' | 'child.started' }>,
  stage: DisplayChildBlock['stage'],
  replayed: boolean
): DisplayChildBlock => ({
  key: lifecycleKey(event.scope, 'child', event.payload.child_id),
  kind: 'child',
  scope: event.scope,
  childId: event.payload.child_id,
  name: event.payload.name,
  stage,
  firstSequence: event.sequence,
  lastSequence: event.sequence,
  replayed
})

const settleChildBlock = (
  existing: DisplayChildBlock,
  payload: DisplayChildSettledPayload,
  sequence: number
): DisplayChildBlock => ({
  ...existing,
  stage: 'settled',
  status: payload.status,
  durationMs: settledValue(payload.duration_ms),
  summary: settledValue(payload.summary),
  errorKind: settledValue(payload.error_kind),
  lastSequence: sequence
})

const applyLifecycle = (
  state: DisplayChronologyState,
  event: DisplayEvent,
  source: 'live' | 'replay'
): DisplayChronologyState => {
  const replayed = source === 'replay'

  switch (event.type) {
    case 'assistant.delta': {
      const key = lifecycleKey(event.scope, 'assistant', event.payload.stream_id)
      const current = state.blocks.find(block => block.key === key)
      const existing = current?.kind === 'assistant' ? current : undefined
      const next = assistantBlock(event, existing, replayed)

      return next
        ? { ...remember(state, event), blocks: replaceBlock(state.blocks, next) }
        : withLifecycleViolation(state, event, source)
    }

    case 'reasoning.started': {
      const key = lifecycleKey(event.scope, 'reasoning', event.payload.reasoning_id)

      if (state.blocks.some(block => block.key === key)) {
        return withLifecycleViolation(state, event, source)
      }

      const block: DisplayReasoningBlock = {
        key,
        kind: 'reasoning',
        scope: event.scope,
        reasoningId: event.payload.reasoning_id,
        origin: event.payload.origin,
        stage: 'active',
        text: '',
        firstSequence: event.sequence,
        lastSequence: event.sequence,
        replayed
      }

      return { ...remember(state, event), blocks: [...state.blocks, block] }
    }

    case 'reasoning.delta': {
      const key = lifecycleKey(event.scope, 'reasoning', event.payload.reasoning_id)
      const current = state.blocks.find(block => block.key === key)

      if (current?.kind !== 'reasoning' || current.stage !== 'active' || current.origin !== event.payload.origin) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, {
          ...current,
          text: `${current.text}${event.payload.text}`,
          lastSequence: event.sequence
        })
      }
    }

    case 'reasoning.settled': {
      const key = lifecycleKey(event.scope, 'reasoning', event.payload.reasoning_id)
      const current = state.blocks.find(block => block.key === key)
      const existing = current?.kind === 'reasoning' ? current : undefined

      if (
        (existing && (existing.stage !== 'active' || existing.origin !== event.payload.origin)) ||
        (!existing && source === 'live')
      ) {
        return withLifecycleViolation(state, event, source)
      }

      const block: DisplayReasoningBlock = {
        key,
        kind: 'reasoning',
        scope: event.scope,
        reasoningId: event.payload.reasoning_id,
        origin: event.payload.origin,
        stage: 'settled',
        status: event.payload.status,
        charCount: event.payload.char_count,
        textPersisted: event.payload.text_persisted,
        text: existing?.text ?? '',
        firstSequence: existing?.firstSequence ?? event.sequence,
        lastSequence: event.sequence,
        replayed: existing?.replayed ?? replayed
      }

      return { ...remember(state, event), blocks: replaceBlock(state.blocks, block) }
    }

    case 'tool.queued': {
      const key = lifecycleKey(event.scope, 'tool', event.payload.tool_use_id)

      if (state.blocks.some(block => block.key === key)) {
        return withLifecycleViolation(state, event, source)
      }

      return { ...remember(state, event), blocks: [...state.blocks, newToolBlock(event, 'queued', replayed)] }
    }

    case 'tool.prepared': {
      const key = lifecycleKey(event.scope, 'tool', event.payload.tool_use_id)
      const current = state.blocks.find(block => block.key === key)

      if (
        current?.kind !== 'tool' ||
        current.toolName !== event.payload.tool_name ||
        (current.stage !== 'queued' && current.stage !== 'prepared') ||
        event.payload.revision !== current.revision + 1
      ) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, {
          ...current,
          stage: 'prepared',
          revision: event.payload.revision,
          fields: event.payload.fields,
          targets: event.payload.targets,
          unavailable: event.payload.unavailable,
          lastSequence: event.sequence
        })
      }
    }

    case 'tool.running': {
      const key = lifecycleKey(event.scope, 'tool', event.payload.tool_use_id)
      const current = state.blocks.find(block => block.key === key)

      if (
        current?.kind !== 'tool' ||
        current.stage !== 'prepared' ||
        current.toolName !== event.payload.tool_name ||
        current.revision !== event.payload.revision
      ) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, {
          ...current,
          stage: 'running',
          fields: event.payload.fields,
          targets: event.payload.targets,
          unavailable: event.payload.unavailable,
          lastSequence: event.sequence
        })
      }
    }

    case 'tool.progress': {
      const key = lifecycleKey(event.scope, 'tool', event.payload.tool_use_id)
      const current = state.blocks.find(block => block.key === key)

      if (current?.kind !== 'tool' || current.stage !== 'running' || current.toolName !== event.payload.tool_name) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, {
          ...current,
          fields: event.payload.fields.length ? event.payload.fields : current.fields,
          progress: event.payload.message ? [...current.progress, event.payload.message].slice(-MAX_ISSUES) : current.progress,
          lastSequence: event.sequence
        })
      }
    }

    case 'tool.settled': {
      const key = lifecycleKey(event.scope, 'tool', event.payload.tool_use_id)
      const current = state.blocks.find(block => block.key === key)
      let existing = current?.kind === 'tool' ? current : undefined

      if (!existing && source === 'replay') {
        existing = newToolBlock(event, 'queued', true)
      }

      if (!existing || existing.stage === 'settled' || existing.toolName !== event.payload.tool_name) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, settleToolBlock(existing, event.payload, event.sequence))
      }
    }

    case 'child.started': {
      const key = lifecycleKey(event.scope, 'child', event.payload.child_id)

      if (state.blocks.some(block => block.key === key)) {
        return withLifecycleViolation(state, event, source)
      }

      const block = newChildBlock(event, 'started', replayed)

      block.goal = settledValue((event.payload as DisplayChildStartedPayload).goal)

      return { ...remember(state, event), blocks: [...state.blocks, block] }
    }

    case 'child.settled': {
      const key = lifecycleKey(event.scope, 'child', event.payload.child_id)
      const current = state.blocks.find(block => block.key === key)
      let existing = current?.kind === 'child' ? current : undefined

      if (!existing && source === 'replay') {
        existing = newChildBlock(event, 'started', true)
      }

      if (!existing || existing.stage !== 'started' || existing.name !== event.payload.name) {
        return withLifecycleViolation(state, event, source)
      }

      return {
        ...remember(state, event),
        blocks: replaceBlock(state.blocks, settleChildBlock(existing, event.payload, event.sequence))
      }
    }

    case 'stream.gap': {
      const block: DisplayGapBlock = {
        key: lifecycleKey(event.scope, 'gap', event.event_id),
        kind: 'gap',
        scope: event.scope,
        fromSequence: event.payload.from_sequence,
        toSequence: event.payload.to_sequence,
        reason: event.payload.reason,
        droppedEventTypes: event.payload.dropped_event_types,
        firstSequence: event.sequence,
        lastSequence: event.sequence,
        replayed
      }

      return issue(
        { ...remember(state, event), blocks: [...state.blocks, block] },
        {
          code: 'sequence_gap',
          eventType: event.type,
          sequence: event.sequence,
          source
        }
      )
    }
  }
}

export const applyLiveDisplayEvent = (
  state: DisplayChronologyState,
  event: DisplayEvent
): DisplayChronologyState => {
  if (!state.sessionId || event.scope.root_session_id !== state.sessionId) {
    return issue(state, {
      code: 'session_mismatch',
      eventType: event.type,
      sequence: event.sequence,
      source: 'live'
    })
  }

  if (state.eventIds.includes(event.event_id)) {
    return state
  }

  if (event.sequence <= state.highWatermark) {
    return issue(state, {
      code: 'stale_sequence',
      eventType: event.type,
      sequence: event.sequence,
      source: 'live'
    })
  }

  const expected = state.highWatermark + 1

  if (event.type === 'stream.gap') {
    if (
      event.payload.from_sequence !== expected ||
      event.payload.to_sequence !== event.sequence ||
      event.payload.to_sequence < event.payload.from_sequence
    ) {
      return issue(state, {
        code: 'sequence_gap',
        eventType: event.type,
        sequence: event.sequence,
        source: 'live'
      })
    }
  } else if (event.sequence !== expected) {
    return issue(state, {
      code: 'sequence_gap',
      eventType: event.type,
      sequence: event.sequence,
      source: 'live'
    })
  }

  return applyLifecycle(state, event, 'live')
}

export const hydrateDisplayReplay = (
  sessionId: string,
  replay: DisplayReplayResponse
): DisplayChronologyState => {
  if (!replay.available) {
    return {
      ...buildDisplayChronologyState(sessionId),
      complete: false,
      replayStatus: 'unavailable',
      replayUnavailableReason: replay.reason
    }
  }

  let state: DisplayChronologyState = {
    ...buildDisplayChronologyState(sessionId),
    complete: replay.complete,
    replayStatus: 'available',
    replayRecordCount: replay.record_count
  }

  for (const entry of replay.chronology) {
    if (entry.kind === 'anchor') {
      state = { ...state, anchors: [...state.anchors, entry.anchor] }
    } else {
      state = applyLifecycle(state, entry.event, 'replay')
    }
  }

  state = { ...state, highWatermark: replay.high_watermark }

  for (const warning of replay.warnings) {
    state = issue(state, {
      code: 'replay_warning',
      replayWarningCode: warning.code,
      source: 'replay'
    })
  }

  if (!replay.complete && !state.issues.some(item => item.code === 'replay_incomplete')) {
    state = issue(state, { code: 'replay_incomplete', source: 'replay' })
  }

  return state
}

export interface DisplayTranscriptReference {
  role: DisplayTranscriptAnchor['role']
}

export const reconcileDisplayTranscript = (
  state: DisplayChronologyState,
  messages: readonly DisplayTranscriptReference[]
): DisplayChronologyState => {
  if (state.replayStatus !== 'available') {
    return state
  }

  const mismatch = () =>
    issue(
      { ...state, anchorPlacements: [] },
      {
        code: 'anchor_mismatch',
        source: 'replay'
      }
    )

  if (messages.length === 0) {
    return state.anchors.length === 0 ? state : mismatch()
  }

  const start = state.anchors.length - messages.length

  if (start < 0) {
    return mismatch()
  }

  const placements: DisplayAnchorPlacement[] = []

  for (let index = 0; index < messages.length; index += 1) {
    const message = messages[index]!
    const anchor = state.anchors[start + index]

    if (!anchor || anchor.role !== message.role) {
      return mismatch()
    }

    placements.push({
      anchorId: anchor.anchor_id,
      entryId: anchor.entry_id,
      role: anchor.role,
      afterSequence: anchor.after_sequence,
      messageIndex: index
    })
  }

  return { ...state, anchorPlacements: placements }
}

export const recordDisplayDiagnostic = (
  state: DisplayChronologyState,
  diagnosticCode: DisplayDiagnosticCode
): DisplayChronologyState =>
  issue(state, {
    code: 'diagnostic',
    diagnosticCode,
    source: 'transport'
  })
