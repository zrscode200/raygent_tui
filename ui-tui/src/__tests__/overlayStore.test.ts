import { describe, expect, it } from 'vitest'

import {
  activeFloatingOverlayKind,
  openModelPickerOverlay,
  openPagerOverlay,
  openSessionsOverlay,
  resetFlowOverlays,
  resetOverlayState,
  patchOverlayState,
  getOverlayState
} from '../app/overlayStore.js'
import type { OverlayState } from '../app/interfaces.js'

const state = (next: Partial<OverlayState> = {}): OverlayState => ({
  agents: false,
  agentsInitialHistoryIndex: 0,
  approval: null,
  clarify: null,
  confirm: null,
  modelPicker: false,
  pager: null,
  secret: null,
  sessions: false,
  sudo: null,
  ...next
})

describe('overlay focus contract', () => {
  it('prioritizes one floating overlay over completions', () => {
    expect(activeFloatingOverlayKind(state(), 0)).toBeNull()
    expect(activeFloatingOverlayKind(state(), 2)).toBe('completions')
    expect(activeFloatingOverlayKind(state({ pager: { lines: ['a'], offset: 0 } }), 2)).toBe('pager')
    expect(
      activeFloatingOverlayKind(state({ modelPicker: { mode: 'model' }, pager: { lines: ['a'], offset: 0 } }), 2)
    ).toBe('modelPicker')
    expect(activeFloatingOverlayKind(state({ modelPicker: { mode: 'model' }, sessions: true }), 2)).toBe('sessions')
  })

  it('opens one floating overlay at a time while preserving flow overlays', () => {
    const base = state({
      approval: { allowPermanent: true, command: 'touch file', description: 'write' },
      modelPicker: { mode: 'model' },
      pager: { lines: ['one'], offset: 0 }
    })

    expect(openSessionsOverlay(base)).toMatchObject({
      approval: base.approval,
      modelPicker: false,
      pager: null,
      sessions: true
    })

    expect(openModelPickerOverlay(state({ pager: { lines: ['one'], offset: 0 }, sessions: true }))).toMatchObject({
      modelPicker: { mode: 'model' },
      pager: null,
      sessions: false
    })

    expect(openModelPickerOverlay(state(), 'presetAgent')).toMatchObject({
      modelPicker: { mode: 'presetAgent' }
    })

    expect(openPagerOverlay(['line'], 'Page')(state({ modelPicker: { mode: 'model' }, sessions: true }))).toMatchObject({
      modelPicker: false,
      pager: { lines: ['line'], offset: 0, title: 'Page' },
      sessions: false
    })
  })

  it('keeps user-opened floating overlays across flow resets', () => {
    resetOverlayState()
    patchOverlayState(
      openSessionsOverlay({
        ...getOverlayState(),
        approval: { allowPermanent: true, command: 'rm x', description: 'dangerous' }
      })
    )

    resetFlowOverlays()

    expect(getOverlayState().approval).toBeNull()
    expect(getOverlayState().sessions).toBe(true)
  })
})
