import { Box, Text, useInput, useStdout } from '@raygent/ink'
import { type ReactNode, useEffect, useMemo, useState } from 'react'

import { emptyStateText, operationalText } from '../content/voice.js'
import { providerDisplayNames } from '../domain/providers.js'
import { TUI_SESSION_MODEL_FLAG } from '../domain/slash.js'
import type { GatewayClient } from '../gatewayClient.js'
import type { ModelOptionProvider, ModelOptionsResponse, RaygentPresetDescriptor } from '../gatewayTypes.js'
import { fuzzyRank } from '../lib/fuzzy.js'
import { asRpcResult, rpcErrorMessage } from '../lib/rpc.js'
import type { Theme } from '../theme.js'

import { OverlayHint, useOverlayKeys, windowItems } from './overlayControls.js'
import { FocusText, OverflowRail } from './surfaces.js'

const VISIBLE = 12
const MCP_REVIEW_VISIBLE = 8
const MIN_WIDTH = 40
const MAX_WIDTH = 90

type Stage = 'preset' | 'provider' | 'model'

function PickerWindow({ children, offset, t, total }: { children: ReactNode; offset: number; t: Theme; total: number }) {
  return (
    <Box flexDirection="row">
      <Box flexDirection="column" flexGrow={1}>
        {children}
      </Box>
      <OverflowRail offset={offset} t={t} total={total} visible={VISIBLE} />
    </Box>
  )
}

export const mcpTrustReviewComplete = (reviewed: number, servers: readonly string[]) => reviewed >= servers.length

export interface RaygentPresetChoice {
  acknowledgementText?: string
  disabledReason?: string
  detail: string
  flags: string
  id: string
  label: string
  mcpServers?: string[]
  requiresAcknowledgement?: boolean
}

export const RAYGENT_PRESET_CHOICES: RaygentPresetChoice[] = [
  {
    detail: 'model/provider only · no tools · no persistence',
    flags: '--preset minimal',
    id: 'minimal',
    label: 'Minimal'
  },
  {
    detail: 'no tools · no project context · transcripts',
    flags: '--preset chat',
    id: 'chat',
    label: 'Chat'
  },
  {
    detail: 'durable transcripts · task artifacts · session index',
    flags: '--preset durable_session',
    id: 'durable_session',
    label: 'Durable session'
  },
  {
    detail: 'developer floor · mutation/shell acknowledgements',
    flags:
      '--preset developer --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree',
    id: 'developer',
    label: 'Developer',
    requiresAcknowledgement: true
  },
  {
    acknowledgementText: 'Review and acknowledge Raygent full-agent authority before selecting this preset.',
    detail: 'full local agent ceiling · explicit required wiring',
    flags:
      '--preset full_agent --ack full_agent --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree',
    id: 'full_agent',
    label: 'Full agent',
    requiresAcknowledgement: true
  }
]

const fallbackPresetFlags = (preset: string) => {
  if (preset === 'minimal') {
    return '--preset minimal'
  }

  if (preset === 'chat') {
    return '--preset chat'
  }

  if (preset === 'durable_session') {
    return '--preset durable_session'
  }

  if (preset === 'developer') {
    return '--preset developer --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree'
  }

  if (preset === 'full_agent') {
    return '--preset full_agent --ack full_agent --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree'
  }

  return ''
}

const presetDetailFromDescriptor = (descriptor: RaygentPresetDescriptor) => {
  const bits: string[] = []
  const policy = descriptor.tool_policy?.replace(/^tools=/, 'tools ')
  const context = descriptor.context_policy?.replace(/^context=/, 'ctx ')
  const capabilities = descriptor.resolved_capabilities?.length ? descriptor.resolved_capabilities : descriptor.capabilities

  if (policy) {
    bits.push(policy)
  }

  if (context) {
    bits.push(context)
  }

  if (capabilities?.length) {
    bits.push(capabilities.slice(0, 3).map(cap => cap.replace(/_/g, ' ')).join(', '))
  }

  const manifestRequired = descriptor.full_agent_manifest?.requires_wiring?.length

  if (manifestRequired) {
    bits.push(`${manifestRequired} required wiring`)
  }

  return bits.join(' · ') || descriptor.summary || descriptor.id
}

const presetAcknowledgementTextFromDescriptor = (descriptor: RaygentPresetDescriptor) => {
  const descriptions = descriptor.acknowledgement_descriptions ?? {}

  const lines = (descriptor.acknowledgements ?? [])
    .map(name => descriptions[name])
    .filter((line): line is string => Boolean(line?.trim()))

  return lines.join(' ')
}

export const presetChoiceFromDescriptor = (descriptor: RaygentPresetDescriptor): RaygentPresetChoice => {
  const flags = descriptor.create_flags || fallbackPresetFlags(descriptor.id)

  const requirementBlock =
    descriptor.compatible === false ? descriptor.requirement_reason || 'requirements not satisfied' : undefined

  const disabledReason =
    requirementBlock ??
    (descriptor.supported === false
      ? descriptor.disabled_reason || descriptor.requirement_reason || 'not available'
      : flags
        ? undefined
        : descriptor.disabled_reason || descriptor.requirement_reason || 'not available')

  return {
    acknowledgementText: presetAcknowledgementTextFromDescriptor(descriptor) || undefined,
    detail: presetDetailFromDescriptor(descriptor),
    disabledReason,
    flags,
    id: descriptor.id,
    label: descriptor.label || descriptor.id.replace(/[-_]+/g, ' '),
    requiresAcknowledgement:
      descriptor.requires_acknowledgement === true || descriptor.id === 'developer' || descriptor.id === 'full_agent'
  }
}

const withMcpTrust = (
  choice: RaygentPresetChoice,
  trust?: ModelOptionsResponse['mcp_trust']
): RaygentPresetChoice => {
  if (!trust?.config_digest || !choice.flags.includes('--ack mcp')) {
    return choice
  }

  const acknowledgementText = [
    choice.acknowledgementText,
    'Review every configured MCP server below before granting executable trust for this session.'
  ]
    .filter(Boolean)
    .join(' ')

  return {
    ...choice,
    acknowledgementText,
    flags: `${choice.flags} --mcp-trust ${trust.config_digest}`,
    mcpServers: [...trust.servers]
  }
}

export const presetChoicesFromDescriptors = (
  descriptors?: readonly RaygentPresetDescriptor[],
  mcpTrust?: ModelOptionsResponse['mcp_trust']
) => {
  const choices = (descriptors ?? []).map(presetChoiceFromDescriptor)

  return (choices.length ? choices : RAYGENT_PRESET_CHOICES).map(choice => withMcpTrust(choice, mcpTrust))
}

export const presetRequiresAcknowledgement = (choice?: null | RaygentPresetChoice) =>
  choice?.requiresAcknowledgement === true || choice?.id === 'developer' || choice?.id === 'full_agent'

export const presetAcknowledgementText =
  'Review and acknowledge the Raygent authority descriptions for this preset.'

const valueAfterFlag = (parts: readonly string[], flag: string) => {
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]!

    if (part === flag) {
      return parts[i + 1]
    }

    if (part.startsWith(`${flag}=`)) {
      return part.split('=', 2)[1]
    }
  }

  return undefined
}

export const runtimeProfileLabelFromArg = (value: string) => {
  const parts = value.trim().split(/\s+/).filter(Boolean)
  const preset = valueAfterFlag(parts, '--preset')

  if (preset === 'minimal') {
    return 'preset minimal'
  }

  if (preset === 'chat') {
    return 'preset chat'
  }

  if (preset === 'durable_session') {
    return 'preset durable session'
  }

  if (preset === 'developer') {
    return 'preset developer'
  }

  if (preset === 'full_agent') {
    return 'preset full agent'
  }

  const tools = valueAfterFlag(parts, '--tools') ?? 'none'
  const context = valueAfterFlag(parts, '--context') ?? 'none'
  const permission = valueAfterFlag(parts, '--permission-mode') ?? 'default'
  const flags = new Set(parts)
  const detail = [`tools ${tools}`, `ctx ${context}`]

  if (permission !== 'default') {
    detail.push(`perm ${permission}`)
  }

  if (flags.has('--enable-bash')) {
    detail.push('bash')
  }

  if (flags.has('--enable-goal-runtime')) {
    detail.push(flags.has('--goal-runtime-install-on-create') ? 'goal install' : 'goal')
  }

  return detail.join(' · ')
}

export const modelPickerSelectionValue = (model: string, providerSlug: string, runtimeFlags = '') =>
  `${model} --provider ${providerSlug}${runtimeFlags ? ` ${runtimeFlags}` : ''} ${TUI_SESSION_MODEL_FLAG}`

export const providerNeedsSetup = (provider?: null | ModelOptionProvider) =>
  provider?.ready === false || provider?.authenticated === false

export const providerSetupSuffix = (provider: ModelOptionProvider, modelCount: number) => {
  if (!providerNeedsSetup(provider)) {
    return `${modelCount} models`
  }

  if (provider.credential_status === 'missing' || provider.auth_type === 'api_key') {
    return '(no key)'
  }

  if (provider.dependency_status === 'missing') {
    return '(needs sdk)'
  }

  return '(needs setup)'
}

export function ModelPicker({
  gw,
  onCancel,
  onSelect,
  presetOnly = false,
  sessionPresets = false,
  sessionId,
  t
}: ModelPickerProps) {
  const [providers, setProviders] = useState<ModelOptionProvider[]>([])
  const [presets, setPresets] = useState<RaygentPresetChoice[]>(RAYGENT_PRESET_CHOICES)
  const [currentModel, setCurrentModel] = useState('')
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)
  const [providerIdx, setProviderIdx] = useState(0)
  const [modelIdx, setModelIdx] = useState(0)
  const [presetIdx, setPresetIdx] = useState(0)
  const [acknowledgingPresetId, setAcknowledgingPresetId] = useState('')
  const [mcpReviewOffset, setMcpReviewOffset] = useState(0)
  const [reviewedMcpServers, setReviewedMcpServers] = useState(0)
  const [selectedModel, setSelectedModel] = useState('')
  const [stage, setStage] = useState<Stage>('provider')
  // Type-to-filter query, scoped per stage (cleared on stage change).
  const [filter, setFilter] = useState('')

  const { stdout } = useStdout()
  // Pin the picker to a stable width so the FloatBox parent (which shrinks-
  // to-fit with alignSelf="flex-start") doesn't resize as long provider /
  // model names scroll into view, and so `wrap="truncate-end"` on each row
  // has an actual constraint to truncate against.
  const width = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, (stdout?.columns ?? 80) - 6))

  useEffect(() => {
    gw.request<ModelOptionsResponse>('model.options', sessionId ? { session_id: sessionId } : {})
      .then(raw => {
        const r = asRpcResult<ModelOptionsResponse>(raw)

        if (!r) {
          setErr('invalid response: model.options')
          setLoading(false)

          return
        }

        const next = r.providers ?? []
        setProviders(next)
        setPresets(presetChoicesFromDescriptors(r.presets, r.mcp_trust))
        const nextCurrentModel = String(r.model ?? '')

        setCurrentModel(nextCurrentModel)
        setProviderIdx(
          Math.max(
            0,
            next.findIndex(p => p.is_current)
          )
        )
        setModelIdx(0)
        setSelectedModel(nextCurrentModel)
        setStage(presetOnly ? 'preset' : 'provider')
        setErr('')
        setLoading(false)
      })
      .catch((e: unknown) => {
        setErr(rpcErrorMessage(e))
        setLoading(false)
      })
  }, [gw, presetOnly, sessionId])

  const names = useMemo(() => providerDisplayNames(providers), [providers])

  // Provider rows carry their display name so fuzzy filtering can match on
  // name + slug while keeping the name/provider pairing intact across ranking.
  const providerRows = useMemo(
    () => providers.map((p, i) => ({ provider: p, name: names[i] ?? p.name ?? p.slug })),
    [providers, names]
  )

  // providerIdx / modelIdx always index into the *displayed* (filtered) lists.
  // With an empty filter the filtered list equals the full list, so navigation
  // behaves exactly as before. Filtering only applies on the relevant stage.
  const filteredProviderRows = useMemo(() => {
    if (stage !== 'provider' || !filter.trim()) {
      return providerRows
    }

    return fuzzyRank(
      providerRows,
      filter,
      row => `${row.name} ${row.provider.slug} ${(row.provider.models ?? []).join(' ')}`
    ).map(r => r.item)
  }, [providerRows, filter, stage])

  const provider = filteredProviderRows[providerIdx]?.provider
  const allModels = useMemo(() => provider?.models ?? [], [provider])

  const filteredModels = useMemo(() => {
    if (stage !== 'model' || !filter.trim()) {
      return allModels
    }

    return fuzzyRank(allModels, filter, m => m).map(r => r.item)
  }, [allModels, filter, stage])

  const models = filteredModels

  // Keep the active selection within the (possibly filtered) list bounds.
  useEffect(() => {
    if (providerIdx >= filteredProviderRows.length && filteredProviderRows.length > 0) {
      setProviderIdx(0)
    }
  }, [filteredProviderRows.length, providerIdx])

  useEffect(() => {
    if (modelIdx >= models.length && models.length > 0) {
      setModelIdx(0)
    }
  }, [models.length, modelIdx])

  useEffect(() => {
    setAcknowledgingPresetId('')
    setMcpReviewOffset(0)
    setReviewedMcpServers(0)
  }, [presetIdx, stage])

  const back = () => {
    // Esc first clears an active filter on the list stages, before navigating.
    if ((stage === 'provider' || stage === 'model') && filter.trim()) {
      setFilter('')
      setProviderIdx(stage === 'provider' ? 0 : providerIdx)
      setModelIdx(0)

      return
    }

    if (stage === 'preset') {
      if (presetOnly) {
        onCancel()

        return
      }

      setStage('model')
      setPresetIdx(0)
      setFilter('')

      return
    }

    if (stage === 'model') {
      setStage('provider')
      setModelIdx(0)
      setFilter('')

      return
    }

    onCancel()
  }

  // On the list stages we capture printable keys (including 'q') into the
  // filter, so the shared overlay q/Esc handler must yield to our own handler.
  const listStage = stage === 'provider' || stage === 'model' || stage === 'preset'
  useOverlayKeys({ disabled: listStage, onBack: back, onClose: onCancel })

  useInput((ch, key) => {
    // List-stage Esc/q handling (overlay keys are disabled while on a list
    // stage so 'q' can be typed into the filter).
    if (key.escape) {
      back()

      return
    }

    if (ch === 'q' && !filter) {
      onCancel()

      return
    }

    if (stage === 'preset' && acknowledgingPresetId === presets[presetIdx]?.id) {
      const servers = presets[presetIdx]?.mcpServers ?? []
      const maxOffset = Math.max(0, servers.length - MCP_REVIEW_VISIBLE)

      if (key.pageUp) {
        setMcpReviewOffset(offset => Math.max(0, offset - MCP_REVIEW_VISIBLE))

        return
      }

      if (key.pageDown) {
        setMcpReviewOffset(offset => {
          const next = Math.min(maxOffset, offset + MCP_REVIEW_VISIBLE)
          setReviewedMcpServers(reviewed =>
            Math.max(reviewed, Math.min(servers.length, next + MCP_REVIEW_VISIBLE))
          )

          return next
        })

        return
      }
    }

    const count =
      stage === 'provider'
        ? filteredProviderRows.length
        : stage === 'model'
          ? models.length
          : presets.length

    const sel = stage === 'provider' ? providerIdx : stage === 'model' ? modelIdx : presetIdx
    const setSel = stage === 'provider' ? setProviderIdx : stage === 'model' ? setModelIdx : setPresetIdx

    if (key.upArrow && sel > 0) {
      setSel(v => v - 1)

      return
    }

    if (key.downArrow && sel < count - 1) {
      setSel(v => v + 1)

      return
    }

    if (key.return) {
      if (stage === 'provider') {
        if (!provider) {
          return
        }

        if (providerNeedsSetup(provider)) {
          // Credentials stay outside this picker for Raygent. The selected
          // provider row already shows the env-var/setup warning.
          return
        }

        setStage('model')
        setModelIdx(0)
        setFilter('')

        return
      }

      if (stage === 'preset') {
        const choice = presets[presetIdx]

        if (choice?.disabledReason) {
          return
        }

        if (presetRequiresAcknowledgement(choice) && acknowledgingPresetId !== choice?.id) {
          setAcknowledgingPresetId(choice?.id ?? '')
          setMcpReviewOffset(0)
          setReviewedMcpServers(Math.min(MCP_REVIEW_VISIBLE, choice?.mcpServers?.length ?? 0))

          return
        }

        if (!mcpTrustReviewComplete(reviewedMcpServers, choice?.mcpServers ?? [])) {
          return
        }

        const flags = choice?.flags ?? ''

        if (presetOnly) {
          onSelect(flags)

          return
        }

        if (provider && selectedModel) {
          onSelect(modelPickerSelectionValue(selectedModel, provider.slug, flags))
        } else {
          setStage('provider')
        }

        return
      }

      const model = models[modelIdx]

      if (provider && model) {
        if (sessionPresets) {
          setSelectedModel(model)
          setStage('preset')
          setPresetIdx(0)
        } else {
          onSelect(modelPickerSelectionValue(model, provider.slug))
        }
      } else {
        setStage('provider')
      }

      return
    }

    // Backspace removes the last filter character; Esc (above) clears a
    // non-empty filter before navigating back.
    if ((key.backspace || key.delete) && stage !== 'preset') {
      setFilter(v => v.slice(0, -1))
      setSel(0)

      return
    }

    // Ctrl+U clears the filter. (Ctrl held → ch is the key name 'u'.)
    if (key.ctrl && ch === 'u' && stage !== 'preset') {
      setFilter('')
      setSel(0)

      return
    }

    // Any other printable single character extends the filter.
    if (stage !== 'preset' && ch && !key.ctrl && !key.meta && ch.length === 1 && ch >= ' ') {
      setFilter(v => v + ch)
      setSel(0)
    }
  })

  if (loading) {
    return <Text color={t.color.muted}>{operationalText({ kind: 'loading', target: 'model catalog' })}</Text>
  }

  if (err) {
    return (
      <Box flexDirection="column">
        <Text color={t.color.label}>
          {operationalText({ detail: err, kind: 'failed', next: 'Retry /model', target: 'Model catalog' })}
        </Text>
        <OverlayHint t={t}>Esc/q cancel</OverlayHint>
      </Box>
    )
  }

  if (!providers.length && !presetOnly) {
    return (
      <Box flexDirection="column">
        <Text color={t.color.muted}>{emptyStateText('providers available')}</Text>
        <OverlayHint t={t}>Esc/q cancel</OverlayHint>
      </Box>
    )
  }

  // ── Provider selection stage ─────────────────────────────────────────
  if (stage === 'provider') {
    const rows = filteredProviderRows.map(({ provider: p, name }) => {
      const authMark = providerNeedsSetup(p) ? '○' : p.is_current ? '*' : '●'
      const modelCount = p.total_models ?? p.models?.length ?? 0

      const suffix = providerSetupSuffix(p, modelCount)

      return `${authMark} ${name} · ${suffix}`
    })

    const { items, offset } = windowItems(rows, providerIdx, VISIBLE)
    const noMatches = !!filter.trim() && rows.length === 0

    return (
      <Box flexDirection="column" width={width}>
        <Text bold color={t.color.accent} wrap="truncate-end">
          Select provider (step 1/{sessionPresets ? '3' : '2'})
        </Text>

        <Text color={t.color.muted} wrap="truncate-end">
          Full model IDs on the next step · Enter to continue
        </Text>

        <Text color={t.color.muted} wrap="truncate-end">
          Current: {currentModel || '(unknown)'}
        </Text>
        <Text color={filter ? t.color.accent : t.color.muted} wrap="truncate-end">
          {filter ? `filter: ${filter}▎` : 'type to filter · ↑/↓ select'}
        </Text>
        <Text color={t.color.label} wrap="truncate-end">
          {provider?.warning || ' '}
        </Text>
        <Text color={t.color.muted} wrap="truncate-end">
          {offset > 0 ? ` ↑ ${offset} more` : ' '}
        </Text>

        {noMatches ? (
          <Text color={t.color.muted} wrap="truncate-end">
            {emptyStateText('matching providers')}
          </Text>
        ) : (
          <PickerWindow offset={offset} t={t} total={rows.length}>
            {Array.from({ length: VISIBLE }, (_, i) => {
              const row = items[i]
              const idx = offset + i
              const p = filteredProviderRows[idx]?.provider
              const dimmed = providerNeedsSetup(p)

              return row ? (
                <FocusText focused={providerIdx === idx} key={p?.slug ?? `row-${idx}`} t={t}>
                  <Text color={providerIdx === idx ? t.color.text : dimmed ? t.color.label : t.color.muted}>
                    {idx + 1}. {row}
                  </Text>
                </FocusText>
              ) : (
                <Text color={t.color.muted} key={`pad-${i}`} wrap="truncate-end">
                  {' '}
                </Text>
              )
            })}
          </PickerWindow>
        )}

        <Text color={t.color.muted} wrap="truncate-end">
          {offset + VISIBLE < rows.length ? ` ↓ ${rows.length - offset - VISIBLE} more` : ' '}
        </Text>

        <Text color={t.color.muted} wrap="truncate-end">
          persist: session only
        </Text>
        <OverlayHint t={t}>↑/↓ select · Enter choose · Esc clear/back · q close</OverlayHint>
      </Box>
    )
  }

  if (stage === 'preset') {
    const presetRows = presets.map(choice => `${choice.label} · ${choice.detail}`)
    const { items, offset } = windowItems(presetRows, presetIdx, VISIBLE)
    const selectedPreset = presets[presetIdx]
    const acknowledging = presetRequiresAcknowledgement(selectedPreset) && acknowledgingPresetId === selectedPreset?.id
    const mcpServers = selectedPreset?.mcpServers ?? []
    const visibleMcpServers = mcpServers.slice(mcpReviewOffset, mcpReviewOffset + MCP_REVIEW_VISIBLE)
    const mcpReviewComplete = mcpTrustReviewComplete(reviewedMcpServers, mcpServers)

    return (
      <Box flexDirection="column" width={width}>
        <Text bold color={t.color.accent} wrap="truncate-end">
          {presetOnly ? 'Select Raygent preset' : 'Select Raygent preset (step 3/3)'}
        </Text>

        <Text color={t.color.muted} wrap="truncate-end">
          {presetOnly ? 'new runtime boundary · Esc close' : `${selectedModel || '(unknown model)'} · Esc back`}
        </Text>
        <Text color={t.color.label} wrap="wrap">
          {acknowledging
            ? selectedPreset?.acknowledgementText || presetAcknowledgementText
            : selectedPreset?.disabledReason
              ? `disabled: ${selectedPreset.disabledReason}`
              : presetOnly
                ? 'Raygent-owned construction profile for a new runtime boundary'
                : 'Raygent-owned construction profile for the new session'}
        </Text>
        {acknowledging && mcpServers.length ? (
          <Box flexDirection="column">
            <Text color={t.color.muted}>
              MCP servers {mcpReviewOffset + 1}-{Math.min(mcpServers.length, mcpReviewOffset + visibleMcpServers.length)} of{' '}
              {mcpServers.length} · PgUp/PgDn review
            </Text>
            {visibleMcpServers.map((name, index) => (
              <Text color={t.color.text} key={`${mcpReviewOffset + index}:${name}`} wrap="wrap">
                {mcpReviewOffset + index + 1}. {name}
              </Text>
            ))}
            {!mcpReviewComplete ? (
              <Text color={t.color.label}>Review every MCP server page before Enter can grant trust.</Text>
            ) : null}
          </Box>
        ) : (
          <PickerWindow offset={offset} t={t} total={presetRows.length}>
            {Array.from({ length: VISIBLE }, (_, i) => {
              const row = items[i]
              const idx = offset + i

              return row ? (
                <FocusText
                  disabledReason={presets[idx]?.disabledReason}
                  focused={presetIdx === idx}
                  key={presets[idx]?.id ?? `preset-${idx}`}
                  t={t}
                >
                  {idx + 1}. {row}
                </FocusText>
              ) : (
                <Text color={t.color.muted} key={`pad-${i}`} wrap="truncate-end">
                  {' '}
                </Text>
              )
            })}
          </PickerWindow>
        )}

        {!acknowledging ? (
          <Text color={t.color.muted} wrap="truncate-end">
            {offset + VISIBLE < presetRows.length ? ` ↓ ${presetRows.length - offset - VISIBLE} more` : ' '}
          </Text>
        ) : null}

        <Text color={t.color.muted} wrap="truncate-end">
          preset: {runtimeProfileLabelFromArg(presets[presetIdx]?.flags ?? '')}
        </Text>
        <OverlayHint t={t}>
          {acknowledging
            ? mcpReviewComplete
              ? 'Enter acknowledge · PgUp/PgDn review · Esc back'
              : 'PgUp/PgDn review all servers · Esc back'
            : presetOnly
              ? '↑/↓ select · Enter switch preset · Esc/q close'
              : '↑/↓ select · Enter start preset · Esc back · q close'}
        </OverlayHint>
      </Box>
    )
  }

  // ── Model selection stage ────────────────────────────────────────────
  const { items, offset } = windowItems(models, modelIdx, VISIBLE)
  const noModelMatches = !!filter.trim() && models.length === 0

  return (
    <Box flexDirection="column" width={width}>
      <Text bold color={t.color.accent} wrap="truncate-end">
        Select model (step 2/{sessionPresets ? '3' : '2'})
      </Text>

      <Text color={t.color.muted} wrap="truncate-end">
        {filteredProviderRows[providerIdx]?.name || '(unknown provider)'} · Esc back
      </Text>
      <Text color={filter ? t.color.accent : t.color.muted} wrap="truncate-end">
        {filter ? `filter: ${filter}▎` : 'type to filter · ↑/↓ select'}
      </Text>
      <Text color={t.color.label} wrap="truncate-end">
        {provider?.warning || ' '}
      </Text>
      <Text color={t.color.muted} wrap="truncate-end">
        {offset > 0 ? ` ↑ ${offset} more` : ' '}
      </Text>

      <PickerWindow offset={offset} t={t} total={models.length}>
        {Array.from({ length: VISIBLE }, (_, i) => {
          const row = items[i]
          const idx = offset + i

          if (!row) {
            return (!allModels.length || noModelMatches) && i === 0 ? (
              <Text color={t.color.muted} key="empty" wrap="truncate-end">
                {noModelMatches
                  ? emptyStateText('models matching this filter')
                  : emptyStateText('models listed for this provider')}
              </Text>
            ) : (
              <Text color={t.color.muted} key={`pad-${i}`} wrap="truncate-end">
                {' '}
              </Text>
            )
          }

          const prefix = row === currentModel ? '* ' : ''

          return (
            <FocusText focused={modelIdx === idx} key={`${provider?.slug ?? 'prov'}:${idx}:${row}`} t={t}>
              {prefix}{idx + 1}. {row}
            </FocusText>
          )
        })}
      </PickerWindow>

      <Text color={t.color.muted} wrap="truncate-end">
        {offset + VISIBLE < models.length ? ` ↓ ${models.length - offset - VISIBLE} more` : ' '}
      </Text>

      <Text color={t.color.muted} wrap="truncate-end">
        persist: session only
      </Text>
      <OverlayHint t={t}>
        {models.length
          ? `↑/↓ select · Enter ${sessionPresets ? 'choose preset' : 'switch'} · Esc clear/back · q close`
          : 'Esc back · q close'}
      </OverlayHint>
    </Box>
  )
}

interface ModelPickerProps {
  gw: GatewayClient
  onCancel: () => void
  onSelect: (value: string) => void
  presetOnly?: boolean
  sessionPresets?: boolean
  sessionId: string | null
  t: Theme
}
