import { Box, Text, useStdout } from '@raygent/ink'
import { useEffect, useState } from 'react'
import unicodeSpinners from 'unicode-animations'

import type { Line } from '../banner.js'
import { artWidth, hero, HERO_WIDTH, logo, LOGO_WIDTH } from '../banner.js'
import { flat } from '../lib/text.js'
import type { Theme } from '../theme.js'
import type { PanelSection, SessionInfo, WorkspaceCapabilitiesInfo, WorkspaceProfileInfo } from '../types.js'

const LOADER_TICK_MS = 120

export const presetDisplayName = (preset?: string) => {
  if (preset === 'minimal') {
    return 'Minimal'
  }

  if (preset === 'chat') {
    return 'Chat'
  }

  if (preset === 'durable_session') {
    return 'Durable session'
  }

  if (preset === 'developer') {
    return 'Developer'
  }

  if (preset === 'full_agent') {
    return 'Full agent'
  }

  if (!preset) {
    return ''
  }

  return preset
    .replace(/[-_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, char => char.toUpperCase())
}

const toolProfileLabel = (profile?: string) => {
  if (profile === 'project') {
    return 'project tools'
  }

  if (profile === 'file') {
    return 'file tools'
  }

  if (profile === 'readonly') {
    return 'read-only tools'
  }

  return 'no tools'
}

const contextProfileLabel = (profile?: string) => {
  if (profile === 'project') {
    return 'project context'
  }

  if (profile === 'environment') {
    return 'environment context'
  }

  return 'no project context'
}

const capabilityLabel = (capability: string) =>
  capability
    .replace(/[-_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

export const presetCapabilityLines = (info: SessionInfo): string[] => {
  const profile = info.runtime_profile

  if (!profile?.preset) {
    return []
  }

  const capabilities = [...new Set(profile.preset_capabilities ?? [])].map(capabilityLabel).filter(Boolean)
  const active = `active: ${toolProfileLabel(profile.tools)} · ${contextProfileLabel(profile.context)}`
  const lines = [active]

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

  if (!profile?.preset) {
    return []
  }

  const lines = [`preset tool profile: ${toolProfileLabel(profile.tools)}`]

  if (!profile.tools || profile.tools === 'none') {
    lines[0] = 'preset: no tools enabled'
  }

  if (info.tool_inventory?.available === false) {
    lines.push('effective tool inventory pending')
  } else if (info.tool_inventory?.available === true) {
    const count = info.tool_inventory.count

    lines.push(typeof count === 'number' ? `effective tool inventory: ${count} tools` : 'effective tool inventory observed')
  } else {
    lines.push('effective tool inventory pending')
  }

  lines.push(`context: ${contextProfileLabel(profile.context)}`)

  const capabilities = [...new Set(profile.preset_capabilities ?? [])].map(capabilityLabel).filter(Boolean)
  if (capabilities.length) {
    lines.push(`capabilities: ${capabilities.join(' · ')}`)
  }

  return lines
}

const nonEmptyString = (value: unknown) => (typeof value === 'string' && value.trim() ? value.trim() : '')

const stringList = (value: unknown) => Array.isArray(value)
  ? value.map(nonEmptyString).filter(Boolean)
  : []

const workspaceDefaultLines = (defaults?: Record<string, unknown>) => {
  if (!defaults) {
    return []
  }

  const parts: string[] = []
  const provider = nonEmptyString(defaults.provider_profile)
  const model = nonEmptyString(defaults.model)
  const preset = nonEmptyString(defaults.preset)
  const overlays = stringList(defaults.overlays)
  const runtime = defaults.runtime_profile && typeof defaults.runtime_profile === 'object'
    ? defaults.runtime_profile as Record<string, unknown>
    : null

  if (provider) {
    parts.push(`provider ${provider}`)
  }

  if (model) {
    parts.push(`model ${model}`)
  }

  if (preset) {
    parts.push(`preset ${presetDisplayName(preset) || preset}`)
  }

  if (overlays.length) {
    parts.push(`overlays ${overlays.join(', ')}`)
  }

  if (runtime) {
    const tools = nonEmptyString(runtime.tools)
    const context = nonEmptyString(runtime.context)
    const permission = nonEmptyString(runtime.permission_mode)

    if (tools) {
      parts.push(`tools ${tools}`)
    }

    if (context) {
      parts.push(`context ${context}`)
    }

    if (permission && permission !== 'default') {
      parts.push(`permission ${permission}`)
    }

    if (runtime.enable_bash === true) {
      parts.push('bash on')
    }

    if (runtime.enable_goal_runtime === true) {
      parts.push(runtime.goal_runtime_install_on_create === true ? 'goal install' : 'goal runtime')
    }
  }

  return parts.length ? [`defaults: ${parts.join(' · ')}`] : []
}

export const workspaceProfileLines = (info: SessionInfo): string[] => {
  const profile: WorkspaceProfileInfo | undefined = info.workspace_profile

  if (!profile) {
    return []
  }

  const errors = stringList(profile.errors)
  const warnings = stringList(profile.warnings)
  const instructions = stringList(profile.instruction_files)
  const shouldShow =
    profile.config_present === true ||
    errors.length > 0 ||
    warnings.length > 0 ||
    instructions.length > 0 ||
    Boolean(nonEmptyString(profile.name))

  if (!shouldShow) {
    return []
  }

  const lines: string[] = []
  const name = nonEmptyString(profile.name)

  if (profile.valid === false) {
    lines.push('status: invalid')
  } else if (profile.config_present === true) {
    lines.push('config: detected')
  } else {
    lines.push('config: not configured')
  }

  if (name) {
    lines.push(`profile: ${name}`)
  }

  if (instructions.length) {
    lines.push(`instructions: ${instructions.slice(0, 4).join(' · ')}${instructions.length > 4 ? ` · +${instructions.length - 4}` : ''}`)
  }

  lines.push(...workspaceDefaultLines(profile.session_defaults))
  lines.push(...warnings.slice(0, 2).map(warning => `warning: ${warning}`))
  lines.push(...errors.slice(0, 2).map(error => `error: ${error}`))

  return lines
}

const capabilityItems = <T extends { disabled_reason?: string }>(items: T[] | undefined) =>
  Array.isArray(items) ? items : []

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`

const sessionSupportsWorkspaceRuntimeTools = (info: SessionInfo) => {
  const profile = info.runtime_profile
  if (!profile) {
    return false
  }

  if (profile.tools && profile.tools !== 'none') {
    return true
  }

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

  if (!caps) {
    return []
  }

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

  if (!shouldShow) {
    return []
  }

  const lines: string[] = []

  if (caps.valid === false) {
    lines.push('status: invalid')
  }

  if (skillsEnabled) {
    const parts = enabledSkills.length
      ? [plural(enabledSkills.length, 'skill command')]
      : ['enabled · none loaded']

    if (disabledSkills > 0) {
      parts.push(`${disabledSkills} disabled`)
    }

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

    if (disabledAgents > 0) {
      parts.push(`${disabledAgents} disabled`)
    }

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

function InlineLoader({ label, t }: { label: string; t: Theme }) {
  const [tick, setTick] = useState(0)
  const spinner = unicodeSpinners.braille
  const frame = spinner.frames[tick % spinner.frames.length] ?? '⠋'

  useEffect(() => {
    const id = setInterval(() => setTick(n => n + 1), Math.max(LOADER_TICK_MS, spinner.interval))

    return () => clearInterval(id)
  }, [spinner.interval])

  return (
    <Text color={t.color.muted} wrap="truncate">
      <Text color={t.color.accent}>{frame}</Text> {label}
    </Text>
  )
}

export function ArtLines({ lines }: { lines: Line[] }) {
  return (
    <Box flexDirection="column" height={lines.length} opaque width={artWidth(lines)}>
      {lines.map((line, i) => (
        <Text key={i} wrap="truncate-end">
          {line.map(([c, text], j) => (
            <Text color={c || undefined} key={j}>
              {text}
            </Text>
          ))}
        </Text>
      ))}
    </Box>
  )
}

// Responsive Banner: full art → compact rule → text → hidden.
//
// Terminals can't scale glyphs, so "responsive" means picking a layout that
// fits the available columns. Thresholds are picked so each tier reads
// comfortably without forcing wrap or truncation drift on box-drawing edges.
const TAG_FULL = 'Raygent · operator console'
const TAG_MID = 'operator console'
const TAG_TINY = 'Raygent'
const HIDE_BELOW = 34
const COMPACT_FROM = 58

const clip = (s: string, w: number) =>
  w <= 0 ? '' : s.length > w ? `${s.slice(0, Math.max(0, w - 1))}…` : s

const centerIn = (s: string, w: number) => {
  const f = clip(s, w)
  const slack = Math.max(0, w - f.length)
  const left = slack >> 1

  return `${' '.repeat(left)}${f}${' '.repeat(slack - left)}`
}

const ruleIn = (label: string, w: number) => {
  const f = clip(label, Math.max(1, w - 4))
  const slack = Math.max(0, w - f.length - 2)
  const left = slack >> 1

  return `${'─'.repeat(left)} ${f} ${'─'.repeat(slack - left)}`
}

function CompactBanner({ cols, t }: { cols: number; t: Theme }) {
  // -4 keeps a margin so exact-edge rows don't trip terminal pending-wrap.
  const w = Math.max(28, cols - 4)

  return (
    <Box flexDirection="column" height={3} marginBottom={1} opaque width={w}>
      <Text bold color={t.color.primary}>{ruleIn(t.brand.name, w)}</Text>
      <Text color={t.color.muted}>{centerIn(TAG_FULL, w)}</Text>
      <Text color={t.color.primary}>{'─'.repeat(w)}</Text>
    </Box>
  )
}

export function Banner({ maxWidth, t }: { maxWidth?: number; t: Theme }) {
  const term = useStdout().stdout?.columns ?? 80
  const cols = Math.max(1, Math.min(term, maxWidth ?? term))

  if (cols < HIDE_BELOW) {
    return null
  }

  const logoLines = logo(t.color, t.bannerLogo || undefined)
  const logoW = t.bannerLogo ? artWidth(logoLines) : LOGO_WIDTH

  if (cols >= logoW + 2) {
    return (
      <Box flexDirection="column" marginBottom={1}>
        <ArtLines lines={logoLines} />
        <Text color={t.color.muted} wrap="truncate-end">
          {t.brand.icon} {TAG_FULL}
        </Text>
      </Box>
    )
  }

  if (cols >= COMPACT_FROM) {
    return <CompactBanner cols={cols} t={t} />
  }

  const name = cols >= 52 ? t.brand.name : (t.brand.name.split(' ')[0] ?? t.brand.name)
  const tag = cols >= 64 ? TAG_FULL : cols >= 46 ? TAG_MID : TAG_TINY

  return (
    <Box flexDirection="column" marginBottom={1}>
      <Text bold color={t.color.primary} wrap="truncate-end">{t.brand.icon} {name}</Text>
      <Text color={t.color.muted} wrap="truncate-end">{t.brand.icon} {tag}</Text>
    </Box>
  )
}

// ── Collapsible helpers ──────────────────────────────────────────────

function CollapseToggle({
  count,
  open,
  suffix,
  t,
  title,
  onToggle
}: {
  count?: number
  open: boolean
  suffix?: string
  t: Theme
  title: string
  onToggle: () => void
}) {
  return (
    <Box onClick={onToggle}>
      <Text color={t.color.accent}>{open ? '▾ ' : '▸ '}</Text>
      <Text bold color={t.color.accent}>
        {title}
      </Text>
      {typeof count === 'number' ? (
        <Text color={t.color.muted}> ({count})</Text>
      ) : null}
      {suffix ? (
        <Text color={t.color.muted}> {suffix}</Text>
      ) : null}
    </Box>
  )
}

// ── SessionPanel ─────────────────────────────────────────────────────

const SKILLS_MAX = 8
const TOOLSETS_MAX = 8

export function SessionPanel({ info, maxWidth, sid, t }: SessionPanelProps) {
  const term = useStdout().stdout?.columns ?? 100
  const cols = Math.max(20, Math.min(term, maxWidth ?? term))
  const maxHeroWidth = Math.max(0, Math.floor(cols * 0.4) - 4)
  const heroLines = hero(t.color, t.bannerHero || undefined, maxHeroWidth)
  const leftW = Math.min((artWidth(heroLines) || HERO_WIDTH) + 4, Math.floor(cols * 0.4))
  const wide = cols >= 90 && leftW + 40 < cols
  const w = Math.max(20, wide ? cols - leftW - 14 : cols - 12)
  const lineBudget = Math.max(12, w - 2)
  const strip = (s: string) => (s.endsWith('_tools') ? s.slice(0, -6) : s)

  // ── Local collapse state for each section ──
  const [toolsOpen, setToolsOpen] = useState(true)
  const [skillsOpen, setSkillsOpen] = useState(false)
  const [systemOpen, setSystemOpen] = useState(false)
  const [mcpOpen, setMcpOpen] = useState(false)

  const truncLine = (pfx: string, items: string[]) => {
    let line = ''
    let shown = 0

    for (const item of [...items].sort()) {
      const next = line ? `${line}, ${item}` : item

      if (pfx.length + next.length > lineBudget) {
        return line ? `${line}, …+${items.length - shown}` : `${item}, …`
      }

      line = next
      shown++
    }

    return line
  }

  // ── Collapsible skills section ──
  const skillEntries = Object.entries(info.skills).sort()
  const skillsTotal = flat(info.skills).length
  const skillsCatCount = skillEntries.length

  const skillsBody = () => {
    if (info.lazy && skillEntries.length === 0) {
      return <InlineLoader label="scanning skills" t={t} />
    }

    const shown = skillEntries.slice(0, SKILLS_MAX)
    const overflow = skillEntries.length - SKILLS_MAX

    return (
      <>
        {shown.map(([k, vs]) => (
          <Text key={k} wrap="truncate">
            <Text color={t.color.muted}>{strip(k)}: </Text>
            <Text color={t.color.text}>{truncLine(strip(k) + ': ', vs)}</Text>
          </Text>
        ))}
        {overflow > 0 && (
          <Text color={t.color.muted}>(and {overflow} more categories…)</Text>
        )}
      </>
    )
  }

  // ── Collapsible tools section ──
  const toolEntries = Object.entries(info.tools).sort()
  const toolInventoryKnown = info.tool_inventory?.available === true
  const observedToolCount = toolInventoryKnown && typeof info.tool_inventory?.count === 'number'
    ? Math.max(0, Math.trunc(info.tool_inventory.count))
    : null
  const toolsTotal = observedToolCount ?? flat(info.tools).length
  const toolFooter =
    toolsTotal > 0
      ? plural(toolsTotal, 'tool')
      : sessionSupportsWorkspaceRuntimeTools(info)
        ? toolInventoryKnown
          ? '0 tools'
          : 'tools pending'
        : '0 tools'
  const presetName = presetDisplayName(info.runtime_profile?.preset)
  const presetLines = presetCapabilityLines(info)
  const presetToolLines = presetToolFallbackLines(info)
  const toolInventoryWarning = info.tool_inventory?.warning?.trim()
  const workspaceCapability = info.workspace_capabilities
  const workspaceCapabilityLinesForInfo = workspaceCapabilityLines(info)
  const workspaceLines = workspaceProfileLines(info)

  // MCP headline counts *connected* servers, not configured-but-disabled ones,
  // so it matches the classic CLI banner (`sum(s.connected)` in
  // raygent_cli/banner.py) and the "connected" label on the collapse toggle.
  const mcpServers = info.mcp_servers ?? []
  const mcpConnected = mcpServers.filter(s => s.connected).length

  const toolsBody = () => {
    const shown = toolEntries.slice(0, TOOLSETS_MAX)
    const overflow = toolEntries.length - TOOLSETS_MAX

    if (shown.length === 0) {
      return (
        <>
          {presetToolLines.map(line => (
            <Text color={line.includes('pending') || line.includes('unavailable') ? t.color.muted : t.color.text} key={line} wrap="truncate">
              {line}
            </Text>
          ))}
          {toolInventoryWarning && (
            <Text color={t.color.muted} wrap="wrap">warning: {toolInventoryWarning}</Text>
          )}
        </>
      )
    }

    return (
      <>
        {shown.map(([k, vs]) => (
          <Text key={k} wrap="truncate">
            <Text color={t.color.muted}>{strip(k)}: </Text>
            <Text color={t.color.text}>{truncLine(strip(k) + ': ', vs)}</Text>
          </Text>
        ))}
        {overflow > 0 && (
          <Text color={t.color.muted}>(and {overflow} more toolsets…)</Text>
        )}
        {toolInventoryWarning && (
          <Text color={t.color.muted} wrap="wrap">warning: {toolInventoryWarning}</Text>
        )}
      </>
    )
  }

  // ── Collapsible MCP section ──
  const mcpBody = () => (
    <>
      {(info.mcp_servers ?? []).map(s => (
        <Text key={s.name} wrap="truncate">
          <Text color={t.color.muted}>{`  ${s.name} `}</Text>
          <Text color={t.color.muted}>{`[${s.transport}]`}</Text>
          <Text color={t.color.muted}>: </Text>
          {s.connected ? (
            <Text color={t.color.text}>
              {s.tools} tool{s.tools === 1 ? '' : 's'}
            </Text>
          ) : s.disabled || s.status === 'disabled' ? (
            <Text color={t.color.muted}>disabled</Text>
          ) : s.status === 'connecting' ? (
            <Text color={t.color.warn}>connecting</Text>
          ) : s.status === 'configured' ? (
            <Text color={t.color.muted}>configured</Text>
          ) : (
            <Text color={t.color.error}>failed</Text>
          )}
        </Text>
      ))}
    </>
  )

  // ── System prompt body ──
  const sysPromptLen = (info.system_prompt ?? '').length

  const systemBody = () => {
    if (sysPromptLen === 0) {
      return <Text color={t.color.muted}>No system prompt loaded.</Text>
    }

    return (
      <Text color={t.color.muted}>
        {info.system_prompt}
      </Text>
    )
  }

  const sessionMeta = () => (
    <>
      <Text color={t.color.accent} wrap="truncate-end">
        {info.model.split('/').pop()}
      </Text>
      <Text color={t.color.muted} wrap="truncate-end">
        {info.cwd || process.cwd()}
      </Text>
      {sid && (
        <Text wrap="truncate-end">
          <Text color={t.color.sessionLabel}>Session: </Text>
          <Text color={t.color.sessionBorder}>{sid}</Text>
        </Text>
      )}
    </>
  )

  return (
    <Box borderColor={t.color.border} borderStyle="round" marginBottom={1} paddingX={2} paddingY={1}>
      {wide && (
        <Box flexDirection="column" marginRight={2} width={leftW}>
          <ArtLines lines={heroLines} />
        </Box>
      )}

      <Box flexDirection="column" minHeight={wide ? heroLines.length : undefined} width={w}>
        {wide ? (
          info.version || info.release_date ? (
            <Box justifyContent="center" marginBottom={1}>
              <Text bold color={t.color.primary}>
                {info.version ? `v${info.version}` : ''}
                {info.release_date ? ` (${info.release_date})` : ''}
              </Text>
            </Box>
          ) : null
        ) : (
          // Narrow layout hides the hero column; surface model/cwd/session
          // here so they aren't lost.
          <Box flexDirection="column" marginBottom={1}>
            {sessionMeta()}
          </Box>
        )}

        {presetName && (
          <Box flexDirection="column" marginTop={1}>
            <Text bold color={t.color.accent}>
              Raygent Preset
            </Text>
            <Text color={t.color.text} wrap="truncate">
              {presetName}
            </Text>
            {presetLines.map(line => (
              <Text color={line.startsWith('staged:') ? t.color.muted : t.color.label} key={line} wrap="truncate">
                {line}
              </Text>
            ))}
          </Box>
        )}

        {workspaceLines.length > 0 && (
          <Box flexDirection="column" marginTop={1}>
            <Text bold color={info.workspace_profile?.valid === false ? t.color.error : t.color.accent}>
              Workspace Profile
            </Text>
            {workspaceLines.map(line => (
              <Text
                color={
                  line.startsWith('error:')
                    ? t.color.error
                    : line.startsWith('warning:')
                      ? t.color.warn
                      : t.color.label
                }
                key={line}
                wrap="truncate"
              >
                {line}
              </Text>
            ))}
          </Box>
        )}

        {workspaceCapabilityLinesForInfo.length > 0 && (
          <Box flexDirection="column" marginTop={1}>
            <Text bold color={workspaceCapability?.valid === false ? t.color.error : t.color.accent}>
              Workspace Capabilities
            </Text>
            {workspaceCapabilityLinesForInfo.map(line => (
              <Text
                color={
                  line.startsWith('error:')
                    ? t.color.error
                    : line.startsWith('warning:')
                      ? t.color.warn
                      : line.includes('slash commands only') ||
                          line.includes('runtime unavailable') ||
                          line.includes('no tools in this session')
                        ? t.color.muted
                        : t.color.label
                }
                key={line}
                wrap="truncate"
              >
                {line}
              </Text>
            ))}
          </Box>
        )}

        {/* ── Tools (expanded by default) ── */}
        <Box flexDirection="column" marginTop={1}>
          <CollapseToggle
            onToggle={() => setToolsOpen(v => !v)}
            open={toolsOpen}
            t={t}
            title="Available Tools"
          />
          {toolsOpen && toolsBody()}
        </Box>

        {/* ── Skills (collapsed by default) ── */}
        <Box flexDirection="column" marginTop={1}>
          <CollapseToggle
            count={skillsTotal}
            onToggle={() => setSkillsOpen(v => !v)}
            open={skillsOpen}
            suffix={skillsCatCount > 0 ? `in ${skillsCatCount} categor${skillsCatCount === 1 ? 'y' : 'ies'}` : undefined}
            t={t}
            title="Available Skills"
          />
          {skillsOpen && skillsBody()}
        </Box>

        {/* ── System Prompt (collapsed by default) ── */}
        {sysPromptLen > 0 && (
          <Box flexDirection="column" marginTop={1}>
            <CollapseToggle
              onToggle={() => setSystemOpen(v => !v)}
              open={systemOpen}
              suffix={`— ${sysPromptLen.toLocaleString()} chars`}
              t={t}
              title="System Prompt"
            />
            {systemOpen && systemBody()}
          </Box>
        )}

        {/* ── MCP Servers (collapsed by default) ── */}
        {mcpServers.length > 0 && (
          <Box flexDirection="column" marginTop={1}>
            <CollapseToggle
              count={mcpConnected}
              onToggle={() => setMcpOpen(v => !v)}
              open={mcpOpen}
              suffix="connected"
              t={t}
              title="MCP Servers"
            />
            {mcpOpen && mcpBody()}
          </Box>
        )}

        {wide && <Box flexGrow={1} />}

        <Text />

        <Text color={t.color.text}>
          {toolFooter}{' · '}
          {skillsTotal} skills
          {mcpConnected ? ` · ${mcpConnected} MCP` : ''}
          {' · '}
          <Text color={t.color.muted}>/help for commands</Text>
        </Text>

        {typeof info.update_behind === 'number' && info.update_behind > 0 && (
          <Text bold color={t.color.warn}>
            ! {info.update_behind} {info.update_behind === 1 ? 'commit' : 'commits'} behind
            <Text bold={false} color={t.color.warn} dimColor>
              {' '}
              - run{' '}
            </Text>
            <Text bold color={t.color.warn}>
              {info.update_command || 'raygent update'}
            </Text>
            <Text bold={false} color={t.color.warn} dimColor>
              {' '}
              to update
            </Text>
          </Text>
        )}

        {wide && (
          <Box flexDirection="column" marginTop={1}>
            {sessionMeta()}
          </Box>
        )}
      </Box>
    </Box>
  )
}

export function Panel({ sections, t, title }: PanelProps) {
  return (
    <Box borderColor={t.color.border} borderStyle="round" flexDirection="column" paddingX={2} paddingY={1}>
      <Box justifyContent="center" marginBottom={1}>
        <Text bold color={t.color.primary}>
          {title}
        </Text>
      </Box>

      {sections.map((sec, si) => (
        <Box flexDirection="column" key={si} marginTop={si > 0 ? 1 : 0}>
          {sec.title && (
            <Text bold color={t.color.accent}>
              {sec.title}
            </Text>
          )}

          {sec.rows?.map(([k, v], ri) => (
            <Text key={ri} wrap="truncate">
              <Text color={t.color.muted}>{k.padEnd(20)}</Text>
              <Text color={t.color.text}>{v}</Text>
            </Text>
          ))}

          {sec.items?.map((item, ii) => (
            <Text color={t.color.text} key={ii} wrap="truncate">
              {item}
            </Text>
          ))}

          {sec.text && <Text color={t.color.muted}>{sec.text}</Text>}
        </Box>
      ))}
    </Box>
  )
}

interface PanelProps {
  sections: PanelSection[]
  t: Theme
  title: string
}

interface SessionPanelProps {
  info: SessionInfo
  maxWidth?: number
  sid?: string | null
  t: Theme
}
