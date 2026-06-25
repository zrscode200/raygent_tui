import type { SessionCreateParams } from '../gatewayTypes.js'

type PresetOverlay = NonNullable<SessionCreateParams['overlays']>[number]

const PRESET_OPTION_FLAGS: Record<string, keyof NonNullable<SessionCreateParams['preset_options']>> = {
  '--allow-agents': 'allow_agents',
  '--allow-filesystem-mutation': 'allow_filesystem_mutation',
  '--allow-full-developer': 'allow_full_developer',
  '--allow-mcp': 'allow_mcp',
  '--allow-shell': 'allow_shell',
  '--allow-worktree': 'allow_worktree'
}

const isPresetOverlay = (value: string): value is PresetOverlay =>
  value === 'compaction' ||
  value === 'observability' ||
  value === 'recovery' ||
  value === 'task_output' ||
  value === 'transcripts'

const parsePresetOverlays = (value: string): PresetOverlay[] =>
  value
    .split(',')
    .map(v => v.trim())
    .filter(isPresetOverlay)

export const promptSessionCreateParamsFromModelArg = (value?: string): SessionCreateParams => {
  const parts = value?.trim().split(/\s+/).filter(Boolean) ?? []
  const params: SessionCreateParams = {}
  const runtimeProfile: NonNullable<SessionCreateParams['runtime_profile']> = {}
  const presetOptions: NonNullable<SessionCreateParams['preset_options']> = {}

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

    if (part === '--preset') {
      const preset = parts[i + 1]?.trim()

      if (preset === 'chat' || preset === 'long_running_task' || preset === 'full_developer') {
        params.preset = preset
      }

      i++
      continue
    }

    if (part.startsWith('--preset=')) {
      const preset = part.split('=', 2)[1]?.trim()

      if (preset === 'chat' || preset === 'long_running_task' || preset === 'full_developer') {
        params.preset = preset
      }

      continue
    }

    if (part === '--overlay' || part === '--overlays') {
      const overlay = parts[i + 1]?.trim()

      if (overlay) {
        params.overlays = [...(params.overlays ?? []), ...parsePresetOverlays(overlay)]
      }

      i++
      continue
    }

    if (part.startsWith('--overlay=') || part.startsWith('--overlays=')) {
      const overlay = part.split('=', 2)[1]?.trim()

      if (overlay) {
        params.overlays = [...(params.overlays ?? []), ...parsePresetOverlays(overlay)]
      }

      continue
    }

    const presetOption = PRESET_OPTION_FLAGS[part]

    if (presetOption) {
      presetOptions[presetOption] = true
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

  if (Object.keys(presetOptions).length > 0) {
    params.preset_options = presetOptions
  }

  return params
}
