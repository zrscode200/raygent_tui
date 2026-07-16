import type { Msg } from '../types.js'

import type { DisplayBlock, DisplayChronologyState, DisplayToolBlock } from './display.js'
import { isInlineDisplayBlock } from './displayTimeline.js'

export type InspectionRowKind = 'capabilities' | 'child' | 'context' | 'reasoning' | 'tool'

export interface InspectionRow {
  id: string
  kind: InspectionRowKind
  messageIndex: number
  parentId?: string
}

export const inspectionBlockId = (blockKey: string) => `block:${blockKey}`
export const inspectionCapabilitiesId = 'display:capabilities'
export const inspectionContextId = (blockKeys: readonly string[]) =>
  `context:${JSON.stringify(blockKeys)}`

export const toolBlockHasDetails = (block: DisplayToolBlock) =>
  Boolean(
    block.fields.length ||
      block.targets.length ||
      block.result ||
      block.unavailable.length ||
      block.mutations.length
  )

export const childBlockHasDetails = (block: Extract<DisplayBlock, { kind: 'child' }>) =>
  Boolean(block.goal || block.summary || block.errorKind)

const blockRow = (
  block: DisplayBlock,
  messageIndex: number,
  parentId?: string
): InspectionRow | null => {
  if (block.kind === 'tool' && toolBlockHasDetails(block)) {
    return { id: inspectionBlockId(block.key), kind: 'tool', messageIndex, ...(parentId && { parentId }) }
  }

  if (block.kind === 'reasoning') {
    return { id: inspectionBlockId(block.key), kind: 'reasoning', messageIndex, ...(parentId && { parentId }) }
  }

  if (block.kind === 'child' && isInlineDisplayBlock(block) && childBlockHasDetails(block)) {
    return { id: inspectionBlockId(block.key), kind: 'child', messageIndex, ...(parentId && { parentId }) }
  }

  return null
}

export const buildInspectionRows = (
  messages: readonly Msg[],
  display: DisplayChronologyState
): InspectionRow[] => {
  const blocks = new Map(display.blocks.map(block => [block.key, block]))
  const rows: InspectionRow[] = []

  messages.forEach((message, messageIndex) => {
    if (message.kind === 'display-capabilities') {
      rows.push({ id: inspectionCapabilitiesId, kind: 'capabilities', messageIndex })

      return
    }

    if (message.kind !== 'display' || !message.displayBlockKeys?.length) {
      return
    }

    if (message.displayGroup === 'context') {
      const parentId = inspectionContextId(message.displayBlockKeys)

      rows.push({ id: parentId, kind: 'context', messageIndex })
      message.displayBlockKeys.forEach(key => {
        const block = blocks.get(key)
        const row = block ? blockRow(block, messageIndex, parentId) : null

        if (row) {
          rows.push(row)
        }
      })

      return
    }

    message.displayBlockKeys.forEach(key => {
      const block = blocks.get(key)
      const row = block ? blockRow(block, messageIndex) : null

      if (row) {
        rows.push(row)
      }
    })
  })

  return rows
}
