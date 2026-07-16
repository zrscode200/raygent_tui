import { beforeEach, describe, expect, it } from 'vitest'

import {
  activateInspection,
  getInspectionState,
  moveInspectionSelection,
  resetInspectionState,
  syncInspectionRows,
  toggleSelectedInspectionRow
} from '../app/inspectionStore.js'
import { parseDisplayEvent } from '../displayTypes.js'
import { applyLiveDisplayEvent, buildDisplayChronologyState } from '../domain/display.js'
import {
  buildInspectionRows,
  inspectionBlockId,
  inspectionCapabilitiesId,
  inspectionContextId
} from '../domain/inspection.js'

const scope = {
  depth: 0,
  root_session_id: 'session-1',
  runtime_session_id: 'runtime-1'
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
      type
    },
    'session-1'
  )

describe('typed transcript inspection state', () => {
  beforeEach(() => resetInspectionState())

  it('derives capability, context, and nested tool disclosures in transcript order', () => {
    let state = buildDisplayChronologyState('session-1')

    state = applyLiveDisplayEvent(
      state,
      event('tool.queued', { tool_name: 'Read', tool_use_id: 'tool-1' }, 1)
    )
    state = applyLiveDisplayEvent(
      state,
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
    state = applyLiveDisplayEvent(
      state,
      event('tool.queued', { tool_name: 'Grep', tool_use_id: 'tool-2' }, 3)
    )
    state = applyLiveDisplayEvent(
      state,
      event(
        'tool.prepared',
        {
          fields: [{ name: 'pattern', provenance: 'model_intent', value: 'Raygent' }],
          revision: 1,
          targets: [],
          tool_name: 'Grep',
          tool_use_id: 'tool-2',
          unavailable: []
        },
        4
      )
    )

    const keys = state.blocks.map(block => block.key)

    const rows = buildInspectionRows(
      [
        { kind: 'display-capabilities', role: 'system', text: '' },
        { displayBlockKeys: keys, displayGroup: 'context', kind: 'display', role: 'system', text: '' }
      ],
      state
    )

    expect(rows.map(row => row.id)).toEqual([
      inspectionCapabilitiesId,
      inspectionContextId(keys),
      inspectionBlockId(keys[0]!),
      inspectionBlockId(keys[1]!)
    ])
    expect(rows.slice(2).every(row => row.parentId === inspectionContextId(keys))).toBe(true)
  })

  it('starts at the latest row, reveals nested rows, and preserves selection across live revisions', () => {
    const parentId = 'context:latest'

    const rows = [
      { id: parentId, kind: 'context' as const, messageIndex: 3 },
      { id: 'block:tool-1', kind: 'tool' as const, messageIndex: 3, parentId },
      { id: 'block:tool-2', kind: 'tool' as const, messageIndex: 3, parentId }
    ]

    syncInspectionRows(rows)
    expect(activateInspection()).toMatchObject({ id: 'block:tool-2' })
    expect(getInspectionState()).toMatchObject({
      active: true,
      open: { [parentId]: true },
      selectedId: 'block:tool-2'
    })

    expect(moveInspectionSelection(-1)).toMatchObject({ id: 'block:tool-1' })
    toggleSelectedInspectionRow()
    expect(getInspectionState().open['block:tool-1']).toBe(true)

    syncInspectionRows(rows.map(row => ({ ...row, messageIndex: 4 })))
    expect(getInspectionState()).toMatchObject({ active: true, selectedId: 'block:tool-1' })
    expect(getInspectionState().open['block:tool-1']).toBe(true)
  })

  it('does not expose deeper child rows through keyboard inspection', () => {
    let state = buildDisplayChronologyState('session-1')

    state = applyLiveDisplayEvent(
      state,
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
    state = applyLiveDisplayEvent(
      state,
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

    const rows = buildInspectionRows(
      [{ displayBlockKeys: state.blocks.map(block => block.key), kind: 'display', role: 'system', text: '' }],
      state
    )

    expect(rows.map(row => row.id)).toEqual([inspectionBlockId(state.blocks[0]!.key)])
  })

  it('clears active selection and disclosure overrides at a session boundary', () => {
    syncInspectionRows([{ id: 'block:tool-1', kind: 'tool', messageIndex: 1 }])
    activateInspection()
    toggleSelectedInspectionRow()

    resetInspectionState()

    expect(getInspectionState()).toEqual({ active: false, open: {}, rows: [], selectedId: null })
  })
})
