import { Box, Text, useStdout } from '@raygent/ink'

import { hero, logo } from '../banner.js'
import { presetDisplayName } from '../domain/sessionInspector.js'
import type { Theme } from '../theme.js'
import type { SessionInfo } from '../types.js'

import { ArtLines } from './branding.js'

export const MIN_SHELL_COLUMNS = 40

export type ShellTier = 'compact' | 'minimum' | 'narrow' | 'wide'

export const shellTier = (columns: number): ShellTier => {
  const cols = Math.max(1, Math.floor(columns || 1))

  if (cols < MIN_SHELL_COLUMNS) {
    return 'minimum'
  }

  if (cols < 60) {
    return 'narrow'
  }

  return cols < 100 ? 'compact' : 'wide'
}

const shortModel = (model?: string) =>
  String(model ?? '')
    .split('/')
    .pop()
    ?.replace(/^claude[-_]/, '')
    .replace(/^anthropic[-_]/, '')
    .replace(/[-_]/g, ' ')
    .trim() ?? ''

const shortSession = (sid: null | string, title: string) => {
  const named = title.trim()

  if (named) {
    return named
  }

  if (!sid) {
    return ''
  }

  return sid.length > 12 ? `…${sid.slice(-8)}` : sid
}

export interface IdentityRailContent {
  left: string
  right: string
  tier: ShellTier
}

export const identityRailContent = ({
  cols,
  cwdLabel,
  info,
  sessionTitle,
  sid,
  theme
}: {
  cols: number
  cwdLabel: string
  info: null | SessionInfo
  sessionTitle: string
  sid: null | string
  theme: Theme
}): IdentityRailContent => {
  const tier = shellTier(cols)
  const product = `${theme.glyph.product} ${theme.brand.name}`
  const model = shortModel(info?.model)

  if (tier === 'minimum') {
    return { left: product, right: '', tier }
  }

  if (tier === 'narrow') {
    return { left: product, right: model, tier }
  }

  const session = shortSession(sid, sessionTitle)
  const preset = presetDisplayName(info?.runtime_profile?.preset)
  const left = [product, session, preset].filter(Boolean).join(' · ')
  const right = tier === 'wide' ? [cwdLabel, model].filter(Boolean).join(' · ') : [model, cwdLabel].filter(Boolean).join(' · ')

  return { left, right, tier }
}

export function IdentityRail({
  cols,
  cwdLabel,
  info,
  onInspect,
  sessionTitle,
  sid,
  t
}: {
  cols: number
  cwdLabel: string
  info: null | SessionInfo
  onInspect: () => void
  sessionTitle: string
  sid: null | string
  t: Theme
}) {
  const content = identityRailContent({ cols, cwdLabel, info, sessionTitle, sid, theme: t })

  return (
    <Box flexDirection="row" flexShrink={0} height={1} onClick={onInspect} overflow="hidden" paddingX={1}>
      <Text bold color={t.color.primary} wrap="truncate-end">
        {content.left}
      </Text>
      <Box flexGrow={1} minWidth={1} />
      {content.right ? (
        <Text color={t.color.muted} wrap="truncate-start">
          {content.right}
        </Text>
      ) : null}
    </Box>
  )
}

export type IdleArtworkMode = 'full' | 'none' | 'wordmark'

export const idleArtworkMode = (columns: number, rows: number): IdleArtworkMode => {
  const cols = Math.max(1, Math.floor(columns || 1))
  const height = Math.max(1, Math.floor(rows || 1))

  if (cols >= 100 && height >= 28) {
    return 'full'
  }

  if (cols >= 68 && height >= 16) {
    return 'wordmark'
  }

  return 'none'
}

export function IdleWorkspace({ cols, rows, t }: { cols: number; rows?: number; t: Theme }) {
  const terminalRows = useStdout().stdout?.rows ?? 24
  const mode = idleArtworkMode(cols, rows ?? terminalRows)

  if (mode === 'none') {
    return <Box flexGrow={1} />
  }

  const logoLines = logo(t.color)
  const heroLines = hero(t.color, cols >= 136 ? 64 : 48)

  return (
    <Box alignItems="center" flexDirection="column" flexGrow={1} justifyContent="center" overflow="hidden" paddingX={1}>
      <ArtLines lines={logoLines} />
      {mode === 'full' ? (
        <Box marginTop={1}>
          <ArtLines lines={heroLines} />
        </Box>
      ) : null}
    </Box>
  )
}

export const minimumWidthNoticeLines = (columns: number): [string, string] => {
  const cols = Math.max(1, Math.floor(columns || 1))

  return cols >= 24
    ? ['Raygent · terminal too narrow', `${MIN_SHELL_COLUMNS} columns required · ${cols} available`]
    : ['Raygent', `Need ${MIN_SHELL_COLUMNS} cols · ${cols}`]
}

export function MinimumWidthNotice({ cols, t }: { cols: number; t: Theme }) {
  const [title, detail] = minimumWidthNoticeLines(cols)

  return (
    <Box flexDirection="column" overflow="hidden" paddingX={1}>
      <Text bold color={t.color.primary} wrap="truncate-end">
        {title}
      </Text>
      <Text color={t.color.muted} wrap="truncate-end">
        {detail}
      </Text>
    </Box>
  )
}
