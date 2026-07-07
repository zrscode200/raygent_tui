import { atom, computed } from 'nanostores'

import type { ModelPickerOverlayState, OverlayState, PagerState } from './interfaces.js'

export type FloatingOverlayKind = 'modelPicker' | 'pager' | 'sessions'
export type ActiveFloatingOverlayKind = FloatingOverlayKind | 'completions' | null

export const FLOATING_OVERLAY_PRIORITY: readonly FloatingOverlayKind[] = ['sessions', 'modelPicker', 'pager']

const buildOverlayState = (): OverlayState => ({
  agents: false,
  agentsInitialHistoryIndex: 0,
  approval: null,
  approvalQueue: [],
  clarify: null,
  confirm: null,
  modelPicker: false,
  pager: null,
  secret: null,
  sessions: false,
  sudo: null
})

export function activeFloatingOverlayKind(
  state: Pick<OverlayState, 'modelPicker' | 'pager' | 'sessions'>,
  completionCount = 0
): ActiveFloatingOverlayKind {
  for (const kind of FLOATING_OVERLAY_PRIORITY) {
    if (kind === 'sessions' && state.sessions) {
      return kind
    }

    if (kind === 'modelPicker' && state.modelPicker) {
      return kind
    }

    if (kind === 'pager' && state.pager) {
      return kind
    }
  }

  return completionCount > 0 ? 'completions' : null
}

function closeFloatingOverlays(state: OverlayState): OverlayState {
  return {
    ...state,
    modelPicker: false,
    pager: null,
    sessions: false
  }
}

export function openSessionsOverlay(state: OverlayState): OverlayState {
  return {
    ...closeFloatingOverlays(state),
    sessions: true
  }
}

export function openModelPickerOverlay(
  state: OverlayState,
  mode: ModelPickerOverlayState['mode'] = 'model'
): OverlayState {
  return {
    ...closeFloatingOverlays(state),
    modelPicker: { mode }
  }
}

export function openPagerOverlay(lines: string[], title?: string): (state: OverlayState) => OverlayState {
  const pager: PagerState = { lines, offset: 0, title }

  return state => ({
    ...closeFloatingOverlays(state),
    pager
  })
}

export const $overlayState = atom<OverlayState>(buildOverlayState())

export const $isBlocked = computed(
  $overlayState,
  ({ agents, approval, clarify, confirm, modelPicker, pager, secret, sessions, sudo }) =>
    Boolean(
      agents ||
        approval ||
        clarify ||
        confirm ||
        modelPicker ||
        pager ||
        secret ||
        sessions ||
        sudo
    )
)

export const getOverlayState = () => $overlayState.get()

export const patchOverlayState = (next: Partial<OverlayState> | ((state: OverlayState) => OverlayState)) =>
  $overlayState.set(typeof next === 'function' ? next($overlayState.get()) : { ...$overlayState.get(), ...next })

/** Full reset — used by session/turn teardown and tests. */
export const resetOverlayState = () => $overlayState.set(buildOverlayState())

/**
 * Soft reset: drop FLOW-scoped overlays (approval / clarify / confirm / sudo
 * / secret / pager) but PRESERVE user-toggled ones — agents dashboard, model
 * picker, sessions overlay.  Those are opened deliberately and shouldn't vanish
 * when a turn ends.
 */
export const resetFlowOverlays = () =>
  $overlayState.set({
    ...buildOverlayState(),
    agents: $overlayState.get().agents,
    agentsInitialHistoryIndex: $overlayState.get().agentsInitialHistoryIndex,
    modelPicker: $overlayState.get().modelPicker,
    sessions: $overlayState.get().sessions
  })
