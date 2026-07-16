import { isContextGatheringTool, unavailableCapability } from '../content/voice.js'
import type { GatewayTranscriptMessage } from '../gatewayTypes.js'
import type { Msg, SessionInfo } from '../types.js'

import type { DisplayBlock, DisplayChronologyState, DisplayIssue } from './display.js'
import { toTranscriptMessages } from './messages.js'

export const isInlineDisplayBlock = (block: DisplayBlock) => block.kind !== 'child' || block.scope.depth <= 1

export const displayBlockMessage = (block: DisplayBlock): Msg => ({
  displayBlockKeys: [block.key],
  kind: 'display',
  role: 'system',
  text: ''
})

export const displayIssueMessage = (displayIssue: DisplayIssue): Msg => ({
  displayIssue,
  kind: 'display-issue',
  role: 'system',
  text: ''
})

export const displayCapabilitiesMessage = (info: null | SessionInfo): Msg | null => {
  const capabilities = info?.display?.capabilities

  if (!capabilities || !Object.values(capabilities).some(unavailableCapability)) {
    return null
  }

  return { info: info ?? undefined, kind: 'display-capabilities', role: 'system', text: '' }
}

const blockFor = (state: DisplayChronologyState, key: string) =>
  state.blocks.find(block => block.key === key)

const contextRow = (msg: Msg, state: DisplayChronologyState): boolean => {
  const keys = msg.displayBlockKeys ?? []

  return (
    msg.kind === 'display' &&
    keys.length > 0 &&
    keys.every(key => {
      const block = blockFor(state, key)

      return block?.kind === 'tool' && isContextGatheringTool(block)
    })
  )
}

export const groupDisplayHistory = (items: readonly Msg[], state: DisplayChronologyState): Msg[] => {
  const output: Msg[] = []
  let contextRun: Msg[] = []

  const flush = () => {
    if (contextRun.length < 2) {
      output.push(...contextRun)
    } else {
      output.push({
        displayBlockKeys: contextRun.flatMap(item => item.displayBlockKeys ?? []),
        displayGroup: 'context',
        kind: 'display',
        role: 'system',
        text: ''
      })
    }

    contextRun = []
  }

  for (const item of items) {
    if (contextRow(item, state)) {
      contextRun.push(item)
    } else {
      flush()
      output.push(item)
    }
  }

  flush()

  return output
}

const replayIssues = (state: DisplayChronologyState): Msg[] => {
  const hasGapBlock = state.blocks.some(block => block.kind === 'gap')

  return state.issues
    .filter(item => !(hasGapBlock && item.code === 'sequence_gap'))
    .map(displayIssueMessage)
}

export const buildHydratedDisplayHistory = (
  rows: readonly GatewayTranscriptMessage[],
  state: DisplayChronologyState,
  info: null | SessionInfo,
  liveTail: readonly Msg[] = []
): Msg[] => {
  const capabilities = displayCapabilitiesMessage(info)
  const prefix = capabilities ? [capabilities] : []
  const prose = rows.flatMap(row => toTranscriptMessages([row]))

  if (state.replayStatus !== 'available') {
    const cachedLiveBlocks = state.blocks
      .filter(isInlineDisplayBlock)
      .sort((left, right) => left.lastSequence - right.lastSequence)
      .map(displayBlockMessage)

    return groupDisplayHistory(
      [...prefix, ...prose, ...liveTail, ...cachedLiveBlocks, ...replayIssues(state)],
      state
    )
  }

  const anchorMismatch = state.issues.some(item => item.code === 'anchor_mismatch')

  if (anchorMismatch) {
    return [...prefix, ...prose, ...replayIssues(state)]
  }

  const blocks = state.blocks
    .filter(isInlineDisplayBlock)
    .sort((left, right) => left.lastSequence - right.lastSequence)

  const placements = new Map(state.anchorPlacements.map(item => [item.messageIndex, item]))
  const timeline: Msg[] = []
  let blockIndex = 0

  rows.forEach((row, messageIndex) => {
    const placement = placements.get(messageIndex)

    if (placement) {
      while (blockIndex < blocks.length && blocks[blockIndex]!.lastSequence <= placement.afterSequence) {
        timeline.push(displayBlockMessage(blocks[blockIndex]!))
        blockIndex += 1
      }
    }

    timeline.push(...toTranscriptMessages([row]))
  })

  timeline.push(...liveTail)

  while (blockIndex < blocks.length) {
    timeline.push(displayBlockMessage(blocks[blockIndex]!))
    blockIndex += 1
  }

  return groupDisplayHistory([...prefix, ...timeline, ...replayIssues(state)], state)
}
