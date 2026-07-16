import { describe, expect, it, vi } from 'vitest'

import {
  applyVoiceRecordResponse,
  approvalDenyParams,
  handleIdleHotkeyExit,
  hasComposerText,
  inspectionInputAction,
  isComposerInteractionActive,
  isIdleExitInput,
  shouldAllowGlobalActionShortcut,
  shouldAllowIdleHotkeyExit,
  shouldAllowQueueEditDelete,
  shouldFallThroughForScroll
} from '../app/useInputHandlers.js'

const inspectionKey = (overrides: Record<string, boolean> = {}) => ({
  ctrl: false,
  downArrow: false,
  escape: false,
  meta: false,
  return: false,
  super: false,
  upArrow: false,
  ...overrides
})

describe('typed transcript inspection keys', () => {
  it('reserves Ctrl+O regardless of composer state', () => {
    expect(inspectionInputAction(false, 'o', inspectionKey({ ctrl: true }))).toBe('enter')
    expect(inspectionInputAction(true, 'o', inspectionKey({ ctrl: true }))).toBe('exit')
  })

  it('routes arrows, toggles, and escape only while inspection is active', () => {
    expect(inspectionInputAction(true, '', inspectionKey({ upArrow: true }))).toBe('move-up')
    expect(inspectionInputAction(true, '', inspectionKey({ downArrow: true }))).toBe('move-down')
    expect(inspectionInputAction(true, '', inspectionKey({ return: true }))).toBe('toggle')
    expect(inspectionInputAction(true, ' ', inspectionKey())).toBe('toggle')
    expect(inspectionInputAction(true, '', inspectionKey({ escape: true }))).toBe('exit')
    expect(inspectionInputAction(false, '', inspectionKey({ downArrow: true }))).toBeNull()
  })

  it('captures unrelated input while inspection is active', () => {
    expect(inspectionInputAction(true, 'x', inspectionKey())).toBe('capture')
  })
})

describe('approval Ctrl+C routing', () => {
  it('denies through the approval originating session after a session switch', () => {
    expect(
      approvalDenyParams({ requestId: 'approval-1', sessionId: 'origin-session' })
    ).toEqual({
      choice: 'deny',
      request_id: 'approval-1',
      session_id: 'origin-session'
    })
  })
})

const baseKey = {
  downArrow: false,
  pageDown: false,
  pageUp: false,
  shift: false,
  upArrow: false,
  wheelDown: false,
  wheelUp: false
}

describe('shouldFallThroughForScroll — keep transcript scrolling alive during prompt overlays', () => {
  it('falls through for wheel scrolls', () => {
    expect(shouldFallThroughForScroll({ ...baseKey, wheelUp: true })).toBe(true)
    expect(shouldFallThroughForScroll({ ...baseKey, wheelDown: true })).toBe(true)
  })

  it('falls through for PageUp / PageDown', () => {
    expect(shouldFallThroughForScroll({ ...baseKey, pageUp: true })).toBe(true)
    expect(shouldFallThroughForScroll({ ...baseKey, pageDown: true })).toBe(true)
  })

  it('falls through for Shift+ArrowUp / Shift+ArrowDown', () => {
    expect(shouldFallThroughForScroll({ ...baseKey, shift: true, upArrow: true })).toBe(true)
    expect(shouldFallThroughForScroll({ ...baseKey, shift: true, downArrow: true })).toBe(true)
  })

  it('does NOT fall through for plain arrows — those drive in-prompt selection', () => {
    expect(shouldFallThroughForScroll({ ...baseKey, upArrow: true })).toBe(false)
    expect(shouldFallThroughForScroll({ ...baseKey, downArrow: true })).toBe(false)
  })

  it('does NOT fall through for plain Shift — without an arrow it is a no-op', () => {
    expect(shouldFallThroughForScroll({ ...baseKey, shift: true })).toBe(false)
  })

  it('does NOT fall through for unrelated state (no scroll keys held)', () => {
    expect(shouldFallThroughForScroll(baseKey)).toBe(false)
  })
})

describe('shouldAllowIdleHotkeyExit', () => {
  it('keeps idle exit hotkeys enabled in normal terminals', () => {
    expect(shouldAllowIdleHotkeyExit(false)).toBe(true)
  })

  it('disables idle exit hotkeys in dashboard chat', () => {
    expect(shouldAllowIdleHotkeyExit(true)).toBe(false)
  })

  it('recognizes raw Ctrl+D independently of the platform action modifier', () => {
    expect(isIdleExitInput({ ctrl: true, meta: false, super: false }, 'd')).toBe(true)
    expect(isIdleExitInput({ ctrl: false, meta: false, super: false }, 'd')).toBe(false)
  })
})

describe('composer shortcut policy', () => {
  const idleComposer = { input: '', inputBuf: [], queueEditIdx: null }

  it('treats typed drafts and multiline buffers as composer text', () => {
    expect(hasComposerText(idleComposer)).toBe(false)
    expect(hasComposerText({ ...idleComposer, input: 'hello' })).toBe(true)
    expect(hasComposerText({ ...idleComposer, inputBuf: ['line one'] })).toBe(true)
  })

  it('blocks global action shortcuts while the composer has text', () => {
    expect(shouldAllowGlobalActionShortcut(idleComposer)).toBe(true)
    expect(shouldAllowGlobalActionShortcut({ ...idleComposer, input: 'draft' })).toBe(false)
    expect(shouldAllowGlobalActionShortcut({ ...idleComposer, inputBuf: ['first line'] })).toBe(false)
  })

  it('blocks global action shortcuts while a queued message is being edited', () => {
    const editingQueue = { ...idleComposer, input: 'queued draft', queueEditIdx: 0 }

    expect(isComposerInteractionActive(editingQueue)).toBe(true)
    expect(shouldAllowGlobalActionShortcut(editingQueue)).toBe(false)
  })

  it('allows queue-edit deletion only during an intentional queue edit', () => {
    expect(shouldAllowQueueEditDelete(idleComposer)).toBe(false)
    expect(shouldAllowQueueEditDelete({ ...idleComposer, queueEditIdx: 0 })).toBe(true)
  })
})

describe('handleIdleHotkeyExit', () => {
  it('exits in normal terminals', () => {
    const actions = { die: vi.fn(), sys: vi.fn() }

    handleIdleHotkeyExit(actions, false)

    expect(actions.die).toHaveBeenCalledTimes(1)
    expect(actions.sys).not.toHaveBeenCalled()
  })

  it('asks the dashboard for a fresh chat instead of leaving a ghost session', () => {
    const actions = { die: vi.fn(), sys: vi.fn() }
    const requestDashboardNewSession = vi.fn()

    handleIdleHotkeyExit(actions, true, requestDashboardNewSession)

    expect(actions.die).not.toHaveBeenCalled()
    expect(requestDashboardNewSession).toHaveBeenCalledTimes(1)
    expect(actions.sys).toHaveBeenCalledWith('starting a fresh dashboard chat...')
  })
})

describe('applyVoiceRecordResponse', () => {
  it('reverts optimistic REC state when the gateway reports voice busy', () => {
    const setProcessing = vi.fn()
    const setRecording = vi.fn()
    const sys = vi.fn()

    applyVoiceRecordResponse({ status: 'busy' }, true, { setProcessing, setRecording }, sys)

    expect(setRecording).toHaveBeenCalledWith(false)
    expect(setProcessing).toHaveBeenCalledWith(true)
    expect(sys).toHaveBeenCalledWith('voice: still transcribing; try again shortly')
  })

  it('keeps optimistic REC state for successful recording starts', () => {
    const setProcessing = vi.fn()
    const setRecording = vi.fn()

    applyVoiceRecordResponse({ status: 'recording' }, true, { setProcessing, setRecording }, vi.fn())

    expect(setRecording).not.toHaveBeenCalled()
    expect(setProcessing).not.toHaveBeenCalled()
  })

  it('reverts optimistic REC state when the gateway returns null', () => {
    const setProcessing = vi.fn()
    const setRecording = vi.fn()

    applyVoiceRecordResponse(null, true, { setProcessing, setRecording }, vi.fn())

    expect(setRecording).toHaveBeenCalledWith(false)
    expect(setProcessing).toHaveBeenCalledWith(false)
  })
})
