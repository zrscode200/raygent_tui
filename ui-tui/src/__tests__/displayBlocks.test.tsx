import { PassThrough } from 'stream'

import { renderSync } from '@raygent/ink'
import React from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { applyDisplayEvent, getDisplayState, hydrateDisplayState, resetDisplayState } from '../app/displayStore.js'
import {
  activateInspection,
  resetInspectionState,
  syncInspectionRows
} from '../app/inspectionStore.js'
import { MessageLine } from '../components/messageLine.js'
import { parseDisplayEvent, parseDisplayReplay } from '../displayTypes.js'
import { inspectionBlockId } from '../domain/inspection.js'
import { stripAnsi } from '../lib/text.js'
import { DEFAULT_THEME } from '../theme.js'
import type { Msg, SessionInfo } from '../types.js'

const scope = { depth: 0, root_session_id: 'session-1', runtime_session_id: 'runtime-1', turn_id: 'turn-1' }
const instances: Array<{ cleanup: () => void; unmount: () => void }> = []

afterEach(() => {
  instances.splice(0).forEach(instance => {
    instance.unmount()
    instance.cleanup()
  })
  resetDisplayState()
  resetInspectionState()
})

const renderMessage = (msg: Msg, detailsMode: 'collapsed' | 'expanded' | 'hidden' = 'collapsed') => {
  const stdout = new PassThrough()
  const stdin = new PassThrough()
  const stderr = new PassThrough()
  let output = ''

  Object.assign(stdout, { columns: 100, isTTY: false, rows: 30 })
  Object.assign(stdin, { isTTY: false })
  Object.assign(stderr, { isTTY: false })
  stdout.on('data', chunk => {
    output += chunk.toString()
  })

  const instance = renderSync(
    React.createElement(MessageLine, {
      cols: 100,
      detailsMode,
      detailsModeCommandOverride: true,
      msg,
      t: DEFAULT_THEME
    }),
    {
      patchConsole: false,
      stderr: stderr as NodeJS.WriteStream,
      stdin: stdin as NodeJS.ReadStream,
      stdout: stdout as NodeJS.WriteStream
    }
  )

  instances.push(instance)

  return stripAnsi(output)
}

const event = (
  type: string,
  payload: Record<string, unknown>,
  sequence: number,
  eventScope: typeof scope = scope
) =>
  parseDisplayEvent(
    {
      event_id: `event-${sequence}`,
      occurred_at: sequence,
      payload,
      schema_version: 1,
      scope: eventScope,
      sequence,
      ...(type.endsWith('.settled') && { settlement_id: `settlement-${type}-${sequence}` }),
      type
    },
    'session-1'
  )

describe('typed display rows', () => {
  it('renders a settled mutation tool from typed facts and the shared diff renderer', () => {
    const settled = event(
      'tool.settled',
      {
        duration_ms: 420,
        error_kind: null,
        fields: [{ name: 'path', provenance: 'permission_effective', value: 'src/app.ts' }],
        mutations: [
          {
            added_lines: 2,
            diff: {
              original_char_count: 20,
              retained_line_count: 2,
              text: '+const next = 1\n-old',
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
        result: { original_char_count: 7, retained_line_count: 1, text: 'updated', truncated: false },
        status: 'completed',
        tool_name: 'Edit',
        tool_use_id: 'tool-1',
        unavailable: []
      },
      3
    )

    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [{ event: settled, kind: 'event' }],
        complete: true,
        high_watermark: 3,
        record_count: 1,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    hydrateDisplayState('session-1', replay)
    const block = getDisplayState().blocks[0]!

    const output = renderMessage(
      { displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' },
      'expanded'
    )

    expect(output).toContain('Edited src/app.ts · +2 -1')
    expect(output).toContain('420ms')
    expect(output).toContain('permission effective')
    expect(output).toContain('+const next = 1')
  })

  it('marks the keyboard-selected disclosure with a visible glyph', () => {
    resetDisplayState('session-1')
    applyDisplayEvent(event('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, 1))
    applyDisplayEvent(
      event(
        'tool.prepared',
        {
          fields: [{ name: 'path', provenance: 'model_intent', value: 'README.md' }],
          revision: 1,
          targets: [],
          tool_name: 'Read',
          tool_use_id: 'tool-1',
          unavailable: []
        },
        2
      )
    )
    const block = getDisplayState().blocks[0]!

    syncInspectionRows([
      { id: inspectionBlockId(block.key), kind: 'tool', messageIndex: 0 }
    ])
    activateInspection()

    const output = renderMessage({
      displayBlockKeys: [block.key],
      kind: 'display',
      role: 'system',
      text: ''
    })

    expect(output).toContain(DEFAULT_THEME.glyph.focus)
    expect(output).toContain('Prepared · Read README.md')
  })

  it('uses planned and active voice that matches each tool lifecycle stage', () => {
    resetDisplayState('session-1')
    applyDisplayEvent(event('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, 1))
    let block = getDisplayState().blocks[0]!
    expect(renderMessage({ displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' })).toContain(
      'Queued · Read'
    )

    const facts = {
      fields: [{ name: 'path', provenance: 'model_intent', value: 'README.md' }],
      revision: 1,
      targets: [],
      tool_name: 'Read',
      tool_use_id: 'tool-1',
      unavailable: []
    }

    applyDisplayEvent(event('tool.prepared', facts, 2))
    block = getDisplayState().blocks[0]!
    expect(renderMessage({ displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' })).toContain(
      'Prepared · Read README.md'
    )

    applyDisplayEvent(event('tool.running', facts, 3))
    block = getDisplayState().blocks[0]!
    expect(renderMessage({ displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' })).toContain(
      'Reading README.md'
    )
  })

  it('uses status-aware voice for every non-success tool settlement', () => {
    const statuses = [
      'aborted',
      'denied',
      'failed',
      'fallback_discarded',
      'interrupted',
      'sibling_cancelled',
      'unknown_tool',
      'validation_error'
    ]

    for (const [index, status] of statuses.entries()) {
      const settled = event(
        'tool.settled',
        {
          fields: [{ name: 'command', provenance: 'model_intent', value: 'npm test' }],
          mutations: [],
          status,
          tool_name: status === 'unknown_tool' ? 'MysteryTool' : 'Bash',
          tool_use_id: `tool-${index}`,
          unavailable: []
        },
        index + 1
      )

      const replay = parseDisplayReplay(
        {
          available: true,
          chronology: [{ event: settled, kind: 'event' }],
          complete: true,
          high_watermark: index + 1,
          record_count: 1,
          root_session_id: 'session-1',
          warnings: []
        },
        'session-1'
      )

      hydrateDisplayState('session-1', replay)
      const block = getDisplayState().blocks[0]!
      const output = renderMessage({ displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' })

      expect(output).not.toContain('Ran npm test')
      expect(output).not.toContain('Completed Mystery Tool')
      expect(output).toContain(status.replaceAll('_', ' '))
    }
  })

  it('renders one chronological context disclosure for consecutive read tools', () => {
    resetDisplayState('session-1')
    applyDisplayEvent(event('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, 1))
    applyDisplayEvent(event('tool.queued', { tool_name: 'Grep', tool_use_id: 'tool-2' }, 2))
    const keys = getDisplayState().blocks.map(block => block.key)

    const output = renderMessage(
      { displayBlockKeys: keys, displayGroup: 'context', kind: 'display', role: 'system', text: '' },
      'expanded'
    )

    expect(output).toContain('Gathering context (2)')
    expect(output).toContain('Queued · Read')
    expect(output).toContain('Queued · Search')
  })

  it('shows settled reasoning metadata without inventing replay text', () => {
    const settled = event(
      'reasoning.settled',
      {
        char_count: 140,
        origin: 'provider_reasoning_summary',
        reasoning_id: 'reasoning-1',
        status: 'completed',
        text_persisted: false
      },
      2
    )

    const replay = parseDisplayReplay(
      {
        available: true,
        chronology: [{ event: settled, kind: 'event' }],
        complete: true,
        high_watermark: 2,
        record_count: 1,
        root_session_id: 'session-1',
        warnings: []
      },
      'session-1'
    )

    hydrateDisplayState('session-1', replay)
    const block = getDisplayState().blocks[0]!

    const output = renderMessage(
      { displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' },
      'expanded'
    )

    expect(output).toContain('Thinking · completed')
    expect(output).toContain('text unavailable after restart')
  })

  it('describes empty active reasoning as pending live text rather than missing replay', () => {
    resetDisplayState('session-1')
    applyDisplayEvent(
      event(
        'reasoning.started',
        { origin: 'provider_reasoning_summary', reasoning_id: 'reasoning-1' },
        1
      )
    )
    const block = getDisplayState().blocks[0]!

    const output = renderMessage(
      { displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' },
      'expanded'
    )

    expect(output).toContain('waiting for displayable reasoning')
    expect(output).not.toContain('after restart')
  })

  it('renders only direct children in the inline transcript', () => {
    resetDisplayState('session-1')
    applyDisplayEvent(
      event(
        'child.started',
        {
          child_id: 'child-direct',
          goal: { original_char_count: 6, retained_line_count: 1, text: 'review', truncated: false },
          name: 'reviewer'
        },
        1,
        { ...scope, depth: 1 }
      )
    )
    applyDisplayEvent(
      event(
        'child.started',
        {
          child_id: 'child-deep',
          goal: { original_char_count: 5, retained_line_count: 1, text: 'audit', truncated: false },
          name: 'nested-reviewer'
        },
        2,
        { ...scope, depth: 2 }
      )
    )

    const output = renderMessage({
      displayBlockKeys: getDisplayState().blocks.map(block => block.key),
      kind: 'display',
      role: 'system',
      text: ''
    })

    expect(output).toContain('Child running · reviewer')
    expect(output).not.toContain('nested-reviewer')
  })

  it('renders child settlement, explicit stream gaps, and named capability reasons', () => {
    resetDisplayState('session-1')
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
    applyDisplayEvent(
      event(
        'child.settled',
        {
          child_id: 'child-1',
          duration_ms: 1200,
          error_kind: null,
          name: 'reviewer',
          status: 'completed',
          summary: { original_char_count: 5, retained_line_count: 1, text: 'clean', truncated: false }
        },
        2
      )
    )
    applyDisplayEvent(
      event(
        'stream.gap',
        {
          dropped_event_types: ['tool.progress'],
          from_sequence: 3,
          reason: 'subscriber_overflow',
          to_sequence: 4
        },
        4
      )
    )

    const blockOutput = renderMessage({
      displayBlockKeys: getDisplayState().blocks.map(block => block.key),
      kind: 'display',
      role: 'system',
      text: ''
    })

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
          settled_replay: { available: false, enabled: false, reason: 'store_unavailable', supported: true },
          tool_previews: enabled
        },
        schema_version: 1,
        transport: 'typed_v1'
      }
    } as SessionInfo

    const capabilityOutput = renderMessage({ info, kind: 'display-capabilities', role: 'system', text: '' }, 'expanded')

    expect(blockOutput).toContain('Child completed · reviewer')
    expect(blockOutput).toContain('1.2s')
    expect(blockOutput).toContain('Display gap · subscriber overflow · sequences 3-4')
    expect(capabilityOutput).toContain('Display details limited · 2 capabilities')
  })

  it('names failed child settlement without claiming completion', () => {
    resetDisplayState('session-1')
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
    applyDisplayEvent(
      event(
        'child.settled',
        {
          child_id: 'child-1',
          duration_ms: 1200,
          error_kind: 'execution',
          name: 'reviewer',
          status: 'failed'
        },
        2
      )
    )
    const block = getDisplayState().blocks[0]!
    const output = renderMessage({ displayBlockKeys: [block.key], kind: 'display', role: 'system', text: '' })

    expect(output).toContain('Child failed · reviewer')
    expect(output).not.toContain('Child completed')
  })
})
