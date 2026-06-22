import { beforeEach, describe, expect, it } from 'vitest'

import { turnController } from '../app/turnController.js'
import { resetTurnState } from '../app/turnStore.js'
import { getUiState, patchUiState, resetUiState } from '../app/uiStore.js'

// turnController.startMessage() treats "flash and yield" notices (the usage-band
// quota.usage and the one-time quota.grant_used transition) as "show until next
// prompt": they flash once, then yield when the next turn starts. Depletion (and
// other notices) are sticky until the policy clears them.
describe('turnController.startMessage — flash-and-yield notices clear on next prompt', () => {
  beforeEach(() => {
    resetUiState()
    resetTurnState()
    turnController.fullReset()
  })

  it('clears a standing quota.usage notice when a new turn starts', () => {
    patchUiState({
      notice: { key: 'quota.usage', kind: 'sticky', level: 'warn', text: '⚠ Quota 90% used · $20.00 cap' }
    })
    turnController.startMessage()
    expect(getUiState().notice).toBeNull()
  })

  it('clears a standing quota.grant_used notice when a new turn starts', () => {
    // One-time "you've crossed onto quota" heads-up — shouldn't camp the bar
    // (e.g. "Grant used · $990 quota left" with plenty of quota remaining).
    patchUiState({
      notice: { key: 'quota.grant_used', kind: 'sticky', level: 'info', text: '• Grant used · $990.00 quota left' }
    })
    turnController.startMessage()
    expect(getUiState().notice).toBeNull()
  })

  it('leaves a sticky quota.depleted notice across a new turn', () => {
    patchUiState({
      notice: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ Quota access paused · run /quota to top up' }
    })
    turnController.startMessage()
    expect(getUiState().notice?.key).toBe('quota.depleted')
  })
})
