import { beforeEach, describe, expect, it, vi } from 'vitest'

import { runExternalSetup } from '../app/setupHandoff.js'
import { getUiState, resetUiState } from '../app/uiStore.js'
import { VOICE_STATUS } from '../content/voice.js'

const buildContext = (providerConfigured = true) => ({
  gateway: {
    rpc: vi.fn().mockResolvedValue({ provider_configured: providerConfigured })
  },
  session: {
    newSession: vi.fn()
  },
  transcript: {
    sys: vi.fn()
  }
})

const suspendAndRun = async (run: () => Promise<void> | void) => {
  await run()
}

describe('external setup handoff voice', () => {
  beforeEach(() => resetUiState())

  it('announces launch and completion through typed operational copy', async () => {
    const ctx = buildContext()

    await runExternalSetup({
      args: ['setup', '--provider', 'deepseek'],
      ctx: ctx as any,
      launcher: vi.fn().mockResolvedValue({ code: 0 }),
      suspend: suspendAndRun
    })

    expect(ctx.transcript.sys).toHaveBeenNthCalledWith(1, 'Launching raygent setup --provider deepseek')
    expect(ctx.transcript.sys).toHaveBeenNthCalledWith(2, 'Setup complete · Starting session')
    expect(ctx.session.newSession).toHaveBeenCalledOnce()
  })

  it('names launcher failure and the next action without a severity prefix', async () => {
    const ctx = buildContext()

    await runExternalSetup({
      args: ['setup'],
      ctx: ctx as any,
      launcher: vi.fn().mockResolvedValue({ code: null, error: 'spawn failed' }),
      suspend: suspendAndRun
    })

    expect(ctx.transcript.sys).toHaveBeenLastCalledWith(
      'Raygent setup failed · spawn failed · Review the launcher output'
    )
    expect(getUiState().status).toBe(VOICE_STATUS.setupRequired)
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('keeps the operator in setup when no provider became available', async () => {
    const ctx = buildContext(false)

    await runExternalSetup({
      args: ['setup'],
      ctx: ctx as any,
      launcher: vi.fn().mockResolvedValue({ code: 0 }),
      suspend: suspendAndRun
    })

    expect(ctx.transcript.sys).toHaveBeenLastCalledWith(
      'Provider setup unavailable · Configure a provider and retry'
    )
    expect(getUiState().status).toBe(VOICE_STATUS.setupRequired)
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })
})
