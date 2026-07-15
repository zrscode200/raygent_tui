import { Box, Text } from '@raygent/ink'
import type { ReactNode } from 'react'

import type { Theme } from '../theme.js'

export type SurfaceTone = 'default' | 'danger' | 'warning'

const toneColor = (t: Theme, tone: SurfaceTone) =>
  tone === 'danger' ? t.color.error : tone === 'warning' ? t.color.warn : t.color.border

export function ModalFrame({ children, context, footer, t, title, tone = 'default' }: SurfaceFrameProps) {
  const color = toneColor(t, tone)

  return (
    <Box borderColor={color} borderStyle="round" flexDirection="column" paddingX={1}>
      <Text bold color={color} wrap="truncate-end">
        {title}
      </Text>
      {context ? (
        <Text color={t.color.muted} wrap="truncate-end">
          {context}
        </Text>
      ) : null}
      <Box flexDirection="column" flexGrow={1} flexShrink={1} minHeight={0}>
        {children}
      </Box>
      {footer ? (
        <Text color={t.color.muted} wrap="truncate-end">
          {footer}
        </Text>
      ) : null}
    </Box>
  )
}

export function PopoverFrame({ children, footer, t, title }: Omit<SurfaceFrameProps, 'context' | 'tone'>) {
  return (
    <Box
      alignSelf="flex-start"
      borderColor={t.color.border}
      borderStyle="round"
      flexDirection="column"
      marginTop={1}
      opaque
      paddingX={1}
    >
      {title ? (
        <Text bold color={t.color.accent} wrap="truncate-end">
          {title}
        </Text>
      ) : null}
      {children}
      {footer ? (
        <Text color={t.color.muted} wrap="truncate-end">
          {footer}
        </Text>
      ) : null}
    </Box>
  )
}

export function WorkspaceFrame({ children, context, footer, t, title }: SurfaceFrameProps) {
  return (
    <Box alignItems="stretch" flexDirection="column" flexGrow={1} minHeight={0} paddingX={1}>
      <Text wrap="truncate-end">
        <Text bold color={t.color.primary}>
          {title}
        </Text>
        {context ? <Text color={t.color.muted}>   {context}</Text> : null}
      </Text>
      <Box flexDirection="column" flexGrow={1} flexShrink={1} minHeight={0}>
        {children}
      </Box>
      {footer ? (
        <Text color={t.color.muted} wrap="truncate-end">
          {footer}
        </Text>
      ) : null}
    </Box>
  )
}

export const focusAppearance = (t: Theme, focused: boolean, disabledReason?: string) => ({
  backgroundColor: focused ? t.color.selectionBg : undefined,
  color: disabledReason ? t.color.label : focused ? t.color.text : t.color.muted,
  marker: focused ? t.glyph.focus : ' '
})

export function FocusText({
  children,
  disabledReason,
  focused,
  t,
  wrap = 'truncate-end'
}: {
  children: ReactNode
  disabledReason?: string
  focused: boolean
  t: Theme
  wrap?: 'truncate' | 'truncate-end' | 'truncate-middle' | 'truncate-start' | 'wrap'
}) {
  const appearance = focusAppearance(t, focused, disabledReason)

  return (
    <Text
      backgroundColor={appearance.backgroundColor}
      bold={focused}
      color={appearance.color}
      wrap={wrap}
    >
      <Text color={focused ? t.color.accent : appearance.color}>{appearance.marker} </Text>
      {children}
      {disabledReason ? <Text color={t.color.label}> · disabled: {disabledReason}</Text> : null}
    </Text>
  )
}

export const overflowRailCells = (total: number, visible: number, offset: number) => {
  const count = Math.max(0, Math.floor(total || 0))
  const viewport = Math.max(1, Math.floor(visible || 1))

  if (count <= viewport) {
    return []
  }

  const thumb = Math.max(1, Math.min(viewport, Math.round((viewport * viewport) / count)))
  const travel = Math.max(0, viewport - thumb)
  const maxOffset = Math.max(1, count - viewport)
  const start = Math.max(0, Math.min(travel, Math.round((Math.max(0, offset) / maxOffset) * travel)))

  return Array.from({ length: viewport }, (_, index) => (index >= start && index < start + thumb ? '█' : '│'))
}

export function OverflowRail({ offset, t, total, visible }: { offset: number; t: Theme; total: number; visible: number }) {
  const cells = overflowRailCells(total, visible, offset)

  if (!cells.length) {
    return null
  }

  return (
    <Box flexDirection="column" flexShrink={0} marginLeft={1}>
      {cells.map((cell, index) => (
        <Text color={cell === '█' ? t.color.accent : t.color.border} key={index}>
          {cell}
        </Text>
      ))}
    </Box>
  )
}

interface SurfaceFrameProps {
  children: ReactNode
  context?: ReactNode
  footer?: ReactNode
  t: Theme
  title: ReactNode
  tone?: SurfaceTone
}
