import type { SessionCreateParams } from '../gatewayTypes.js'

export const promptSessionCreateParamsFromModelArg = (value?: string): SessionCreateParams => {
  const parts = value?.trim().split(/\s+/).filter(Boolean) ?? []
  const params: SessionCreateParams = {}
  const runtimeProfile: NonNullable<SessionCreateParams['runtime_profile']> = {}

  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]!

    if (part === '--provider') {
      const provider = parts[i + 1]?.trim()

      if (provider) {
        params.provider_profile = provider
      }

      i++
      continue
    }

    if (part.startsWith('--provider=')) {
      const provider = part.split('=', 2)[1]?.trim()

      if (provider) {
        params.provider_profile = provider
      }

      continue
    }

    if (part === '--tools') {
      const tools = parts[i + 1]?.trim()

      if (tools === 'none' || tools === 'file' || tools === 'project') {
        runtimeProfile.tools = tools
      }

      i++
      continue
    }

    if (part.startsWith('--tools=')) {
      const tools = part.split('=', 2)[1]?.trim()

      if (tools === 'none' || tools === 'file' || tools === 'project') {
        runtimeProfile.tools = tools
      }

      continue
    }

    if (part === '--context') {
      const context = parts[i + 1]?.trim()

      if (context === 'none' || context === 'environment' || context === 'project') {
        runtimeProfile.context = context
      }

      i++
      continue
    }

    if (part.startsWith('--context=')) {
      const context = part.split('=', 2)[1]?.trim()

      if (context === 'none' || context === 'environment' || context === 'project') {
        runtimeProfile.context = context
      }

      continue
    }

    if (part === '--permission-mode') {
      const mode = parts[i + 1]?.trim()

      if (mode === 'default' || mode === 'acceptEdits' || mode === 'dontAsk' || mode === 'plan') {
        runtimeProfile.permission_mode = mode
      }

      i++
      continue
    }

    if (part.startsWith('--permission-mode=')) {
      const mode = part.split('=', 2)[1]?.trim()

      if (mode === 'default' || mode === 'acceptEdits' || mode === 'dontAsk' || mode === 'plan') {
        runtimeProfile.permission_mode = mode
      }

      continue
    }

    if (part === '--enable-bash') {
      runtimeProfile.enable_bash = true
      continue
    }

    if (part === '--enable-goal-runtime') {
      runtimeProfile.enable_goal_runtime = true
      continue
    }

    if (part === '--goal-runtime-install-on-create') {
      runtimeProfile.goal_runtime_install_on_create = true
      continue
    }

    if (part === '--global' || part === '--tui-session' || part === '--tui-session-model' || part.startsWith('--')) {
      continue
    }

    if (!params.model) {
      params.model = part
    }
  }

  if (Object.keys(runtimeProfile).length > 0) {
    params.runtime_profile = runtimeProfile
  }

  return params
}
