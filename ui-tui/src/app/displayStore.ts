import { atom } from 'nanostores'
import { useSyncExternalStore } from 'react'

import type {
  DisplayDiagnosticCode,
  DisplayEvent,
  DisplayReplayResponse
} from '../displayTypes.js'
import {
  applyLiveDisplayEvent,
  buildDisplayChronologyState,
  type DisplayBlock,
  type DisplayChronologyState,
  type DisplayTranscriptReference,
  hydrateDisplayReplay,
  reconcileDisplayTranscript,
  recordDisplayDiagnostic
} from '../domain/display.js'

const MAX_CACHED_SESSIONS = 24

export const $displayState = atom<DisplayChronologyState>(buildDisplayChronologyState())
const sessionStates = new Map<string, DisplayChronologyState>()

export const getDisplayState = () => $displayState.get()

const rememberSessionState = (state: DisplayChronologyState) => {
  if (!state.sessionId) {
    return
  }

  sessionStates.delete(state.sessionId)
  sessionStates.set(state.sessionId, state)

  while (sessionStates.size > MAX_CACHED_SESSIONS) {
    const oldest = sessionStates.keys().next().value

    if (oldest === undefined) {
      break
    }

    sessionStates.delete(oldest)
  }
}

const setActiveDisplayState = (state: DisplayChronologyState) => {
  rememberSessionState(state)
  $displayState.set(state)
}

export const resetDisplayState = (sessionId: null | string = null) => {
  rememberSessionState($displayState.get())

  if (sessionId === null) {
    sessionStates.clear()
  }

  $displayState.set(buildDisplayChronologyState(sessionId))
}

export const forgetDisplayState = (sessionId: string) => {
  sessionStates.delete(sessionId)

  if ($displayState.get().sessionId === sessionId) {
    $displayState.set(buildDisplayChronologyState())
  }
}

export const restoreDisplayState = (sessionId: string) => {
  const cached = sessionStates.get(sessionId)

  if (!cached) {
    return false
  }

  setActiveDisplayState(cached)

  return true
}

export const applyDisplayEvent = (event: DisplayEvent) => {
  const current = $displayState.get()

  if (!current.sessionId) {
    return false
  }

  const next = applyLiveDisplayEvent(current, event)

  setActiveDisplayState(next)

  return next !== current
}

export const applyInactiveDisplayEvent = (event: DisplayEvent) => {
  const sessionId = event.scope.root_session_id
  const current = sessionStates.get(sessionId)

  if (!current) {
    return false
  }

  const next = applyLiveDisplayEvent(current, event)

  rememberSessionState(next)

  return next !== current
}

export const hydrateDisplayState = (sessionId: string, replay: DisplayReplayResponse) =>
  setActiveDisplayState(hydrateDisplayReplay(sessionId, replay))

const isLiveTailBlock = (block: DisplayBlock, replayHighWatermark: number) => {
  if (block.kind === 'assistant') {
    return !block.canonicalized
  }

  if (block.lastSequence > replayHighWatermark) {
    return true
  }

  if (block.kind === 'reasoning') {
    return block.stage === 'active'
  }

  if (block.kind === 'tool') {
    return block.stage !== 'settled'
  }

  return block.kind === 'child' && block.stage !== 'settled'
}

const concreteReplaySequence = (state: DisplayChronologyState) =>
  Math.max(
    0,
    ...state.blocks.map(block => block.lastSequence),
    ...state.anchors.map(anchor => anchor.after_sequence)
  )

export const hydrateDisplayStateWithLiveCache = (
  sessionId: string,
  replay: DisplayReplayResponse
) => {
  const cached = sessionStates.get(sessionId)

  if (!cached) {
    return false
  }

  if (!replay.available) {
    setActiveDisplayState(cached)

    return true
  }

  const hydrated = hydrateDisplayReplay(sessionId, replay)
  const replayKeys = new Set(hydrated.blocks.map(block => block.key))
  const replaySequence = concreteReplaySequence(hydrated)

  const tail = cached.blocks.filter(
    block => !replayKeys.has(block.key) && isLiveTailBlock(block, replaySequence)
  )

  const eventIds = [...new Set([...hydrated.eventIds, ...cached.eventIds])]

  const issues = [
    ...hydrated.issues,
    ...cached.issues.filter(
      cachedIssue =>
        (cachedIssue.source === 'transport' ||
          (cachedIssue.sequence !== undefined && cachedIssue.sequence > replaySequence)) &&
        !hydrated.issues.some(
          issue =>
            issue.code === cachedIssue.code &&
            issue.diagnosticCode === cachedIssue.diagnosticCode &&
            issue.sequence === cachedIssue.sequence
        )
    )
  ]

  setActiveDisplayState({
    ...hydrated,
    blocks: [...hydrated.blocks, ...tail].sort(
      (left, right) => left.firstSequence - right.firstSequence || left.lastSequence - right.lastSequence
    ),
    eventIds,
    highWatermark: Math.max(replaySequence, cached.highWatermark),
    issues
  })

  return true
}

export const reconcileDisplayState = (messages: readonly DisplayTranscriptReference[]) =>
  setActiveDisplayState(reconcileDisplayTranscript($displayState.get(), messages))

const claimNextAssistant = (state: DisplayChronologyState) => {
  for (let index = 0; index < state.blocks.length; index += 1) {
    const block = state.blocks[index]

    if (block?.kind !== 'assistant' || block.canonicalized) {
      continue
    }

    const blocks = [...state.blocks]

    blocks[index] = { ...block, canonicalized: true }

    return { key: block.key, state: { ...state, blocks } }
  }

  return null
}

export const claimNextDisplayAssistant = (): string | null => {
  const claimed = claimNextAssistant($displayState.get())

  if (!claimed) {
    return null
  }

  setActiveDisplayState(claimed.state)

  return claimed.key
}

export const claimNextInactiveDisplayAssistant = (sessionId: string): string | null => {
  const cached = sessionStates.get(sessionId)
  const claimed = cached ? claimNextAssistant(cached) : null

  if (!claimed) {
    return null
  }

  rememberSessionState(claimed.state)

  return claimed.key
}

export const pushDisplayDiagnostic = (code: DisplayDiagnosticCode) => {
  const current = $displayState.get()

  if (!current.sessionId) {
    return false
  }

  setActiveDisplayState(recordDisplayDiagnostic(current, code))

  return true
}

export const pushInactiveDisplayDiagnostic = (sessionId: string, code: DisplayDiagnosticCode) => {
  const current = sessionStates.get(sessionId)

  if (!current) {
    return false
  }

  rememberSessionState(recordDisplayDiagnostic(current, code))

  return true
}

const subscribeDisplay = (callback: () => void) => $displayState.listen(() => callback())

export const useDisplaySelector = <T>(selector: (state: DisplayChronologyState) => T): T =>
  useSyncExternalStore(
    subscribeDisplay,
    () => selector($displayState.get()),
    () => selector($displayState.get())
  )
