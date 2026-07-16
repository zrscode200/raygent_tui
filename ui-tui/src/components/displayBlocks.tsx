import { useStore } from '@nanostores/react'
import { Box, NoSelect, Text } from '@raygent/ink'
import { memo, type ReactNode, useEffect, useMemo } from 'react'

import { $displayState } from '../app/displayStore.js'
import {
  $inspectionState,
  setInspectionRowOpen
} from '../app/inspectionStore.js'
import { $uiState } from '../app/uiStore.js'
import {
  capabilityLabel,
  capabilityReasonLabel,
  displayToolHeadline,
  displayToolStatus,
  formatDisplayDuration
} from '../content/displayVoice.js'
import { sectionMode } from '../domain/details.js'
import type {
  DisplayBlock,
  DisplayChildBlock,
  DisplayGapBlock,
  DisplayIssue,
  DisplayReasoningBlock,
  DisplayToolBlock
} from '../domain/display.js'
import { isInlineDisplayBlock } from '../domain/displayTimeline.js'
import {
  childBlockHasDetails,
  inspectionBlockId,
  inspectionCapabilitiesId,
  inspectionContextId,
  toolBlockHasDetails
} from '../domain/inspection.js'
import { compactPreview } from '../lib/text.js'
import type { Theme } from '../theme.js'
import type { DetailsMode, SectionVisibility, SessionInfo } from '../types.js'

import { Md } from './markdown.js'

const toneColor = (tone: 'active' | 'error' | 'pending' | 'success' | 'warning', t: Theme) => {
  if (tone === 'active') {
    return t.color.primary
  }

  if (tone === 'success') {
    return t.color.ok
  }

  if (tone === 'warning') {
    return t.color.warn
  }

  if (tone === 'error') {
    return t.color.error
  }

  return t.color.muted
}

const detailModeOpen = (
  section: 'thinking' | 'tools',
  detailsMode: DetailsMode,
  sections: SectionVisibility | undefined,
  commandOverride: boolean
) => sectionMode(section, detailsMode, sections, commandOverride) === 'expanded'

const useDisclosureOpen = (id: string, desiredOpen: boolean) => {
  const state = useStore($inspectionState)
  const open = state.open[id] ?? desiredOpen

  useEffect(() => setInspectionRowOpen(id, desiredOpen), [desiredOpen, id])

  return { open, toggle: () => setInspectionRowOpen(id, !open) }
}

function DisclosureRow({
  children,
  duration,
  glyph,
  glyphColor,
  indent = 0,
  inspectionId,
  onToggle,
  open,
  t
}: {
  children: ReactNode
  duration?: string
  glyph: string
  glyphColor: string
  indent?: number
  inspectionId?: string
  onToggle?: () => void
  open?: boolean
  t: Theme
}) {
  const inspection = useStore($inspectionState)
  const selected = Boolean(inspectionId && inspection.active && inspection.selectedId === inspectionId)

  return (
    <Box marginLeft={indent} onClick={onToggle}>
      {inspectionId ? (
        <NoSelect flexShrink={0} fromLeftEdge width={2}>
          <Text bold={selected} color={selected ? t.color.accent : t.color.muted}>
            {selected ? '› ' : '  '}
          </Text>
        </NoSelect>
      ) : null}
      <NoSelect flexShrink={0} fromLeftEdge width={2}>
        <Text color={glyphColor}>{glyph} </Text>
      </NoSelect>
      {onToggle ? (
        <NoSelect flexShrink={0} fromLeftEdge width={2}>
          <Text color={t.color.accent}>{open ? '▾ ' : '▸ '}</Text>
        </NoSelect>
      ) : null}
      <Box flexGrow={1}>
        <Text bold={selected} color={t.color.text} wrap="wrap-trim">
          {children}
        </Text>
      </Box>
      {duration ? (
        <NoSelect flexShrink={0} justifyContent="flex-end" width={8}>
          <Text color={t.color.muted} dim>
            {duration}
          </Text>
        </NoSelect>
      ) : null}
    </Box>
  )
}

const fieldValue = (value: DisplayToolBlock['fields'][number]['value']) =>
  Array.isArray(value) ? value.map(item => String(item)).join(', ') : String(value)

function DetailLine({ children, t }: { children: ReactNode; t: Theme }) {
  return (
    <Box marginLeft={4}>
      <NoSelect flexShrink={0} fromLeftEdge width={2}>
        <Text color={t.color.border}>│ </Text>
      </NoSelect>
      <Text color={t.color.muted} wrap="wrap-trim">
        {children}
      </Text>
    </Box>
  )
}

function ToolDetails({ block, cols, t }: { block: DisplayToolBlock; cols: number; t: Theme }) {
  return (
    <Box flexDirection="column">
      {block.fields.map(field => (
        <DetailLine key={`${field.name}:${field.provenance}`} t={t}>
          {field.name.replaceAll('_', ' ')}: {fieldValue(field.value)} · {field.provenance.replaceAll('_', ' ')}
        </DetailLine>
      ))}
      {block.targets.map((target, index) => (
        <DetailLine key={`${target.kind}:${target.identity}:${index}`} t={t}>
          target: {target.identity}
          {target.outside_workspace ? ' · outside workspace' : ''}
        </DetailLine>
      ))}
      {block.result ? (
        <DetailLine t={t}>
          result: {compactPreview(block.result.text, Math.max(40, cols - 16))}
          {block.result.truncated ? ' · truncated' : ''}
        </DetailLine>
      ) : null}
      {block.unavailable.map((item, index) => (
        <DetailLine key={`${item.field ?? 'fact'}:${item.reason}:${index}`} t={t}>
          {item.field?.replaceAll('_', ' ') ?? 'detail'} unavailable · {item.reason.replaceAll('_', ' ')}
        </DetailLine>
      ))}
      {block.mutations.map((mutation, index) => (
        <Box flexDirection="column" key={`${mutation.target.identity}:${mutation.operation}:${index}`}>
          <DetailLine t={t}>
            {mutation.operation} {mutation.target.identity} · +{mutation.added_lines} -{mutation.removed_lines}
          </DetailLine>
          {mutation.diff ? (
            <Box marginLeft={6} width={Math.max(20, cols - 10)}>
              <Md
                cols={Math.max(20, cols - 10)}
                compact
                t={t}
                text={`\`\`\`diff\n${mutation.diff.text}\n\`\`\``}
              />
            </Box>
          ) : null}
        </Box>
      ))}
    </Box>
  )
}

function ToolRow({
  block,
  cols,
  commandOverride,
  detailsMode,
  indent = 0,
  sections,
  t
}: {
  block: DisplayToolBlock
  cols: number
  commandOverride: boolean
  detailsMode: DetailsMode
  indent?: number
  sections?: SectionVisibility
  t: Theme
}) {
  const desiredOpen = detailModeOpen('tools', detailsMode, sections, commandOverride)
  const inspectionId = inspectionBlockId(block.key)
  const { open, toggle } = useDisclosureOpen(inspectionId, desiredOpen)
  const status = displayToolStatus(block)
  const headline = displayToolHeadline(block)
  const hasDetails = toolBlockHasDetails(block)

  return (
    <Box flexDirection="column">
      <DisclosureRow
        duration={headline.duration}
        glyph={status.glyph}
        glyphColor={toneColor(status.tone, t)}
        indent={indent}
        inspectionId={hasDetails ? inspectionId : undefined}
        onToggle={hasDetails ? toggle : undefined}
        open={open}
        t={t}
      >
        {headline.summary}
        {headline.outcome ? <Text color={t.color.muted}> · {headline.outcome}</Text> : null}
      </DisclosureRow>
      {open && hasDetails ? <ToolDetails block={block} cols={cols - indent} t={t} /> : null}
    </Box>
  )
}

function ContextGroup({
  blocks,
  cols,
  commandOverride,
  detailsMode,
  sections,
  t
}: {
  blocks: DisplayToolBlock[]
  cols: number
  commandOverride: boolean
  detailsMode: DetailsMode
  sections?: SectionVisibility
  t: Theme
}) {
  const desiredOpen = detailModeOpen('tools', detailsMode, sections, commandOverride)
  const inspectionId = inspectionContextId(blocks.map(block => block.key))
  const { open, toggle } = useDisclosureOpen(inspectionId, desiredOpen)
  const active = blocks.some(block => block.stage !== 'settled')
  const failed = blocks.some(block => block.stage === 'settled' && block.status !== 'completed')

  const duration = blocks.every(block => block.durationMs !== undefined)
    ? formatDisplayDuration(blocks.reduce((sum, block) => sum + (block.durationMs ?? 0), 0))
    : undefined

  return (
    <Box flexDirection="column">
      <DisclosureRow
        duration={duration}
        glyph={failed ? '!' : active ? '●' : '✓'}
        glyphColor={toneColor(failed ? 'warning' : active ? 'active' : 'success', t)}
        inspectionId={inspectionId}
        onToggle={toggle}
        open={open}
        t={t}
      >
        {active ? 'Gathering context' : 'Gathered context'} ({blocks.length})
      </DisclosureRow>
      {open
        ? blocks.map(block => (
            <ToolRow
              block={block}
              cols={cols}
              commandOverride={commandOverride}
              detailsMode="collapsed"
              indent={2}
              key={block.key}
              sections={sections}
              t={t}
            />
          ))
        : null}
    </Box>
  )
}

function ReasoningRow({
  block,
  cols,
  commandOverride,
  detailsMode,
  sections,
  t,
  unavailableReason
}: {
  block: DisplayReasoningBlock
  cols: number
  commandOverride: boolean
  detailsMode: DetailsMode
  sections?: SectionVisibility
  t: Theme
  unavailableReason?: string
}) {
  const desiredOpen = block.stage === 'active' || detailModeOpen('thinking', detailsMode, sections, commandOverride)
  const inspectionId = inspectionBlockId(block.key)
  const { open, toggle } = useDisclosureOpen(inspectionId, desiredOpen)

  return (
    <Box flexDirection="column">
      <DisclosureRow
        glyph={block.stage === 'active' ? '●' : block.status === 'completed' ? '✓' : '!'}
        glyphColor={toneColor(block.stage === 'active' ? 'active' : block.status === 'completed' ? 'success' : 'warning', t)}
        inspectionId={inspectionId}
        onToggle={toggle}
        open={open}
        t={t}
      >
        Thinking
        {block.stage === 'settled' && block.status ? <Text color={t.color.muted}> · {block.status}</Text> : null}
      </DisclosureRow>
      {open ? (
        block.text ? (
          <Box marginLeft={4} width={Math.max(20, cols - 6)}>
            <Text color={t.color.muted} wrap="wrap-trim">
              {block.text}
            </Text>
          </Box>
        ) : (
          <DetailLine t={t}>
            {block.stage === 'active'
              ? 'waiting for displayable reasoning'
              : block.replayed
                ? `text unavailable after restart${unavailableReason ? ` · ${unavailableReason.replaceAll('_', ' ')}` : ''}`
                : 'no displayable reasoning text'}
          </DetailLine>
        )
      ) : null}
    </Box>
  )
}

function ChildRow({ block, t }: { block: DisplayChildBlock; t: Theme }) {
  const inspectionId = inspectionBlockId(block.key)
  const { open, toggle } = useDisclosureOpen(inspectionId, block.stage !== 'settled')
  const duration = formatDisplayDuration(block.durationMs)
  const failed = block.stage === 'settled' && block.status !== 'completed'
  const hasDetails = childBlockHasDetails(block)

  return (
    <Box flexDirection="column">
      <DisclosureRow
        duration={duration}
        glyph={block.stage !== 'settled' ? '●' : failed ? '!' : '✓'}
        glyphColor={toneColor(block.stage !== 'settled' ? 'active' : failed ? 'warning' : 'success', t)}
        indent={Math.min(2, block.scope.depth) * 2}
        inspectionId={hasDetails ? inspectionId : undefined}
        onToggle={hasDetails ? toggle : undefined}
        open={open}
        t={t}
      >
        {block.stage === 'settled' ? 'Child completed' : 'Child running'} · {block.name}
        {block.status && block.status !== 'completed' ? <Text color={t.color.muted}> · {block.status}</Text> : null}
      </DisclosureRow>
      {open && block.goal ? <DetailLine t={t}>goal: {block.goal.text}</DetailLine> : null}
      {open && block.summary ? <DetailLine t={t}>summary: {block.summary.text}</DetailLine> : null}
      {open && block.errorKind ? <DetailLine t={t}>failure: {block.errorKind}</DetailLine> : null}
    </Box>
  )
}

const gapReason = (block: DisplayGapBlock) => block.reason.replaceAll('_', ' ')

function GapRow({ block, t }: { block: DisplayGapBlock; t: Theme }) {
  return (
    <DisclosureRow glyph="!" glyphColor={t.color.warn} t={t}>
      Display gap · {gapReason(block)} · sequences {block.fromSequence}-{block.toSequence}
    </DisclosureRow>
  )
}

function BlockRow({
  block,
  cols,
  commandOverride,
  detailsMode,
  sections,
  t,
  unavailableReason
}: {
  block: DisplayBlock
  cols: number
  commandOverride: boolean
  detailsMode: DetailsMode
  sections?: SectionVisibility
  t: Theme
  unavailableReason?: string
}) {
  if (block.kind === 'assistant') {
    return block.canonicalized ? null : (
      <Box marginLeft={4} width={Math.max(20, cols - 6)}>
        <Md cols={Math.max(20, cols - 6)} compact={false} t={t} text={block.text} />
      </Box>
    )
  }

  if (block.kind === 'reasoning') {
    return (
      <ReasoningRow
        block={block}
        cols={cols}
        commandOverride={commandOverride}
        detailsMode={detailsMode}
        sections={sections}
        t={t}
        unavailableReason={unavailableReason}
      />
    )
  }

  if (block.kind === 'tool') {
    return (
      <ToolRow
        block={block}
        cols={cols}
        commandOverride={commandOverride}
        detailsMode={detailsMode}
        sections={sections}
        t={t}
      />
    )
  }

  if (block.kind === 'child') {
    return isInlineDisplayBlock(block) ? <ChildRow block={block} t={t} /> : null
  }

  return <GapRow block={block} t={t} />
}

export const DisplayBlocks = memo(function DisplayBlocks({
  blockKeys,
  cols,
  commandOverride,
  detailsMode,
  group,
  sections,
  t
}: {
  blockKeys: string[]
  cols: number
  commandOverride: boolean
  detailsMode: DetailsMode
  group?: 'context'
  sections?: SectionVisibility
  t: Theme
}) {
  const state = useStore($displayState)
  const ui = useStore($uiState)

  const blocks = useMemo(
    () => blockKeys.flatMap(key => state.blocks.find(block => block.key === key) ?? []),
    [blockKeys, state.blocks]
  )

  if (!blocks.length) {
    return null
  }

  if (group === 'context' && blocks.every(block => block.kind === 'tool')) {
    return (
      <ContextGroup
        blocks={blocks as DisplayToolBlock[]}
        cols={cols}
        commandOverride={commandOverride}
        detailsMode={detailsMode}
        sections={sections}
        t={t}
      />
    )
  }

  return (
    <Box flexDirection="column">
      {blocks.map(block => (
        <BlockRow
          block={block}
          cols={cols}
          commandOverride={commandOverride}
          detailsMode={detailsMode}
          key={block.key}
          sections={sections}
          t={t}
          unavailableReason={ui.info?.display?.capabilities.reasoning_persistence.reason}
        />
      ))}
    </Box>
  )
})

const issueText = (issue: DisplayIssue) => {
  if (issue.code === 'anchor_mismatch') {
    return 'Display history gap · transcript anchors did not match'
  }

  if (issue.code === 'replay_incomplete') {
    return 'Display history incomplete · settled replay ended early'
  }

  if (issue.code === 'replay_warning') {
    return `Display history gap · ${issue.replayWarningCode?.replaceAll('_', ' ') ?? 'replay warning'}`
  }

  if (issue.code === 'diagnostic') {
    return `Display stream unavailable · ${issue.diagnosticCode?.replaceAll('_', ' ') ?? 'transport failure'}`
  }

  if (issue.code === 'session_mismatch') {
    return 'Display event ignored · wrong session'
  }

  if (issue.code === 'stale_sequence') {
    return 'Display event ignored · stale sequence'
  }

  if (issue.code === 'lifecycle_violation') {
    return 'Display event ignored · conflicting lifecycle'
  }

  return 'Display chronology gap · missing sequence'
}

export function DisplayIssueRow({ issue, t }: { issue: DisplayIssue; t: Theme }) {
  return (
    <DisclosureRow glyph="!" glyphColor={t.color.warn} t={t}>
      {issueText(issue)}
    </DisclosureRow>
  )
}

export function DisplayCapabilitiesRow({
  detailsMode,
  info,
  t
}: {
  detailsMode: DetailsMode
  info?: SessionInfo
  t: Theme
}) {
  const limited = Object.entries(info?.display?.capabilities ?? {}).filter(([, capability]) => !capability.enabled)
  const desiredOpen = detailsMode === 'expanded'
  const { open, toggle } = useDisclosureOpen(inspectionCapabilitiesId, desiredOpen)

  if (!limited.length) {
    return null
  }

  return (
    <Box flexDirection="column">
      <DisclosureRow
        glyph="◇"
        glyphColor={t.color.muted}
        inspectionId={inspectionCapabilitiesId}
        onToggle={toggle}
        open={open}
        t={t}
      >
        Display details limited · {limited.length} {limited.length === 1 ? 'capability' : 'capabilities'}
      </DisclosureRow>
      {open
        ? limited.map(([name, capability]) => (
            <DetailLine key={name} t={t}>
              {capabilityLabel(name)} · {capability.available ? 'disabled' : 'unavailable'} ·{' '}
              {capabilityReasonLabel(capability.reason)}
            </DetailLine>
          ))
        : null}
    </Box>
  )
}
