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

export const reconcileDisplayState = (messages: readonly DisplayTranscriptReference[]) =>
  setActiveDisplayState(reconcileDisplayTranscript($displayState.get(), messages))

export const claimLatestDisplayAssistant = (): string | null => {
  const state = $displayState.get()

  for (let index = state.blocks.length - 1; index >= 0; index -= 1) {
    const block = state.blocks[index]

    if (block?.kind !== 'assistant' || block.canonicalized) {
      continue
    }

    const blocks = [...state.blocks]

    blocks[index] = { ...block, canonicalized: true }
    setActiveDisplayState({ ...state, blocks })

    return block.key
  }

  return null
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
