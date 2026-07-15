import type { RunExternalProcess } from '@raygent/ink'

import { operationalText, VOICE_STATUS } from '../content/voice.js'
import type { SetupStatusResponse } from '../gatewayTypes.js'
import type { LaunchResult } from '../lib/externalCli.js'

import type { SlashHandlerContext } from './interfaces.js'
import { patchUiState } from './uiStore.js'

export interface RunExternalSetupOptions {
  args: string[]
  ctx: Pick<SlashHandlerContext, 'gateway' | 'session' | 'transcript'>
  launcher: (args: string[]) => Promise<LaunchResult>
  suspend: (run: RunExternalProcess) => Promise<void>
}

export async function runExternalSetup({ args, ctx, launcher, suspend }: RunExternalSetupOptions) {
  const { gateway, session, transcript } = ctx

  transcript.sys(operationalText({ kind: 'launching', target: `raygent ${args.join(' ')}` }))
  patchUiState({ status: VOICE_STATUS.setupRunning })

  let result: LaunchResult = { code: null }

  await suspend(async () => {
    result = await launcher(args)
  })

  if (result.error) {
    transcript.sys(operationalText({
      detail: result.error,
      kind: 'failed',
      next: 'Review the launcher output',
      target: 'Raygent setup'
    }))
    patchUiState({ status: VOICE_STATUS.setupRequired })

    return
  }

  if (result.code !== 0) {
    transcript.sys(operationalText({
      detail: `Exit code ${result.code}`,
      kind: 'failed',
      next: 'Review the setup command output',
      target: `raygent ${args[0]}`
    }))
    patchUiState({ status: VOICE_STATUS.setupRequired })

    return
  }

  const setup = await gateway.rpc<SetupStatusResponse>('setup.status', {})

  if (setup?.provider_configured === false) {
    transcript.sys(operationalText({
      kind: 'unavailable',
      next: 'Configure a provider and retry',
      target: 'Provider setup'
    }))
    patchUiState({ status: VOICE_STATUS.setupRequired })

    return
  }

  transcript.sys(operationalText({ kind: 'completed', outcome: 'Starting session', target: 'Setup' }))
  session.newSession()
}
