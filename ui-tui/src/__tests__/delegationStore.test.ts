import { describe, expect, it } from 'vitest'

import { applyDelegationStatus, getDelegationState, resetDelegationState } from '../app/delegationStore.js'

describe('delegation store', () => {
  it('tracks unsupported pause honestly', () => {
    resetDelegationState()

    applyDelegationStatus({
      durable: false,
      max_concurrent_children: 2,
      max_spawn_depth: 3,
      pause_supported: false,
      paused: false
    })

    expect(getDelegationState()).toMatchObject({
      durable: false,
      maxConcurrentChildren: 2,
      maxSpawnDepth: 3,
      pauseSupported: false,
      paused: false
    })
  })
})
