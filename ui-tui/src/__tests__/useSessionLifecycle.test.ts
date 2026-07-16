import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { afterEach, describe, expect, it, vi } from 'vitest'

import { getDelegationState, resetDelegationState } from '../app/delegationStore.js'
import { applyDisplayEvent, getDisplayState, resetDisplayState } from '../app/displayStore.js'
import { getOverlayState, patchOverlayState, resetOverlayState } from '../app/overlayStore.js'
import { getSpawnDiff, setDiffPair, type SpawnSnapshot } from '../app/spawnHistoryStore.js'
import { getTurnState, patchTurnState } from '../app/turnStore.js'
import {
  createSessionThenClosePrevious,
  hydrateSessionDisplayReplay,
  liveSessionInflightMessages,
  recoveryNotice,
  resetSessionScopedStores,
  writeActiveSessionFile
} from '../app/useSessionLifecycle.js'
import { parseDisplayEvent } from '../displayTypes.js'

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
  it('keeps only the canonical in-flight user prompt in transcript history', () => {
    const inflight = { assistant: 'partial answer', streaming: true, user: 'write a long answer' }

    expect(liveSessionInflightMessages(inflight)).toEqual([{ role: 'user', text: 'write a long answer' }])
  })

  it('ignores empty in-flight payloads', () => {
    expect(liveSessionInflightMessages({ assistant: '', streaming: false, user: '   ' })).toEqual([])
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
    resetDisplayState('session-a')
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
    expect(getDisplayState()).toMatchObject({ blocks: [], issues: [], sessionId: 'session-b' })
    expect(getOverlayState().approval).toBeNull()
    expect(getOverlayState().agents).toBe(true)
    expect(getSpawnDiff()).toBeNull()
    expect(getTurnState().subagents).toEqual([])
  })

  it('fails closed when activation replay is malformed', () => {
    resetDisplayState('session-a')

    expect(hydrateSessionDisplayReplay('session-a', { available: true, chronology: 'not-an-array' })).toBe(false)
    expect(getDisplayState()).toMatchObject({
      blocks: [],
      complete: false,
      sessionId: 'session-a'
    })
    expect(getDisplayState().issues.at(-1)?.diagnosticCode).toBe('invalid_event')
  })

  it('prefers the live cache over settled activation replay but not for recovered replay', () => {
    resetDisplayState()
    resetDisplayState('session-a')
    applyDisplayEvent(
      parseDisplayEvent(
        {
          event_id: 'assistant-1',
          occurred_at: 1,
          payload: { is_final: false, stream_id: 'stream-1', text: 'partial' },
          schema_version: 1,
          scope: { depth: 0, root_session_id: 'session-a', runtime_session_id: 'runtime-a' },
          sequence: 1,
          type: 'assistant.delta'
        },
        'session-a'
      )
    )

    resetSessionScopedStores('session-b')
    resetSessionScopedStores('session-a')
    expect(
      hydrateSessionDisplayReplay(
        'session-a',
        {
          available: true,
          chronology: [],
          complete: true,
          high_watermark: 4096,
          record_count: 0,
          root_session_id: 'session-a',
          warnings: []
        },
        [],
        true
      )
    ).toBe(true)
    expect(getDisplayState()).toMatchObject({
      highWatermark: 1,
      replayStatus: 'available',
      sessionId: 'session-a'
    })
    expect(getDisplayState().blocks[0]).toMatchObject({ kind: 'assistant', text: 'partial' })
    expect(
      applyDisplayEvent(
        parseDisplayEvent(
          {
            event_id: 'tool-2',
            occurred_at: 2,
            payload: { tool_name: 'Read', tool_use_id: 'tool-1' },
            schema_version: 1,
            scope: { depth: 0, root_session_id: 'session-a', runtime_session_id: 'runtime-a' },
            sequence: 2,
            type: 'tool.queued'
          },
          'session-a'
        )
      )
    ).toBe(true)
    expect(getDisplayState().highWatermark).toBe(2)

    resetSessionScopedStores('session-b')
    resetSessionScopedStores('session-a')
    expect(hydrateSessionDisplayReplay('session-a', { available: false, reason: 'disabled' }, [], false)).toBe(true)
    expect(getDisplayState()).toMatchObject({
      blocks: [],
      highWatermark: 0,
      replayStatus: 'unavailable',
      sessionId: 'session-a'
    })
  })

  it('reconciles activation messages against the typed replay anchor tail', () => {
    resetDisplayState('session-a')
    const scope = { depth: 0, root_session_id: 'session-a', runtime_session_id: 'runtime-a' }

    expect(
      hydrateSessionDisplayReplay(
        'session-a',
        {
          available: true,
          chronology: [
            {
              anchor: {
                after_sequence: 0,
                anchor_id: 'anchor-a',
                entry_id: 'entry-a',
                occurred_at: 1,
                role: 'user',
                schema_version: 1,
                scope
              },
              kind: 'anchor'
            }
          ],
          complete: true,
          high_watermark: 0,
          record_count: 1,
          root_session_id: 'session-a',
          warnings: []
        },
        [{ role: 'user', text: 'hello' }]
      )
    ).toBe(true)
    expect(getDisplayState().anchorPlacements).toEqual([
      {
        afterSequence: 0,
        anchorId: 'anchor-a',
        entryId: 'entry-a',
        messageIndex: 0,
        role: 'user'
      }
    ])
  })
})
