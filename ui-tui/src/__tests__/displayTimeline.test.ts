import { describe, expect, it } from 'vitest'

import { parseDisplayEvent, parseDisplayReplay } from '../displayTypes.js'
import {
  applyLiveDisplayEvent,
  buildDisplayChronologyState,
  hydrateDisplayReplay,
  reconcileDisplayTranscript
} from '../domain/display.js'
import {
  buildHydratedDisplayHistory,
  displayBlockMessage,
  displayCapabilitiesMessage,
  groupDisplayHistory
} from '../domain/displayTimeline.js'
import type { SessionInfo } from '../types.js'

const scope = { depth: 0, root_session_id: 'session-1', runtime_session_id: 'runtime-1' }

const queued = (sequence: number, toolUseId: string, toolName = 'Read') =>
  parseDisplayEvent(
    {
      event_id: `event-${sequence}`,
      occurred_at: sequence,
      payload: { tool_name: toolName, tool_use_id: toolUseId },
      schema_version: 1,
      scope,
      sequence,
      type: 'tool.queued'
    },
    'session-1'
  )

const settled = (sequence: number) => ({
  event_id: `event-${sequence}`,
  occurred_at: sequence,
  payload: {
    duration_ms: 20,
    error_kind: null,
    fields: [],
    mutations: [],
    result: null,
    status: 'completed',
    tool_name: 'Read',
    tool_use_id: 'tool-1',
    unavailable: []
  },
  schema_version: 1,
  scope,
  sequence,
  settlement_id: `settlement-tool-${sequence}`,
  type: 'tool.settled'
})

describe('display transcript timeline', () => {
  it('groups only consecutive semantic context tools', () => {
    let state = buildDisplayChronologyState('session-1')

    state = applyLiveDisplayEvent(state, queued(1, 'tool-1'))
    state = applyLiveDisplayEvent(state, queued(2, 'tool-2', 'Grep'))
    state = applyLiveDisplayEvent(state, queued(3, 'tool-3', 'Bash'))
    const rows = state.blocks.map(displayBlockMessage)
    const grouped = groupDisplayHistory(rows, state)

    expect(grouped).toHaveLength(2)
    expect(grouped[0]).toMatchObject({ displayBlockKeys: expect.any(Array), displayGroup: 'context' })
    expect(grouped[0]?.displayBlockKeys).toHaveLength(2)
    expect(grouped[1]).toMatchObject({ displayBlockKeys: [state.blocks[2]?.key] })
  })

  it('places settled replay blocks before the canonical message whose anchor follows them', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          {
            anchor: {
              after_sequence: 0,
              anchor_id: 'anchor-user',
              entry_id: 'entry-user',
              occurred_at: 1,
              role: 'user',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          },
          { event: settled(2), kind: 'event' },
          {
            anchor: {
              after_sequence: 2,
              anchor_id: 'anchor-assistant',
              entry_id: 'entry-assistant',
              occurred_at: 3,
              role: 'assistant',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          }
        ],
        complete: true,
        high_watermark: 2,
        record_count: 3,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    const rows = [
      { role: 'user' as const, text: 'inspect' },
      { role: 'assistant' as const, text: 'done' }
    ]

    const hydrated = hydrateDisplayReplay('session-1', replay)
    const state = reconcileDisplayTranscript(hydrated, rows)
    const timeline = buildHydratedDisplayHistory(rows, state, null)

    expect(timeline.map(item => [item.kind ?? 'message', item.role, item.text])).toEqual([
      ['message', 'user', 'inspect'],
      ['display', 'system', ''],
      ['message', 'assistant', 'done']
    ])
  })

  it('places cached live rows after the in-flight user prompt on reactivation', () => {
    const state = applyLiveDisplayEvent(buildDisplayChronologyState('session-1'), queued(1, 'tool-1'))

    const timeline = buildHydratedDisplayHistory(
      [{ role: 'assistant', text: 'previous answer' }],
      state,
      null,
      [{ role: 'user', text: 'current prompt' }]
    )

    expect(timeline.map(item => [item.kind ?? 'message', item.role, item.text])).toEqual([
      ['message', 'assistant', 'previous answer'],
      ['message', 'user', 'current prompt'],
      ['display', 'system', '']
    ])
  })

  it('places a replay-backed live tail after the in-flight user prompt', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          {
            anchor: {
              after_sequence: 0,
              anchor_id: 'anchor-assistant',
              entry_id: 'entry-assistant',
              occurred_at: 1,
              role: 'assistant',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          }
        ],
        complete: true,
        high_watermark: 0,
        record_count: 1,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    const messages = [{ role: 'assistant' as const, text: 'previous answer' }]
    const replayState = reconcileDisplayTranscript(hydrateDisplayReplay('session-1', replay), messages)
    const state = applyLiveDisplayEvent(replayState, queued(1, 'tool-1'))

    const timeline = buildHydratedDisplayHistory(
      messages,
      state,
      null,
      [{ role: 'user', text: 'current prompt' }]
    )

    expect(timeline.map(item => [item.kind ?? 'message', item.role, item.text])).toEqual([
      ['message', 'assistant', 'previous answer'],
      ['message', 'user', 'current prompt'],
      ['display', 'system', '']
    ])
  })

  it('refuses rich placement when transcript anchors mismatch', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          { event: settled(2), kind: 'event' },
          {
            anchor: {
              after_sequence: 2,
              anchor_id: 'anchor-assistant',
              entry_id: 'entry-assistant',
              occurred_at: 3,
              role: 'assistant',
              schema_version: 1,
              scope
            },
            kind: 'anchor'
          }
        ],
        complete: true,
        high_watermark: 2,
        record_count: 2,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    const rows = [{ role: 'user' as const, text: 'inspect' }]
    const state = reconcileDisplayTranscript(hydrateDisplayReplay('session-1', replay), rows)
    const timeline = buildHydratedDisplayHistory(rows, state, null)

    expect(timeline.some(item => item.kind === 'display')).toBe(false)
    expect(timeline.at(-1)).toMatchObject({ displayIssue: { code: 'anchor_mismatch' }, kind: 'display-issue' })
  })

  it('shows named unavailable capabilities only when the kernel reports a limit', () => {
    const enabled = { available: true, enabled: true, supported: true }

    const info = {
      model: 'demo',
      skills: {},
      tools: {},
      display: {
        capabilities: {
          child_streams: enabled,
          live_reasoning: enabled,
          mutation_diffs: enabled,
          reasoning_persistence: { available: true, enabled: false, reason: 'disabled', supported: true },
          result_excerpts: enabled,
          settled_replay: enabled,
          tool_previews: enabled
        },
        schema_version: 1,
        transport: 'typed_v1'
      }
    } as SessionInfo

    expect(displayCapabilitiesMessage(info)).toMatchObject({ kind: 'display-capabilities' })
    expect(
      displayCapabilitiesMessage({
        ...info,
        display: { ...info.display!, capabilities: { ...info.display!.capabilities, reasoning_persistence: enabled } }
      })
    ).toBeNull()
  })
})
