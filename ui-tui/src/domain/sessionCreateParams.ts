import type { SessionCreateParams } from '../gatewayTypes.js'

type PresetOverlay = NonNullable<SessionCreateParams['overlays']>[number]
type AcknowledgementName = keyof NonNullable<NonNullable<SessionCreateParams['preset_options']>['acknowledgements']>

const PRESET_OPTION_FLAGS: Record<string, AcknowledgementName> = {
  '--allow-agents': 'agents',
  '--allow-filesystem-mutation': 'filesystem_mutation',
  '--allow-full-agent': 'full_agent',
  '--allow-mcp': 'mcp',
  '--allow-shell': 'shell',
  '--allow-worktree': 'worktree'
}
const DEVELOPER_ACKNOWLEDGEMENTS: AcknowledgementName[] = [
  'filesystem_mutation',
  'shell',
  'agents',
  'mcp',
  'worktree'
]
const ALL_PRESET_ACKNOWLEDGEMENTS: AcknowledgementName[] = [...DEVELOPER_ACKNOWLEDGEMENTS, 'full_agent']

const isPresetOverlay = (value: string): value is PresetOverlay =>
  value === 'artifacts' ||
  value === 'compaction' ||
  value === 'events' ||
  value === 'session_index' ||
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
  const acknowledgements: Record<string, boolean> = {}
  let memoryDir = ''
  const addAcknowledgement = (value?: string) => {
    for (const raw of value?.split(',') ?? []) {
      const normalized = raw.trim()

      if (ALL_PRESET_ACKNOWLEDGEMENTS.includes(normalized as AcknowledgementName)) {
        acknowledgements[normalized] = true
      }
    }
  }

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

      if (preset) {
        params.preset = preset
      }

      i++
      continue
    }

    if (part.startsWith('--preset=')) {
      const preset = part.split('=', 2)[1]?.trim()

      if (preset) {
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

    if (part === '--ack' || part === '--acknowledge' || part === '--acknowledgement') {
      addAcknowledgement(parts[i + 1]?.trim())
      i++
      continue
    }

    if (part.startsWith('--ack=') || part.startsWith('--acknowledge=') || part.startsWith('--acknowledgement=')) {
      addAcknowledgement(part.split('=', 2)[1]?.trim())
      continue
    }

    if (part === '--mcp-trust') {
      const digest = parts[i + 1]?.trim()

      if (digest && /^[0-9a-f]{64}$/.test(digest)) {
        params.mcp_trust_digest = digest
      }

      i++
      continue
    }

    if (part.startsWith('--mcp-trust=')) {
      const digest = part.split('=', 2)[1]?.trim()

      if (digest && /^[0-9a-f]{64}$/.test(digest)) {
        params.mcp_trust_digest = digest
      }

      continue
    }

    const presetOption = PRESET_OPTION_FLAGS[part]

    if (presetOption) {
      acknowledgements[presetOption] = true
      continue
    }

    if (part === '--allow-full-developer') {
      for (const acknowledgement of DEVELOPER_ACKNOWLEDGEMENTS) {
        acknowledgements[acknowledgement] = true
      }
      continue
    }

    if (part === '--memory-dir' || part === '--preset-memory-dir') {
      const next = parts[i + 1]?.trim()

      if (next) {
        memoryDir = next
      }

      i++
      continue
    }

    if (part.startsWith('--memory-dir=') || part.startsWith('--preset-memory-dir=')) {
      const next = part.split('=', 2)[1]?.trim()

      if (next) {
        memoryDir = next
      }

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

  if (Object.keys(acknowledgements).length > 0 || memoryDir) {
    params.preset_options = {
      ...(Object.keys(acknowledgements).length > 0 ? { acknowledgements } : {}),
      ...(memoryDir ? { memory_dir: memoryDir } : {})
    }
  }

  return params
}
