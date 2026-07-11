import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getDelegationState, resetDelegationState } from '../app/delegationStore.js'
import { getOverlayState, patchOverlayState, resetOverlayState } from '../app/overlayStore.js'
import { getSpawnDiff, setDiffPair, type SpawnSnapshot } from '../app/spawnHistoryStore.js'
import { turnController } from '../app/turnController.js'
import { getTurnState, patchTurnState, resetTurnState } from '../app/turnStore.js'
import { patchUiState, resetUiState } from '../app/uiStore.js'
import {
  createSessionThenClosePrevious,
  hydrateLiveSessionInflight,
  liveSessionInflightMessages,
  recoveryNotice,
  resetSessionScopedStores,
  writeActiveSessionFile
} from '../app/useSessionLifecycle.js'

describe('writeActiveSessionFile', () => {
  let dir = ''

  afterEach(() => {
    if (dir) {
      rmSync(dir, { force: true, recursive: true })
      dir = ''
    }
  })

  it('writes the actual resumed session id for the shell exit summary', () => {
    dir = mkdtempSync(join(tmpdir(), 'raygent-tui-active-'))
    const path = join(dir, 'active.json')

    writeActiveSessionFile('actual_session', path)

    expect(JSON.parse(readFileSync(path, 'utf8'))).toEqual({ session_id: 'actual_session' })
  })
})

describe('createSessionThenClosePrevious', () => {
  it('closes the previous session only after replacement create succeeds', async () => {
    const events: string[] = []
    const closePreviousSession = vi.fn(async (sessionId: string) => {
      events.push(`close:${sessionId}`)
    })

    const result = await createSessionThenClosePrevious({
      closePreviousSession,
      createSession: async () => {
        events.push('create')

        return { session_id: 'new-session' }
      },
      currentSessionId: () => 'old-session'
    })

    expect(result).toEqual({ session_id: 'new-session' })
    expect(events).toEqual(['create', 'close:old-session'])
    expect(closePreviousSession).toHaveBeenCalledWith('old-session')
  })

  it('keeps the previous session open when replacement create fails', async () => {
    const closePreviousSession = vi.fn(async () => {})

    await expect(
      createSessionThenClosePrevious({
        closePreviousSession,
        createSession: async () => {
          throw new Error('missing credentials')
        },
        currentSessionId: () => 'old-session'
      })
    ).rejects.toThrow('missing credentials')

    expect(closePreviousSession).not.toHaveBeenCalled()
  })

  it('keeps live sessions open when requested', async () => {
    const closePreviousSession = vi.fn(async () => {})

    const result = await createSessionThenClosePrevious({
      closePreviousSession,
      createSession: async () => ({ session_id: 'new-session' }),
      currentSessionId: () => 'old-session',
      keepCurrent: true
    })

    expect(result).toEqual({ session_id: 'new-session' })
    expect(closePreviousSession).not.toHaveBeenCalled()
  })
})


describe('live session activation in-flight state', () => {
  beforeEach(() => {
    resetUiState()
    resetTurnState()
    turnController.fullReset()
    patchUiState({ streaming: true })
  })

  it('keeps the in-flight user prompt in history and hydrates partial assistant text', () => {
    const inflight = { assistant: 'partial answer', streaming: true, user: 'write a long answer' }

    expect(liveSessionInflightMessages(inflight)).toEqual([{ role: 'user', text: 'write a long answer' }])

    hydrateLiveSessionInflight(inflight)

    expect(turnController.bufRef).toBe('partial answer')
    expect(getTurnState().streaming).toBe('partial answer')
  })

  it('ignores empty in-flight payloads', () => {
    expect(liveSessionInflightMessages({ assistant: '', streaming: false, user: '   ' })).toEqual([])

    hydrateLiveSessionInflight({ assistant: '', streaming: false, user: '' })

    expect(turnController.bufRef).toBe('')
    expect(getTurnState().streaming).toBe('')
  })
})

describe('recoveryNotice', () => {
  it('summarizes runtime-event settlement facts from a recovered session', () => {
    expect(
      recoveryNotice({
        message_count: 3,
        runtime_events: {
          event_count: 7,
          last_terminal_reason: 'completed',
          settlement_events_written_count: 2
        }
      })
    ).toBe('recovered 3 messages · 7 runtime events · 2 interrupted work settled · last terminal completed')
  })
})

describe('session-scoped store reset', () => {
  it('clears flow overlays, turn state, and replay diff while binding delegation to the next session', () => {
    const snapshot = (sessionId: string): SpawnSnapshot => ({
      finishedAt: 2,
      id: sessionId,
      label: sessionId,
      sessionId,
      startedAt: 1,
      subagents: []
    })

    resetOverlayState()
    resetDelegationState('session-a')
    patchOverlayState({
      approval: { command: 'write', description: 'write file', sessionId: 'session-a' },
      agents: true
    })
    setDiffPair({ baseline: snapshot('session-a'), candidate: snapshot('session-a') })
    patchTurnState({
      subagents: [
        {
          depth: 1,
          goal: 'Old session',
          id: 'old-agent',
          index: 0,
          notes: [],
          parentId: null,
          status: 'running',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        }
      ]
    })

    resetSessionScopedStores('session-b')

    expect(getDelegationState().sessionId).toBe('session-b')
    expect(getOverlayState().approval).toBeNull()
    expect(getOverlayState().agents).toBe(true)
    expect(getSpawnDiff()).toBeNull()
    expect(getTurnState().subagents).toEqual([])
  })
})
