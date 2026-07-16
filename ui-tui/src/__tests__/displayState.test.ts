import { beforeEach, describe, expect, it } from 'vitest'

import {
  applyDisplayEvent,
  applyInactiveDisplayEvent,
  forgetDisplayState,
  getDisplayState,
  hydrateDisplayState,
  pushDisplayDiagnostic,
  resetDisplayState,
  restoreDisplayState
} from '../app/displayStore.js'
import { resetTurnState } from '../app/turnStore.js'
import { type DisplayEvent, parseDisplayEvent, parseDisplayReplay } from '../displayTypes.js'
import {
  applyLiveDisplayEvent,
  buildDisplayChronologyState,
  hydrateDisplayReplay,
  reconcileDisplayTranscript
} from '../domain/display.js'

const scope = {
  agent_id: null,
  depth: 0,
  parent_agent_id: null,
  parent_tool_use_id: null,
  root_session_id: 'session-1',
  runtime_session_id: 'runtime-1',
  task_id: null,
  turn_id: 'turn-1'
}

const event = (type: string, payload: Record<string, unknown>, sequence: number, eventId = `event-${sequence}`) =>
  parseDisplayEvent(
    {
      event_id: eventId,
      occurred_at: sequence,
      payload,
      schema_version: 1,
      scope,
      sequence,
      ...(type.endsWith('.settled') && { settlement_id: `settlement-${type}-${sequence}` }),
      type
    },
    'session-1'
  )

const queued = (sequence: number) =>
  event('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, sequence)

const prepared = (sequence: number, revision: number) =>
  event(
    'tool.prepared',
    {
      fields: [{ name: 'path', provenance: 'model_intent', value: 'README.md' }],
      revision,
      targets: [
        {
          identity: 'README.md',
          kind: 'workspace_path',
          outside_workspace: false,
          workspace_relative: true
        }
      ],
      tool_name: 'Read',
      tool_use_id: 'tool-1',
      unavailable: []
    },
    sequence
  )

const running = (sequence: number, revision: number) =>
  event(
    'tool.running',
    {
      fields: [{ name: 'path', provenance: 'permission_effective', value: 'README.md' }],
      revision,
      targets: [
        {
          identity: 'README.md',
          kind: 'workspace_path',
          outside_workspace: false,
          workspace_relative: true
        }
      ],
      tool_name: 'Read',
      tool_use_id: 'tool-1',
      unavailable: []
    },
    sequence
  )

const settled = (sequence: number) =>
  event(
    'tool.settled',
    {
      duration_ms: 14,
      error_kind: null,
      fields: [{ name: 'path', provenance: 'permission_effective', value: 'README.md' }],
      mutations: [],
      result: { original_char_count: 2, retained_line_count: 1, text: 'ok', truncated: false },
      status: 'completed',
      tool_name: 'Read',
      tool_use_id: 'tool-1',
      unavailable: []
    },
    sequence
  )

const assistant = (sessionId: string, sequence: number, text: string, isFinal = false) =>
  parseDisplayEvent(
    {
      event_id: `${sessionId}-assistant-${sequence}`,
      occurred_at: sequence,
      payload: { is_final: isFinal, stream_id: 'stream-1', text },
      schema_version: 1,
      scope: {
        ...scope,
        root_session_id: sessionId,
        runtime_session_id: `runtime-${sessionId}`
      },
      sequence,
      type: 'assistant.delta'
    },
    sessionId
  )

describe('display chronology reducer', () => {
  it('revises one stable tool block through its typed lifecycle', () => {
    const events = [
      queued(1),
      prepared(2, 1),
      prepared(3, 2),
      running(4, 2),
      event(
        'tool.progress',
        {
          fields: [{ name: 'bytes', provenance: 'tool', value: 512 }],
          message: { original_char_count: 7, retained_line_count: 1, text: 'reading', truncated: false },
          tool_name: 'Read',
          tool_use_id: 'tool-1'
        },
        5
      ),
      settled(6)
    ]

    const state = events.reduce(applyLiveDisplayEvent, buildDisplayChronologyState('session-1'))

    expect(state.highWatermark).toBe(6)
    expect(state.issues).toEqual([])
    expect(state.blocks).toHaveLength(1)
    expect(state.blocks[0]).toMatchObject({
      firstSequence: 1,
      kind: 'tool',
      lastSequence: 6,
      revision: 2,
      stage: 'settled',
      status: 'completed',
      toolName: 'Read'
    })
  })

  it('rejects an unexplained jump, then accepts an explicit gap and continues', () => {
    let state = buildDisplayChronologyState('session-1')

    state = applyLiveDisplayEvent(state, queued(2))
    expect(state.highWatermark).toBe(0)
    expect(state.issues.at(-1)?.code).toBe('sequence_gap')

    state = applyLiveDisplayEvent(
      state,
      event(
        'stream.gap',
        {
          dropped_event_types: ['assistant.delta'],
          from_sequence: 1,
          reason: 'subscriber_overflow',
          to_sequence: 1
        },
        1,
        'gap-1'
      )
    )
    state = applyLiveDisplayEvent(state, queued(2))

    expect(state.highWatermark).toBe(2)
    expect(state.complete).toBe(false)
    expect(state.blocks.map(block => block.kind)).toEqual(['gap', 'tool'])
  })

  it('consumes an in-sequence lifecycle violation so later valid events are not wedged', () => {
    let state = buildDisplayChronologyState('session-1')

    state = applyLiveDisplayEvent(
      state,
      event(
        'tool.progress',
        { fields: [], message: null, tool_name: 'Read', tool_use_id: 'tool-1' },
        1
      )
    )
    state = applyLiveDisplayEvent(state, queued(2))

    expect(state.highWatermark).toBe(2)
    expect(state.blocks).toHaveLength(1)
    expect(state.issues[0]).toMatchObject({ code: 'lifecycle_violation', eventType: 'tool.progress' })
  })

  it('treats duplicate event ids as no-ops and conflicting stale sequences as issues', () => {
    let state = applyLiveDisplayEvent(buildDisplayChronologyState('session-1'), queued(1))
    const duplicate = queued(1)

    expect(applyLiveDisplayEvent(state, duplicate)).toBe(state)

    state = applyLiveDisplayEvent(
      state,
      event('tool.queued', { tool_name: 'Write', tool_use_id: 'tool-2' }, 1, 'event-conflict')
    )
    expect(state.issues.at(-1)?.code).toBe('stale_sequence')
  })

  it('rejects events from another root session without advancing chronology', () => {
    const other = {
      ...queued(1),
      scope: { ...queued(1).scope, root_session_id: 'session-2' }
    } as DisplayEvent

    const state = applyLiveDisplayEvent(buildDisplayChronologyState('session-1'), other)

    expect(state.highWatermark).toBe(0)
    expect(state.issues.at(-1)?.code).toBe('session_mismatch')
  })

  it('hydrates sparse settled replay and preserves anchor placement and high watermark', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          { event: { ...settled(4), event_id: 'replay-settled' }, kind: 'event' },
          {
            anchor: {
              after_sequence: 4,
              anchor_id: 'anchor-1',
              entry_id: 'entry-1',
              occurred_at: 5,
              role: 'assistant',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          }
        ],
        complete: true,
        high_watermark: 7,
        record_count: 2,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    const state = hydrateDisplayReplay('session-1', replay)

    expect(state.highWatermark).toBe(7)
    expect(state.complete).toBe(true)
    expect(state.anchors[0]?.entry_id).toBe('entry-1')
    expect(state.blocks[0]).toMatchObject({ kind: 'tool', replayed: true, stage: 'settled' })

    const reconciled = reconcileDisplayTranscript(state, [{ role: 'assistant' }])

    expect(reconciled.anchorPlacements).toEqual([
      {
        afterSequence: 4,
        anchorId: 'anchor-1',
        entryId: 'entry-1',
        messageIndex: 0,
        role: 'assistant'
      }
    ])
  })

  it('marks mismatched anchor order and incomplete replay as explicit gaps', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          {
            anchor: {
              after_sequence: 0,
              anchor_id: 'anchor-1',
              entry_id: 'entry-1',
              occurred_at: 1,
              role: 'assistant',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          }
        ],
        complete: false,
        high_watermark: 0,
        record_count: 1,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    const hydrated = hydrateDisplayReplay('session-1', replay)
    const reconciled = reconcileDisplayTranscript(hydrated, [{ role: 'user' }])

    expect(reconciled.complete).toBe(false)
    expect(reconciled.issues.map(item => item.code)).toEqual(['replay_incomplete', 'anchor_mismatch'])
    expect(reconciled.anchorPlacements).toEqual([])
  })

  it('represents unavailable replay explicitly without synthesizing blocks', () => {
    const state = hydrateDisplayReplay('session-1', { available: false, reason: 'not_yet_wired' })

    expect(state).toMatchObject({
      blocks: [],
      complete: false,
      replayStatus: 'unavailable',
      replayUnavailableReason: 'not_yet_wired'
    })
  })
})

describe('display store isolation', () => {
  beforeEach(() => {
    resetDisplayState()
    resetDisplayState('session-1')
    resetTurnState()
  })

  it('caches inactive events and restores their visible chronology on reactivation', () => {
    expect(applyDisplayEvent(assistant('session-1', 1, 'one'))).toBe(true)

    resetDisplayState('session-2')
    expect(applyInactiveDisplayEvent(assistant('session-1', 2, 'two', true))).toBe(true)
    expect(getDisplayState()).toMatchObject({ blocks: [], highWatermark: 0, sessionId: 'session-2' })

    resetDisplayState('session-1')
    expect(restoreDisplayState('session-1')).toBe(true)
    expect(getDisplayState()).toMatchObject({ highWatermark: 2, sessionId: 'session-1' })
    expect(getDisplayState().blocks[0]).toMatchObject({ kind: 'assistant', text: 'onetwo' })
  })

  it('does not resurrect a closed session cache during a later switch', () => {
    expect(applyDisplayEvent(assistant('session-1', 1, 'one'))).toBe(true)

    forgetDisplayState('session-1')
    expect(applyInactiveDisplayEvent(assistant('session-1', 2, 'late'))).toBe(false)
    resetDisplayState('session-2')
    resetDisplayState('session-1')

    expect(restoreDisplayState('session-1')).toBe(false)
  })

  it('keeps late child settlement independent from prompt-scoped turn reset', () => {
    expect(
      applyDisplayEvent(
        event(
          'child.started',
          {
            child_id: 'child-1',
            goal: { original_char_count: 6, retained_line_count: 1, text: 'review', truncated: false },
            name: 'reviewer'
          },
          1
        )
      )
    ).toBe(true)

    resetTurnState()

    expect(
      applyDisplayEvent(
        event(
          'child.settled',
          {
            child_id: 'child-1',
            duration_ms: 20,
            error_kind: null,
            name: 'reviewer',
            status: 'completed',
            summary: { original_char_count: 5, retained_line_count: 1, text: 'clean', truncated: false }
          },
          2
        )
      )
    ).toBe(true)

    expect(getDisplayState().blocks[0]).toMatchObject({ kind: 'child', stage: 'settled', status: 'completed' })
  })

  it('resets by destination session and records bounded transport diagnostics', () => {
    pushDisplayDiagnostic('subscription_failed')
    expect(getDisplayState().issues.at(-1)?.diagnosticCode).toBe('subscription_failed')

    resetDisplayState('session-2')
    expect(getDisplayState()).toMatchObject({ blocks: [], issues: [], sessionId: 'session-2' })
  })

  it('hydrates parsed replay through the store adapter', () => {
    hydrateDisplayState('session-1', { available: false, reason: 'disabled' })
    expect(getDisplayState()).toMatchObject({ replayStatus: 'unavailable', replayUnavailableReason: 'disabled' })
  })
})
