import { describe, expect, it } from 'vitest'

import { applyDelegationStatus, getDelegationState, resetDelegationState } from '../app/delegationStore.js'

describe('delegation store', () => {
  it('tracks unsupported pause honestly', () => {
    resetDelegationState('session-a')

    expect(applyDelegationStatus({
      durable: false,
      max_concurrent_children: 2,
      max_spawn_depth: 3,
      pause_supported: false,
      paused: false,
      session_id: 'session-a'
    }, 'session-a')).toBe(true)

    expect(getDelegationState()).toMatchObject({
      durable: false,
      maxConcurrentChildren: 2,
      maxSpawnDepth: 3,
      pauseSupported: false,
      paused: false
    })
  })

  it('rejects delayed responses from another session', () => {
    resetDelegationState('session-b')

    expect(applyDelegationStatus({
      max_spawn_depth: 9,
      paused: true,
      session_id: 'session-a'
    }, 'session-a')).toBe(false)
    expect(getDelegationState()).toMatchObject({
      maxSpawnDepth: null,
      paused: false,
      sessionId: 'session-b',
      updatedAt: null
    })
  })
})
