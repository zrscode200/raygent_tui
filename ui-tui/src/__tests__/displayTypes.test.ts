import { describe, expect, it } from 'vitest'

import {
  DisplayProtocolError,
  parseDisplayEvent,
  parseDisplayGatewayDiagnostic,
  parseDisplayGatewayEvent,
  parseDisplayReplay,
  parseDisplaySessionInfo
} from '../displayTypes.js'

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

const wireEvent = (type: string, payload: Record<string, unknown>, sequence = 1) => ({
  event_id: `event-${sequence}`,
  occurred_at: sequence,
  payload,
  schema_version: 1,
  scope,
  sequence,
  ...(type.endsWith('.settled') && { settlement_id: `settlement-${type}-${sequence}` }),
  type
})

const toolSettled = (sequence = 1) =>
  wireEvent(
    'tool.settled',
    {
      duration_ms: 12,
      error_kind: null,
      fields: [{ name: 'path', provenance: 'permission_effective', value: 'src/app.ts' }],
      mutations: [
        {
          added_lines: 2,
          diff: {
            original_char_count: 9,
            retained_line_count: 2,
            text: '+new\n-old',
            truncated: false
          },
          operation: 'modify',
          removed_lines: 1,
          target: {
            identity: 'src/app.ts',
            kind: 'workspace_path',
            outside_workspace: false,
            workspace_relative: true
          }
        }
      ],
      result: {
        original_char_count: 4,
        retained_line_count: 1,
        text: 'done',
        truncated: false
      },
      status: 'completed',
      tool_name: 'Edit',
      tool_use_id: 'tool-1',
      unavailable: []
    },
    sequence
  )

describe('typed display wire parsing', () => {
  it('parses a closed settled tool event with prepared facts and mutations', () => {
    const parsed = parseDisplayEvent(toolSettled(), 'session-1')

    expect(parsed.type).toBe('tool.settled')
    expect(parsed.payload.tool_use_id).toBe('tool-1')
    expect(parsed.scope.root_session_id).toBe('session-1')

    if (parsed.type === 'tool.settled') {
      expect(parsed.payload.mutations[0]).toMatchObject({ added_lines: 2, operation: 'modify', removed_lines: 1 })
      expect(parsed.payload.fields[0]).toMatchObject({ provenance: 'permission_effective' })
    }
  })

  it.each([
    { ...toolSettled(), extra: 'not allowed' },
    { ...toolSettled(), schema_version: 2 },
    { ...toolSettled(), settlement_id: 'wrong-shape' },
    { ...toolSettled(), scope: { ...scope, root_session_id: 'another-session' } },
    {
      ...toolSettled(),
      payload: { ...(toolSettled().payload as Record<string, unknown>), status: 'mystery' }
    }
  ])('rejects malformed or cross-session event shapes', value => {
    expect(() => parseDisplayEvent(value, 'session-1')).toThrow(DisplayProtocolError)
  })

  it('requires the gateway envelope session to match the typed event root', () => {
    expect(
      parseDisplayGatewayEvent({
        payload: toolSettled(),
        session_id: 'session-1',
        type: 'display.event'
      })
    ).toMatchObject({ session_id: 'session-1', type: 'display.event' })

    expect(() =>
      parseDisplayGatewayEvent({ payload: toolSettled(), session_id: 'session-2', type: 'display.event' })
    ).toThrow(DisplayProtocolError)
  })

  it('accepts only fixed display diagnostic codes', () => {
    expect(
      parseDisplayGatewayDiagnostic({
        payload: { code: 'subscription_failed' },
        session_id: 'session-1',
        type: 'display.diagnostic'
      })
    ).toMatchObject({ payload: { code: 'subscription_failed' } })

    expect(() =>
      parseDisplayGatewayDiagnostic({ payload: { code: 'private traceback' }, type: 'display.diagnostic' })
    ).toThrow(DisplayProtocolError)
  })

  it('parses sparse settled replay chronology with typed transcript anchors', () => {
    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [
          { event: toolSettled(4), kind: 'event' },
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

    expect(replay.available).toBe(true)

    if (replay.available) {
      expect(replay.high_watermark).toBe(7)
      expect(replay.chronology.map(entry => entry.kind)).toEqual(['event', 'anchor'])
    }
  })

  it('rejects live-only events and invalid ordering in replay', () => {
    const liveOnly = wireEvent('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, 1)

    const replay = {
      available: true,
      chronology: [{ event: liveOnly, kind: 'event' }],
      complete: true,
      high_watermark: 1,
      record_count: 1,
      root_session_id: 'session-1',
      warnings: []
    }

    expect(() => parseDisplayReplay(replay, 'session-1')).toThrow(DisplayProtocolError)
  })

  it.each([
    [{ anchor: { after_sequence: 4, anchor_id: 'anchor-1', entry_id: 'entry-1', occurred_at: 4, role: 'user', schema_version: 1, scope }, kind: 'anchor' }, { event: toolSettled(3), kind: 'event' }],
    [{ anchor: { after_sequence: 4, anchor_id: 'anchor-1', entry_id: 'entry-1', occurred_at: 4, role: 'user', schema_version: 1, scope }, kind: 'anchor' }, { anchor: { after_sequence: 2, anchor_id: 'anchor-2', entry_id: 'entry-2', occurred_at: 5, role: 'assistant', schema_version: 1, scope }, kind: 'anchor' }]
  ])('rejects chronology that moves backward after a replay anchor', chronology => {
    expect(() =>
      parseDisplayReplay(
        {
          available: true,
          chronology,
          complete: true,
          high_watermark: 5,
          record_count: 2,
          root_session_id: 'session-1',
          warnings: []
        },
        'session-1'
      )
    ).toThrow(DisplayProtocolError)
  })

  it('preserves named capability truth and rejects flattened contradictions', () => {
    const enabled = { available: true, enabled: true, supported: true }
    const disabled = { available: true, enabled: false, reason: 'disabled', supported: true }

    const info = {
      capabilities: {
        child_streams: enabled,
        live_reasoning: enabled,
        mutation_diffs: enabled,
        reasoning_persistence: disabled,
        result_excerpts: enabled,
        settled_replay: enabled,
        tool_previews: enabled
      },
      schema_version: 1,
      transport: 'typed_v1'
    }

    expect(parseDisplaySessionInfo(info).capabilities.reasoning_persistence.reason).toBe('disabled')
    expect(() =>
      parseDisplaySessionInfo({
        ...info,
        capabilities: { ...info.capabilities, tool_previews: { ...enabled, reason: 'disabled' } }
      })
    ).toThrow(DisplayProtocolError)
  })
})
