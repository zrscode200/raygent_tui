import type {
  PanelSection,
  SessionInfo,
  WorkspaceCapabilitiesInfo,
  WorkspaceProfileInfo
} from '../types.js'

export const presetDisplayName = (preset?: string) => {
  if (preset === 'minimal') {return 'Minimal'}

  if (preset === 'chat') {return 'Chat'}

  if (preset === 'durable_session') {return 'Durable session'}

  if (preset === 'developer') {return 'Developer'}

  if (preset === 'full_agent') {return 'Full agent'}

  if (!preset) {return ''}

  return preset
    .replace(/[-_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, char => char.toUpperCase())
}

const toolProfileLabel = (profile?: string) => {
  if (profile === 'project') {return 'project tools'}

  if (profile === 'file') {return 'file tools'}

  if (profile === 'readonly') {return 'read-only tools'}

  return 'no tools'
}

const contextProfileLabel = (profile?: string) => {
  if (profile === 'project') {return 'project context'}

  if (profile === 'environment') {return 'environment context'}

  return 'no project context'
}

const capabilityLabel = (capability: string) =>
  capability
    .replace(/[-_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

export const presetCapabilityLines = (info: SessionInfo): string[] => {
  const profile = info.runtime_profile

  if (!profile?.preset) {return []}

  const capabilities = [...new Set(profile.preset_capabilities ?? [])]
    .map(capabilityLabel)
    .filter(Boolean)

  const lines = [
    `active: ${toolProfileLabel(profile.tools)} · ${contextProfileLabel(profile.context)}`
  ]

  if (capabilities.length) {
    lines.push(`capabilities: ${capabilities.join(' · ')}`)
  }

  const acknowledgementValues = profile.preset_options?.acknowledgements
    ? Object.values(profile.preset_options.acknowledgements)
    : profile.preset_options
      ? Object.values(profile.preset_options)
      : []

  if (acknowledgementValues.some(Boolean)) {
    lines.push('safety: explicit acknowledgements supplied')
  }

  return lines
}

export const presetToolFallbackLines = (info: SessionInfo): string[] => {
  const profile = info.runtime_profile

  if (!profile?.preset) {return []}

  const lines = [
    !profile.tools || profile.tools === 'none'
      ? 'preset: no tools enabled'
      : `preset tool profile: ${toolProfileLabel(profile.tools)}`
  ]

  if (info.tool_inventory?.available === false) {
    lines.push('effective tool inventory unavailable')
  } else if (info.tool_inventory?.available === true) {
    const count = info.tool_inventory.count
    lines.push(
      typeof count === 'number'
        ? `effective tool inventory: ${plural(count, 'tool')}`
        : 'effective tool inventory observed'
    )
  } else if (profile.tools && profile.tools !== 'none') {
    lines.push('effective tool inventory pending')
  }

  lines.push(`context: ${contextProfileLabel(profile.context)}`)

  const capabilities = [...new Set(profile.preset_capabilities ?? [])]
    .map(capabilityLabel)
    .filter(Boolean)

  if (capabilities.length) {
    lines.push(`capabilities: ${capabilities.join(' · ')}`)
  }

  return lines
}

const nonEmptyString = (value: unknown) =>
  typeof value === 'string' && value.trim() ? value.trim() : ''

const stringList = (value: unknown) =>
  Array.isArray(value) ? value.map(nonEmptyString).filter(Boolean) : []

const workspaceDefaultLines = (defaults?: Record<string, unknown>) => {
  if (!defaults) {return []}

  const parts: string[] = []
  const provider = nonEmptyString(defaults.provider_profile)
  const model = nonEmptyString(defaults.model)
  const preset = nonEmptyString(defaults.preset)
  const overlays = stringList(defaults.overlays)

  const runtime = defaults.runtime_profile && typeof defaults.runtime_profile === 'object'
    ? defaults.runtime_profile as Record<string, unknown>
    : null

  if (provider) {parts.push(`provider ${provider}`)}

  if (model) {parts.push(`model ${model}`)}

  if (preset) {parts.push(`preset ${presetDisplayName(preset) || preset}`)}

  if (overlays.length) {parts.push(`overlays ${overlays.join(', ')}`)}

  if (runtime) {
    const tools = nonEmptyString(runtime.tools)
    const context = nonEmptyString(runtime.context)
    const permission = nonEmptyString(runtime.permission_mode)

    if (tools) {parts.push(`tools ${tools}`)}

    if (context) {parts.push(`context ${context}`)}

    if (permission && permission !== 'default') {parts.push(`permission ${permission}`)}

    if (runtime.enable_bash === true) {parts.push('bash on')}

    if (runtime.enable_goal_runtime === true) {
      parts.push(runtime.goal_runtime_install_on_create === true ? 'goal install' : 'goal runtime')
    }
  }

  return parts.length ? [`defaults: ${parts.join(' · ')}`] : []
}

export const workspaceProfileLines = (info: SessionInfo): string[] => {
  const profile: WorkspaceProfileInfo | undefined = info.workspace_profile

  if (!profile) {return []}

  const errors = stringList(profile.errors)
  const warnings = stringList(profile.warnings)
  const instructions = stringList(profile.instruction_files)

  const shouldShow =
    profile.config_present === true ||
    errors.length > 0 ||
    warnings.length > 0 ||
    instructions.length > 0 ||
    Boolean(nonEmptyString(profile.name))

  if (!shouldShow) {return []}

  const lines: string[] = []
  const name = nonEmptyString(profile.name)

  if (profile.valid === false) {lines.push('status: invalid')}
  else if (profile.config_present === true) {lines.push('config: detected')}
  else {lines.push('config: not configured')}

  if (name) {lines.push(`profile: ${name}`)}

  if (instructions.length) {
    lines.push(
      `instructions: ${instructions.slice(0, 4).join(' · ')}${instructions.length > 4 ? ` · +${instructions.length - 4}` : ''}`
    )
  }

  lines.push(...workspaceDefaultLines(profile.session_defaults))
  lines.push(...warnings.slice(0, 2).map(warning => `warning: ${warning}`))
  lines.push(...errors.slice(0, 2).map(error => `error: ${error}`))

  return lines
}

const capabilityItems = <T extends { disabled_reason?: string }>(items: T[] | undefined) =>
  Array.isArray(items) ? items : []

const plural = (count: number, one: string, many = `${one}s`) =>
  `${count} ${count === 1 ? one : many}`

const sessionSupportsWorkspaceRuntimeTools = (info: SessionInfo) => {
  const profile = info.runtime_profile

  if (!profile) {return false}

  if (profile.tools && profile.tools !== 'none') {return true}

  const capabilities = new Set((profile.preset_capabilities ?? []).map(capabilityLabel))

  return (
    capabilities.has('readonly tools') ||
    capabilities.has('file tools') ||
    capabilities.has('project tools') ||
    capabilities.has('file mutation policy')
  )
}

export const workspaceCapabilityLines = (info: SessionInfo): string[] => {
  const caps: WorkspaceCapabilitiesInfo | undefined = info.workspace_capabilities

  if (!caps) {return []}

  const skillItems = capabilityItems(caps.skills?.items)
  const agentItems = capabilityItems(caps.agents?.items)
  const enabledSkills = skillItems.filter(skill => !skill.disabled_reason && skill.user_invocable !== false)

  const runtimeEligibleSkills = enabledSkills.filter(
    skill => skill.model_invocable !== false && skill.context !== 'fork'
  )

  const disabledSkills = skillItems.length - enabledSkills.length
  const enabledAgents = agentItems.filter(agent => !agent.disabled_reason)
  const disabledAgents = agentItems.length - enabledAgents.length
  const warnings = stringList(caps.warnings)
  const errors = stringList(caps.errors)
  const skillsEnabled = caps.skills?.enabled === true
  const agentsEnabled = caps.agents?.enabled === true

  const shouldShow =
    skillsEnabled ||
    agentsEnabled ||
    skillItems.length > 0 ||
    agentItems.length > 0 ||
    warnings.length > 0 ||
    errors.length > 0 ||
    caps.valid === false

  if (!shouldShow) {return []}

  const lines: string[] = []

  if (caps.valid === false) {lines.push('status: invalid')}

  if (skillsEnabled) {
    const parts = enabledSkills.length
      ? [plural(enabledSkills.length, 'skill command')]
      : ['enabled · none loaded']

    if (disabledSkills > 0) {parts.push(`${disabledSkills} disabled`)}
    lines.push(`skills: ${parts.join(' · ')}`)

    if (runtimeEligibleSkills.length > 0) {
      lines.push(
        sessionSupportsWorkspaceRuntimeTools(info)
          ? 'runtime: Skill tool eligible for this session'
          : 'runtime: slash commands only in this session'
      )
    }
  }

  if (agentsEnabled) {
    const sessionSupportsAgents = sessionSupportsWorkspaceRuntimeTools(info)

    const parts = enabledAgents.length
      ? [
          plural(enabledAgents.length, 'agent'),
          sessionSupportsAgents ? 'runtime capable' : 'runtime unavailable in this session'
        ]
      : ['enabled · none loaded']

    if (disabledAgents > 0) {parts.push(`${disabledAgents} disabled`)}
    lines.push(`agents: ${parts.join(' · ')}`)

    if (enabledAgents.length > 0) {
      lines.push(
        sessionSupportsAgents
          ? 'agent runtime: Agent tool eligible for this session'
          : 'agent runtime: no tools in this session'
      )
    }
  }

  lines.push(...warnings.slice(0, 2).map(warning => `warning: ${warning}`))
  lines.push(...errors.slice(0, 2).map(error => `error: ${error}`))

  return lines
}

const namedInventoryLines = (groups: Record<string, string[]>) =>
  Object.entries(groups)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, items]) => `${name.replace(/_tools$/, '')}: ${items.length ? items.join(', ') : 'none'}`)

const toolInventorySummary = (info: SessionInfo) => {
  const inventory = info.tool_inventory

  if (inventory?.available === false) {return ['effective inventory: unavailable']}

  if (inventory?.available !== true) {return []}

  if (typeof inventory.count !== 'number') {return ['effective inventory: observed']}

  const displayed = Object.values(info.tools).reduce((count, names) => count + names.length, 0)
  const bounded = inventory.truncated === true || displayed < inventory.count

  return [
    `effective inventory: ${plural(inventory.count, 'tool')}${bounded && displayed > 0 ? ` · ${displayed} shown` : ''}`
  ]
}

export const sessionInfoSections = (info: SessionInfo, sid?: null | string): PanelSection[] => {
  const preset = presetDisplayName(info.runtime_profile?.preset)

  const overview: [string, string][] = [
    ['Model', info.model || 'Unavailable'],
    ['Workspace', info.cwd || 'Unavailable'],
    ['Session', sid || 'No active session'],
    ['Preset', preset || 'Not configured']
  ]

  if (info.profile_name) {overview.push(['Provider profile', info.profile_name])}

  if (info.reasoning_effort) {overview.push(['Reasoning', info.reasoning_effort])}

  if (info.version || info.release_date) {
    overview.push([
      'Version',
      [info.version ? `v${info.version}` : '', info.release_date].filter(Boolean).join(' · ')
    ])
  }

  const sections: PanelSection[] = [{ rows: overview, title: 'Session' }]
  const profile = presetCapabilityLines(info)
  const workspace = workspaceProfileLines(info)
  const capabilities = workspaceCapabilityLines(info)
  const tools = namedInventoryLines(info.tools)
  const skills = namedInventoryLines(info.skills)

  if (profile.length) {sections.push({ items: profile, title: 'Runtime Profile' })}

  if (workspace.length) {sections.push({ items: workspace, title: 'Workspace Profile' })}

  if (capabilities.length) {sections.push({ items: capabilities, title: 'Workspace Capabilities' })}

  const toolItems = tools.length
    ? [...toolInventorySummary(info), ...tools]
    : presetToolFallbackLines(info)

  sections.push({
    items: toolItems.length ? toolItems : ['No tool inventory reported'],
    text: info.tool_inventory?.warning?.trim() || undefined,
    title: 'Tools'
  })
  sections.push({ items: skills.length ? skills : ['No skills available'], title: 'Skills' })

  if (info.mcp_servers?.length) {
    sections.push({
      rows: info.mcp_servers.map(server => [
        server.name,
        `${server.connected ? `${plural(server.tools, 'tool')} connected` : server.status || 'unavailable'} · ${server.transport}`
      ]),
      title: 'MCP Servers'
    })
  }

  if (info.system_prompt) {
    sections.push({
      text: `Loaded · ${info.system_prompt.length.toLocaleString()} characters`,
      title: 'System Prompt'
    })
  }

  if (typeof info.update_behind === 'number' && info.update_behind > 0) {
    sections.push({
      text: `${plural(info.update_behind, 'commit')} behind · ${info.update_command || 'raygent update'}`,
      title: 'Update'
    })
  }

  return sections
}
