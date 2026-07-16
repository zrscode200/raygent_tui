import { describe, expect, it } from 'vitest'

import {
  completedToolText,
  emptyStateText,
  isLiveToolText,
  LEGACY_REASONING_STATUS_WORDS,
  liveToolText,
  operationalText,
  statusFromGateway,
  statusText,
  toolVoice,
  VOICE_STATUS
} from '../content/voice.js'

describe('product voice', () => {
  it('formats operational state from typed facts', () => {
    expect(statusText({ kind: 'waiting', dependency: 'approval' })).toBe('Waiting for approval')
    expect(statusText({ kind: 'failed', next: 'open /logs', target: 'Gateway startup' })).toBe(
      'Gateway startup failed · open /logs'
    )
    expect(VOICE_STATUS.runningTurn).toBe('Turn in progress')
  })

  it('formats setup and selector notices without mechanical severity prefixes', () => {
    const notices = [
      operationalText({ kind: 'launching', target: 'raygent setup' }),
      operationalText({ kind: 'loading', target: 'model catalog' }),
      operationalText({ detail: 'Provider metadata is stale', kind: 'attention', target: '/model' }),
      operationalText({ kind: 'completed', outcome: 'Starting session', target: 'Setup' }),
      operationalText({ kind: 'unavailable', next: 'Configure a provider', target: 'Provider setup' }),
      operationalText({
        detail: 'Exit code 2',
        kind: 'failed',
        next: 'Review the setup command output',
        target: 'Raygent setup'
      })
    ]

    expect(notices).toEqual([
      'Launching raygent setup',
      'Loading model catalog',
      '/model needs attention · Provider metadata is stale',
      'Setup complete · Starting session',
      'Provider setup unavailable · Configure a provider',
      'Raygent setup failed · Exit code 2 · Review the setup command output'
    ])
    expect(notices.every(notice => !/^(?:error|warning):/i.test(notice))).toBe(true)
  })

  it('keeps active and completed built-in tool language in one vocabulary', () => {
    expect(toolVoice('read_file')).toEqual({ action: 'Read', completed: 'Read', label: 'Read File', live: 'Reading' })
    expect(toolVoice('Bash')).toEqual({ action: 'Run', completed: 'Ran', label: 'Bash', live: 'Running' })
    expect(liveToolText('read_file', 'src/query.py')).toBe('Reading src/query.py')
    expect(completedToolText('read_file', 'src/query.py', '220 lines')).toBe('Read src/query.py · 220 lines')
    expect(isLiveToolText('Reading src/query.py')).toBe(true)
    expect(isLiveToolText('Read src/query.py')).toBe(false)
  })

  it('uses a factual fallback for custom tools and empty states', () => {
    expect(toolVoice('custom_tool')).toEqual({
      action: 'Custom Tool',
      completed: 'Completed Custom Tool',
      label: 'Custom Tool',
      live: 'Running Custom Tool'
    })
    expect(liveToolText('custom_tool')).toBe('Running Custom Tool')
    expect(completedToolText('custom_tool')).toBe('Completed Custom Tool')
    expect(emptyStateText('active sessions')).toBe('No active sessions')
  })

  it('maps structural gateway status without surfacing provider reasoning as status copy', () => {
    expect(statusFromGateway('busy', 'private provider text', true)).toBe(VOICE_STATUS.runningTurn)
    expect(statusFromGateway('idle', 'legacy sentence', false)).toBe(VOICE_STATUS.ready)
    expect(statusFromGateway('compressing', 'legacy sentence', true)).toBe(VOICE_STATUS.compressingContext)
    expect(statusFromGateway('activity', 'turn started · iter 2', true)).toBe('turn started · iter 2')
  })

  it('keeps old rotating words only as an explicit private sanitation list', () => {
    expect(LEGACY_REASONING_STATUS_WORDS).toContain('pondering')
    expect(Object.values(VOICE_STATUS).join(' ')).not.toContain('pondering')
  })
})
