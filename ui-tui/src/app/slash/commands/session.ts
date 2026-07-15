import { operationalText } from '../../../content/voice.js'
import { attachedImageNotice, introMsg, toTranscriptMessages } from '../../../domain/messages.js'
import { promptSessionCreateParamsFromModelArg } from '../../../domain/sessionCreateParams.js'
import { TUI_SESSION_MODEL_FLAG } from '../../../domain/slash.js'
import type {
  BackgroundStartResponse,
  ConfigGetValueResponse,
  ConfigSetResponse,
  ImageAttachResponse,
  SessionActivityResponse,
  SessionBranchResponse,
  SessionCompressResponse,
  SessionCreateParams,
  SessionUsageResponse,
  VoiceToggleResponse
} from '../../../gatewayTypes.js'
import { formatVoiceRecordKey, parseVoiceRecordKey } from '../../../lib/platform.js'
import { rpcErrorMessage } from '../../../lib/rpc.js'
import { fmtK } from '../../../lib/text.js'
import { themeFromSkin } from '../../../theme.js'
import type { Msg, PanelSection } from '../../../types.js'
import { DEFAULT_INDICATOR_STYLE, INDICATOR_STYLES, type IndicatorStyle } from '../../interfaces.js'
import { openModelPickerOverlay, openSessionsOverlay, patchOverlayState } from '../../overlayStore.js'
import { describeSessionDraftCreateParams, setSessionDraftCreateParams } from '../../sessionDraftStore.js'
import { patchUiState } from '../../uiStore.js'
import type { SlashCommand, SlashRunCtx } from '../types.js'

const TUI_SESSION_MODEL_RE = new RegExp(`(?:^|\\s)${TUI_SESSION_MODEL_FLAG}(?:\\s|$)`)
const TUI_SESSION_STRIP_RE = new RegExp(`\\s*${TUI_SESSION_MODEL_FLAG}\\b\\s*`, 'g')

const TUI_CREATE_VALUE_FLAGS = new Set([
  '--ack',
  '--acknowledge',
  '--acknowledgement',
  '--context',
  '--memory-dir',
  '--overlay',
  '--overlays',
  '--permission-mode',
  '--preset',
  '--preset-memory-dir',
  '--tools'
])

const TUI_CREATE_BOOL_FLAGS = new Set([
  '--allow-agents',
  '--allow-filesystem-mutation',
  '--allow-full-agent',
  '--allow-full-developer',
  '--allow-mcp',
  '--allow-shell',
  '--allow-worktree',
  '--enable-bash',
  '--enable-goal-runtime',
  '--goal-runtime-install-on-create'
])

const CUSTOM_PROVIDER_PROFILE = 'custom'
const REPLAYABLE_PROVIDER_PROFILES = new Set(['anthropic', 'deepseek', 'openai'])

const sessionCommandFailureText = (target: string, error: unknown, next: string) =>
  operationalText({
    detail: rpcErrorMessage(error),
    kind: 'failed',
    next,
    target
  })

const presetSwitchFailureText = (error: unknown) =>
  sessionCommandFailureText('Preset switch', error, 'Open /preset_agent to choose an available preset')

const stripTuiSessionFlag = (trimmed: string) => trimmed.replace(TUI_SESSION_STRIP_RE, ' ').replace(/\s+/g, ' ').trim()

const formatActivityValue = (value: unknown): string => {
  if (value === null || value === undefined || value === '') {
    return ''
  }

  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }

  if (Array.isArray(value)) {
    return value.map(formatActivityValue).filter(Boolean).join(',')
  }

  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, item]) => {
        const formatted = formatActivityValue(item)

        return formatted ? `${key}=${formatted}` : ''
      })
      .filter(Boolean)
      .join(' ')
  }

  return ''
}

const formatActivityRows = (response: SessionActivityResponse): string => {
  const rows = response.events ?? []

  const lines = rows.map(event => {
    const payload = formatActivityValue(event.payload)
    const prefix = String(event.sequence).padStart(4, ' ')
    const label = event.label || event.kind

    return payload ? `${prefix} ${label}  ${payload}` : `${prefix} ${label}`
  })

  if (response.warning) {
    lines.push(operationalText({ detail: response.warning, kind: 'attention', target: 'Activity stream' }))
  }

  if (response.truncated) {
    lines.push(`more after sequence ${response.last_sequence ?? rows.at(-1)?.sequence ?? 0}`)
  }

  return lines.length ? lines.join('\n') : 'no activity events'
}

const ACTIVITY_USAGE = 'usage: /activity [session-id] [--after N] [--limit N]'

interface ParsedActivityCommand {
  afterSequence?: number
  error?: string
  limit: number
  sessionId: null | string
}

const parseActivityInteger = (value: string | undefined, min: number): null | number => {
  if (!value || !/^\d+$/.test(value)) {
    return null
  }

  const parsed = Number(value)

  return Number.isSafeInteger(parsed) && parsed >= min ? parsed : null
}

const readFlagValue = (parts: string[], index: number, flag: string): { next: number; value?: string } => {
  const part = parts[index]
  const prefix = `${flag}=`

  if (part.startsWith(prefix)) {
    return { next: index + 1, value: part.slice(prefix.length) }
  }

  return { next: index + 2, value: parts[index + 1] }
}

const parseActivityCommand = (arg: string, currentSessionId: null | string): ParsedActivityCommand => {
  const parts = arg.trim().split(/\s+/).filter(Boolean)
  let afterSequence: number | undefined
  let limit = 80
  let sessionId: null | string = null

  for (let index = 0; index < parts.length;) {
    const part = parts[index]

    if (part === '--after' || part.startsWith('--after=')) {
      const read = readFlagValue(parts, index, '--after')
      const parsed = parseActivityInteger(read.value, 0)

      if (parsed === null) {
        return { error: ACTIVITY_USAGE, limit, sessionId }
      }

      afterSequence = parsed
      index = read.next

      continue
    }

    if (part === '--limit' || part.startsWith('--limit=')) {
      const read = readFlagValue(parts, index, '--limit')
      const parsed = parseActivityInteger(read.value, 1)

      if (parsed === null) {
        return { error: ACTIVITY_USAGE, limit, sessionId }
      }

      limit = parsed
      index = read.next

      continue
    }

    if (part.startsWith('--') || sessionId) {
      return { error: ACTIVITY_USAGE, limit, sessionId }
    }

    sessionId = part
    index += 1
  }

  return { afterSequence, limit, sessionId: sessionId || currentSessionId }
}

const stripTuiCreateOnlyFlags = (trimmed: string) => {
  const parts = stripTuiSessionFlag(trimmed).split(/\s+/).filter(Boolean)
  const kept: string[] = []

  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]!

    if (TUI_CREATE_BOOL_FLAGS.has(part)) {
      continue
    }

    if (TUI_CREATE_VALUE_FLAGS.has(part)) {
      i++

      continue
    }

    if ([...TUI_CREATE_VALUE_FLAGS].some(flag => part.startsWith(`${flag}=`))) {
      continue
    }

    kept.push(part)
  }

  return kept.join(' ')
}

const modelValueForConfigSet = (arg: string) => {
  const trimmed = arg.trim()

  if (!trimmed) {
    return trimmed
  }

  if (TUI_SESSION_MODEL_RE.test(trimmed)) {
    return stripTuiCreateOnlyFlags(trimmed)
  }

  return trimmed
}

const hasConversationMessages = (items: readonly Msg[]) =>
  items.some(item => (item.role === 'assistant' || item.role === 'user') && item.kind !== 'slash')

const isConfiguredSessionSelection = (arg: string) => {
  const params = promptSessionCreateParamsFromModelArg(arg)

  return Boolean(
    params.provider_profile ||
    params.runtime_profile ||
    params.preset ||
    params.overlays?.length ||
    params.preset_options ||
    TUI_SESSION_MODEL_RE.test(arg)
  )
}

const attachModelToEmptySession = (arg: string, ctx: SlashRunCtx) => {
  if (hasConversationMessages(ctx.local.getHistoryItems())) {
    return false
  }

  const createParams = promptSessionCreateParamsFromModelArg(arg)

  if (!ctx.sid) {
    setSessionDraftCreateParams(createParams)
    ctx.transcript.sys(`session draft → ${describeSessionDraftCreateParams(createParams)}`)
    patchUiState(state => ({
      ...state,
      info: state.info
        ? {
            ...state.info,
            model: createParams.model || state.info.model,
            profile_name: createParams.provider_profile || state.info.profile_name,
            runtime_profile: {
              ...state.info.runtime_profile,
              ...createParams.runtime_profile,
              ...(createParams.preset ? { preset: createParams.preset } : {})
            }
          }
        : {
            model: createParams.model || '',
            profile_name: createParams.provider_profile,
            runtime_profile: {
              ...createParams.runtime_profile,
              ...(createParams.preset ? { preset: createParams.preset } : {})
            },
            skills: {},
            tools: {}
          }
    }))

    return true
  }

  if (!isConfiguredSessionSelection(arg)) {
    return false
  }

  const result = ctx.session.newSession('model session started', undefined, createParams)

  if (result && typeof result === 'object' && 'then' in result) {
    void result.catch((e: unknown) =>
      ctx.transcript.sys(sessionCommandFailureText('Model session', e, 'Retry /model or open /sessions'))
    )
  }

  return true
}

const presetAgentParserArg = (arg: string) => {
  const trimmed = arg.trim()

  if (!trimmed || trimmed.startsWith('--')) {
    return trimmed
  }

  const [preset, ...rest] = trimmed.split(/\s+/)

  return `--preset ${preset}${rest.length ? ` ${rest.join(' ')}` : ''}`
}

const presetDisplay = (preset?: string) => (preset || 'preset').replace(/[-_]+/g, ' ')

const formatUsd = (value: number) => `$${value.toFixed(4)}`

const formatUsageCost = (usage: SessionUsageResponse) => {
  const status = String(usage.cost_status ?? '').toLowerCase()
  const amount = typeof usage.cost_usd === 'number' ? formatUsd(usage.cost_usd) : ''

  if (status === 'actual' || status === 'exact') {
    return amount ? `${amount} actual` : 'actual'
  }

  if (status === 'estimated') {
    return amount ? `~${amount} estimated` : 'estimated'
  }

  if (status === 'included') {
    return amount ? `${amount} included` : 'included'
  }

  if (status === 'unknown') {
    return amount ? `${amount} unknown` : 'unknown'
  }

  return amount
}

const usageHasCostOrBudgetFacts = (usage: SessionUsageResponse) =>
  usage.cost_source != null ||
  usage.cost_status != null ||
  usage.cost_usd != null ||
  usage.budget_max_turns != null ||
  usage.budget_max_usd != null ||
  usage.budget_exceeded === true

const usageHasSessionOperationFacts = (usage: SessionUsageResponse) =>
  usage.context_max != null || usage.context_used != null || usage.compressions != null

const presetAgentCreateParams = (arg: string, ctx: SlashRunCtx): SessionCreateParams => {
  const params = promptSessionCreateParamsFromModelArg(presetAgentParserArg(arg))

  if (!params.preset) {
    throw new Error('/preset_agent <preset>')
  }

  if (params.model || params.provider_profile || params.provider || params.runtime_profile) {
    throw new Error('/preset_agent only changes the Raygent preset; use /model or /sessions +new for provider/runtime changes')
  }

  if (params.preset === 'full_developer') {
    throw new Error('full_developer was replaced by developer; run /preset_agent and select Developer')
  }

  const info = ctx.ui.info
  const profile = info?.profile_name?.trim()

  if (profile && !REPLAYABLE_PROVIDER_PROFILES.has(profile)) {
    const reason =
      profile === CUSTOM_PROVIDER_PROFILE
        ? 'custom provider sessions'
        : `provider profile "${profile}"`

    throw new Error(
      `/preset_agent cannot replay ${reason} yet; start a new configured session from /sessions +new`
    )
  }

  return {
    ...params,
    cwd: info?.cwd || params.cwd,
    model: info?.model || params.model,
    provider_profile: profile || params.provider_profile
  }
}

const switchPresetAgent = (arg: string, ctx: SlashRunCtx) => {
  if (ctx.session.guardBusySessionSwitch('switch presets')) {
    return
  }

  const trimmed = arg.trim()

  if (!trimmed) {
    return patchOverlayState(state => openModelPickerOverlay(state, 'presetAgent'))
  }

  let createParams: SessionCreateParams

  try {
    createParams = presetAgentCreateParams(trimmed, ctx)
  } catch (e: unknown) {
    return ctx.transcript.sys(presetSwitchFailureText(e))
  }

  const hasConversation = hasConversationMessages(ctx.local.getHistoryItems())
  const label = presetDisplay(createParams.preset)

  const result = hasConversation
    ? ctx.session.newLiveSession(`preset runtime boundary started: ${label}`, undefined, createParams)
    : ctx.session.newSession(`preset session started: ${label}`, undefined, createParams)

  if (result && typeof result === 'object' && 'then' in result) {
    void result.catch((e: unknown) => ctx.transcript.sys(presetSwitchFailureText(e)))
  }
}

export const sessionCommands: SlashCommand[] = [
  {
    aliases: ['bg', 'btw'],
    help: 'launch a background prompt',
    name: 'background',
    run: (arg, ctx) => {
      if (!arg) {
        return ctx.transcript.sys('/background <prompt>')
      }

      ctx.gateway.rpc<BackgroundStartResponse>('prompt.background', { session_id: ctx.sid, text: arg }).then(
        ctx.guarded<BackgroundStartResponse>(r => {
          if (!r.task_id) {
            return
          }

          patchUiState(state => ({ ...state, bgTasks: new Set(state.bgTasks).add(r.task_id!) }))
          ctx.transcript.sys(`bg ${r.task_id} started`)
        })
      )
    }
  },

  {
    help: 'change or show model',
    name: 'model',
    run: (arg, ctx) => {
      if (ctx.session.guardBusySessionSwitch('change models')) {
        return
      }

      if (!arg.trim()) {
        return patchOverlayState(openModelPickerOverlay)
      }

      if (attachModelToEmptySession(arg, ctx)) {
        return
      }

      const switchModel = (confirmExpensiveModel = false) => ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { confirm_expensive_model: confirmExpensiveModel, key: 'model', session_id: ctx.sid, value: modelValueForConfigSet(arg) })
        .then(
          ctx.guarded<ConfigSetResponse>(r => {
            if (r.confirm_required) {
              patchOverlayState({
                confirm: {
                  cancelLabel: 'Cancel',
                  confirmLabel: 'Switch anyway',
                  danger: true,
                  detail: r.confirm_message || r.warning || 'This model has unusually high known pricing.',
                  onConfirm: () => switchModel(true),
                  title: 'Expensive model selection'
                }
              })

              return
            }

            if (!r.value) {
              return ctx.transcript.sys(
                sessionCommandFailureText('Model switch', 'Invalid response', 'Retry /model')
              )
            }

            ctx.transcript.sys(`model → ${r.value}`)

            if (isConfiguredSessionSelection(arg)) {
              ctx.transcript.sys('model metadata only; start an empty/new session to attach a provider')
            }

            ctx.local.maybeWarn(r)

            patchUiState(state => ({
              ...state,
              info: state.info ? { ...state.info, model: r.value! } : { model: r.value!, skills: {}, tools: {} }
            }))
          })
        )

      switchModel()
    }
  },

  {
    aliases: ['preset'],
    help: 'switch Raygent preset through a new runtime boundary',
    name: 'preset_agent',
    run: switchPresetAgent,
    usage: '/preset_agent <preset>'
  },

  {
    aliases: ['switch', 'session', 'resume'],
    help: 'browse, switch, or resume sessions',
    name: 'sessions',
    run: (arg, ctx) => {
      const trimmed = arg.trim()

      // A new *live* session keeps the current one running in the background
      // (it doesn't close it), so fanning out while busy is allowed — that's
      // the whole point of multiple live sessions.
      if (trimmed.toLowerCase() === 'new' || trimmed.toLowerCase().startsWith('new ')) {
        const createArg = trimmed.slice(3).trim()
        const createParams = promptSessionCreateParamsFromModelArg(createArg)
        const result = ctx.session.newLiveSession('new live session started', undefined, createParams)

        if (result && typeof result === 'object' && 'then' in result) {
          void result.catch((e: unknown) =>
            ctx.transcript.sys(sessionCommandFailureText('New session', e, 'Retry /sessions new'))
          )
        }

        return
      }

      // `/resume <id|title>` (and `/sessions <id>`) load a cold session and
      // CLOSE the current one, so guard it while a turn is in-flight to avoid
      // corrupting streaming/busy state. Bare opens the overlay to browse.
      if (trimmed) {
        if (ctx.session.guardBusySessionSwitch('switch sessions')) {
          return
        }

        return ctx.session.resumeById(trimmed)
      }

      patchOverlayState(openSessionsOverlay)
    }
  },

  {
    help: 'show durable Raygent runtime activity for this or another session',
    name: 'activity',
    usage: '/activity [session-id] [--after N] [--limit N]',
    run: (arg, ctx) => {
      const parsed = parseActivityCommand(arg, ctx.sid)

      if (parsed.error) {
        return ctx.transcript.sys(parsed.error)
      }

      if (!parsed.sessionId) {
        return ctx.transcript.sys('activity: no active session')
      }

      const request: { after_sequence?: number; limit: number; session_id: string } = {
        limit: parsed.limit,
        session_id: parsed.sessionId
      }

      if (parsed.afterSequence !== undefined) {
        request.after_sequence = parsed.afterSequence
      }

      ctx.gateway
        .rpc<SessionActivityResponse>('session.activity', request)
        .then(
          ctx.guarded<SessionActivityResponse>(r =>
            ctx.transcript.page(formatActivityRows(r), `Activity ${parsed.sessionId}`)
          )
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'attach an image',
    name: 'image',
    run: (arg, ctx) => {
      ctx.gateway.rpc<ImageAttachResponse>('image.attach', { path: arg, session_id: ctx.sid }).then(
        ctx.guarded<ImageAttachResponse>(r => {
          ctx.transcript.sys(attachedImageNotice(r))

          if (r.remainder) {
            ctx.composer.setInput(r.remainder)
          }
        })
      )
    }
  },

  {
    help: 'switch personality for this session',
    name: 'personality',
    run: (arg, ctx) => {
      if (!arg) {
        return
      }

      ctx.gateway.rpc<ConfigSetResponse>('config.set', { key: 'personality', session_id: ctx.sid, value: arg }).then(
        ctx.guarded<ConfigSetResponse>(r => {
          if (r.history_reset) {
            ctx.session.resetVisibleHistory(r.info ?? null)
          }

          ctx.transcript.sys(`personality: ${r.value || 'default'}${r.history_reset ? ' · transcript cleared' : ''}`)
          ctx.local.maybeWarn(r)
        })
      )
    }
  },

  {
    help: 'compress transcript',
    name: 'compress',
    run: (arg, ctx) => {
      ctx.gateway
        .rpc<SessionCompressResponse>('session.compress', {
          session_id: ctx.sid,
          ...(arg ? { focus_topic: arg } : {})
        })
        .then(
          ctx.guarded<SessionCompressResponse>(r => {
            if (Array.isArray(r.messages)) {
              const rows = toTranscriptMessages(r.messages)

              ctx.transcript.setHistoryItems(r.info ? [introMsg(r.info), ...rows] : rows)
            }

            if (r.info) {
              patchUiState({ info: r.info })
            }

            if (r.usage) {
              patchUiState(state => ({ ...state, usage: { ...state.usage, ...r.usage } }))
            }

            if (r.summary?.headline) {
              const prefix = r.summary.noop ? '' : '✓ '

              ctx.transcript.sys(`${prefix}${r.summary.headline}`)

              if (r.summary.token_line) {
                ctx.transcript.sys(`  ${r.summary.token_line}`)
              }

              if (r.summary.note) {
                ctx.transcript.sys(`  ${r.summary.note}`)
              }

              return
            }

            if ((r.removed ?? 0) <= 0) {
              return ctx.transcript.sys('nothing to compress')
            }

            ctx.transcript.sys(
              `compressed ${r.removed} messages${r.usage?.total ? ` · ${fmtK(r.usage.total)} tok` : ''}`
            )
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    aliases: ['fork'],
    help: 'branch the session',
    name: 'branch',
    run: (arg, ctx) => {
      const prevSid = ctx.sid

      ctx.gateway.rpc<SessionBranchResponse>('session.branch', { name: arg, session_id: ctx.sid }).then(
        ctx.guarded<SessionBranchResponse>(r => {
          if (!r.session_id) {
            return
          }

          void ctx.session.closeSession(prevSid)
          patchUiState({ sid: r.session_id })
          ctx.session.setSessionStartedAt(Date.now())
          ctx.transcript.sys(`branched → ${r.title ?? ''}`)
        })
      )
    }
  },

  {
    help: 'voice mode: [on|off|tts|status]',
    name: 'voice',
    run: (arg, ctx) => {
      const normalized = (arg ?? '').trim().toLowerCase()

      const action =
        normalized === 'on' || normalized === 'off' || normalized === 'tts' || normalized === 'status'
          ? normalized
          : 'status'

      ctx.gateway.rpc<VoiceToggleResponse>('voice.toggle', { action }).then(
        ctx.guarded<VoiceToggleResponse>(r => {
          ctx.voice.setVoiceEnabled(!!r.enabled)
          ctx.voice.setVoiceTts(!!r.tts)

          // Render the configured record key (config.yaml ``voice.record_key``)
          // instead of hardcoded "Ctrl+B" — the gateway response carries the
          // current value so /voice status and /voice on stay in sync with
          // both the CLI and the TUI's actual binding (#18994).
          //
          // Copilot review on #19835 caught that rendering from the fresh
          // backend response WITHOUT updating the frontend ``voice.recordKey``
          // state would skew display and binding between config-edit and
          // the next ``mtime`` poll (~5s). Parse once, push into state so
          // ``useInputHandlers()`` picks up the new binding immediately.
          //
          // Round-2 follow-up: only push state when the response actually
          // carries ``record_key`` — otherwise an older gateway (or a future
          // branch that forgets to include it) would clobber a custom user
          // binding back to the default on every /voice invocation. The
          // label still falls back to the documented default for display.
          const parsed = r.record_key ? parseVoiceRecordKey(r.record_key) : undefined

          if (parsed) {
            ctx.voice.setVoiceRecordKey(parsed)
          }

          const recordKeyLabel = formatVoiceRecordKey(parsed ?? parseVoiceRecordKey('ctrl+b'))

          // Match CLI's _show_voice_status / _enable_voice_mode /
          // _toggle_voice_tts output shape so users don't have to learn
          // two vocabularies.
          if (action === 'status') {
            const mode = r.enabled ? 'ON' : 'OFF'
            const tts = r.tts ? 'ON' : 'OFF'
            ctx.transcript.sys('Voice Mode Status')
            ctx.transcript.sys(`  Mode:       ${mode}`)
            ctx.transcript.sys(`  TTS:        ${tts}`)
            ctx.transcript.sys(`  Record key: ${recordKeyLabel}`)

            // CLI's "Requirements:" block — surfaces STT/audio setup issues
            // so the user sees "STT provider: MISSING ..." instead of
            // silently failing on every record-key press.
            if (r.details) {
              ctx.transcript.sys('')
              ctx.transcript.sys('  Requirements:')

              for (const line of r.details.split('\n')) {
                if (line.trim()) {
                  ctx.transcript.sys(`    ${line}`)
                }
              }
            }

            return
          }

          if (action === 'tts') {
            ctx.transcript.sys(`Voice TTS ${r.tts ? 'enabled' : 'disabled'}.`)

            return
          }

          // on/off — mirror cli.py:_enable_voice_mode's 3-line output
          if (r.enabled) {
            const tts = r.tts ? ' (TTS enabled)' : ''
            ctx.transcript.sys(`Voice mode enabled${tts}`)
            ctx.transcript.sys(`  ${recordKeyLabel} to start/stop recording`)
            ctx.transcript.sys('  /voice tts  to toggle speech output')
            ctx.transcript.sys('  /voice off  to disable voice mode')
          } else {
            ctx.transcript.sys('Voice mode disabled.')
          }
        })
      )
    }
  },

  {
    help: 'switch theme skin (fires skin.changed)',
    name: 'skin',
    run: (arg, ctx) => {
      const requested = arg.trim().toLowerCase()

      if (!requested || requested === 'list') {
        return ctx.gateway
          .rpc<ConfigGetValueResponse>('config.get', { key: 'skin' })
          .then(
            ctx.guarded<ConfigGetValueResponse>(r => {
              const choices = (r.choices ?? []).map(choice => `${choice.id} (${choice.label})`).join(', ')
              ctx.transcript.sys(`skin: ${r.value || 'auto'}${choices ? `  choices: ${choices}` : ''}`)
            })
          )
      }

      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'skin', value: requested })
        .then(
          ctx.guarded<ConfigSetResponse>(r => {
            const value = r.value || requested

            if (r.skin) {
              patchUiState({ theme: themeFromSkin(r.skin) })
            }

            ctx.transcript.sys(`skin → ${value}`)
          })
        )
    }
  },

  {
    help: 'pick the busy indicator: kaomoji (default), emoji, unicode (braille), or ascii',
    name: 'indicator',
    usage: `/indicator [${INDICATOR_STYLES.join('|')}]`,
    run: (arg, ctx) => {
      const value = arg.trim().toLowerCase()

      if (!value) {
        return ctx.gateway
          .rpc<ConfigGetValueResponse>('config.get', { key: 'indicator' })
          .then(
            ctx.guarded<ConfigGetValueResponse>(r =>
              ctx.transcript.sys(`indicator: ${r.value || DEFAULT_INDICATOR_STYLE}`)
            )
          )
      }

      if (!(INDICATOR_STYLES as readonly string[]).includes(value)) {
        return ctx.transcript.sys(`usage: /indicator [${INDICATOR_STYLES.join('|')}]`)
      }

      ctx.gateway.rpc<ConfigSetResponse>('config.set', { key: 'indicator', value }).then(
        ctx.guarded<ConfigSetResponse>(r => {
          if (!r.value) {
            return
          }

          // Hot-swap the running TUI immediately so the next render
          // uses the new style without waiting for the 5s mtime poll
          // to re-apply config.full.
          patchUiState({ indicatorStyle: value as IndicatorStyle })
          ctx.transcript.sys(`indicator → ${r.value}`)
        })
      )
    }
  },

  {
    help: 'toggle yolo mode (per-session approvals)',
    name: 'yolo',
    run: (_arg, ctx) => {
      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'yolo', session_id: ctx.sid })
        .then(ctx.guarded<ConfigSetResponse>(r => ctx.transcript.sys(`yolo ${r.value === '1' ? 'on' : 'off'}`)))
    }
  },

  {
    help: 'inspect or set reasoning effort (updates live agent)',
    name: 'reasoning',
    run: (arg, ctx) => {
      if (!arg) {
        return ctx.gateway
          .rpc<ConfigGetValueResponse>('config.get', { key: 'reasoning' })
          .then(
            ctx.guarded<ConfigGetValueResponse>(
              r => r.value && ctx.transcript.sys(`reasoning: ${r.value} · display ${r.display || 'hide'}`)
            )
          )
      }

      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'reasoning', session_id: ctx.sid, value: arg })
        .then(
          ctx.guarded<ConfigSetResponse>(r => {
            if (!r.value) {
              return
            }

            if (r.value === 'hide') {
              patchUiState(state => ({
                ...state,
                sections: { ...state.sections, thinking: 'hidden' },
                showReasoning: false
              }))
            } else if (r.value === 'show') {
              patchUiState(state => ({
                ...state,
                sections: { ...state.sections, thinking: 'expanded' },
                showReasoning: true
              }))
            }

            ctx.transcript.sys(`reasoning: ${r.value}`)
          })
        )
    }
  },

  {
    help: 'toggle fast mode [normal|fast|status|on|off|toggle]',
    name: 'fast',
    run: (arg, ctx) => {
      const mode = arg.trim().toLowerCase()
      const valid = new Set(['', 'status', 'normal', 'fast', 'on', 'off', 'toggle'])

      if (!valid.has(mode)) {
        return ctx.transcript.sys('usage: /fast [normal|fast|status|on|off|toggle]')
      }

      if (!mode || mode === 'status') {
        return ctx.gateway
          .rpc<ConfigGetValueResponse>('config.get', { key: 'fast', session_id: ctx.sid })
          .then(
            ctx.guarded<ConfigGetValueResponse>(r =>
              ctx.transcript.sys(`fast mode: ${r.value === 'fast' ? 'fast' : 'normal'}`)
            )
          )
          .catch(ctx.guardedErr)
      }

      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'fast', session_id: ctx.sid, value: mode })
        .then(
          ctx.guarded<ConfigSetResponse>(r => {
            const next = r.value === 'fast' ? 'fast' : 'normal'
            ctx.transcript.sys(`fast mode: ${next}`)
            patchUiState(state => ({
              ...state,
              info: state.info
                ? {
                    ...state.info,
                    fast: next === 'fast',
                    service_tier: next === 'fast' ? 'priority' : ''
                  }
                : state.info
            }))
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'control busy enter mode [queue|steer|interrupt|status; steer queues until supported]',
    name: 'busy',
    run: (arg, ctx) => {
      const mode = arg.trim().toLowerCase()
      const valid = new Set(['', 'status', 'queue', 'steer', 'interrupt'])

      if (!valid.has(mode)) {
        return ctx.transcript.sys('usage: /busy [queue|steer|interrupt|status]')
      }

      if (!mode || mode === 'status') {
        return ctx.gateway
          .rpc<ConfigGetValueResponse>('config.get', { key: 'busy' })
          .then(
            ctx.guarded<ConfigGetValueResponse>(r => {
              const current = r.value || 'interrupt'
              ctx.transcript.sys(`busy input mode: ${current}`)
            })
          )
          .catch(ctx.guardedErr)
      }

      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'busy', value: mode })
        .then(
          ctx.guarded<ConfigSetResponse>(r => {
            const next = r.value || mode
            ctx.transcript.sys(`busy input mode: ${next}`)
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'cycle verbose tool-output mode (updates live agent)',
    name: 'verbose',
    run: (arg, ctx) => {
      ctx.gateway
        .rpc<ConfigSetResponse>('config.set', { key: 'verbose', session_id: ctx.sid, value: arg || 'cycle' })
        .then(ctx.guarded<ConfigSetResponse>(r => r.value && ctx.transcript.sys(`verbose: ${r.value}`)))
    }
  },

  {
    help: 'session usage',
    name: 'usage',
    run: (_arg, ctx) => {
      ctx.gateway.rpc<SessionUsageResponse>('session.usage', { session_id: ctx.sid }).then(r => {
        if (ctx.stale()) {
          return
        }

        if (r) {
          patchUiState({
            usage: {
              budget_exceeded: r.budget_exceeded,
              budget_max_turns: r.budget_max_turns,
              budget_max_usd: r.budget_max_usd,
              cache_read: r.cache_read,
              cache_write: r.cache_write,
              calls: r.calls ?? 0,
              compressions: r.compressions,
              context_max: r.context_max,
              context_percent: r.context_percent,
              context_used: r.context_used,
              cost_source: r.cost_source,
              cost_status: r.cost_status,
              cost_usd: r.cost_usd,
              input: r.input ?? 0,
              last_result_subtype: r.last_result_subtype,
              output: r.output ?? 0,
              total: r.total ?? 0
            }
          })
        }

        if (!r?.calls && (!r || (!usageHasCostOrBudgetFacts(r) && !usageHasSessionOperationFacts(r)))) {
          ctx.transcript.sys('no API calls yet')

          return
        }

        const f = (v: number | undefined) => (v ?? 0).toLocaleString()
        const cost = formatUsageCost(r)

        const rows: [string, string][] = [
          ['Model', r.model ?? ''],
          ['Input tokens', f(r.input)],
          ['Cache read tokens', f(r.cache_read)],
          ['Cache write tokens', f(r.cache_write)],
          ['Output tokens', f(r.output)],
          ['Total tokens', f(r.total)],
          ['API calls', f(r.calls)]
        ]

        if (cost) {
          rows.push(['Cost', cost])
        }

        if (r.cost_source) {
          rows.push(['Cost source', r.cost_source])
        }

        if (r.budget_max_turns != null) {
          rows.push(['Budget max turns', f(r.budget_max_turns)])
        }

        if (r.budget_max_usd != null) {
          rows.push(['Budget max spend', formatUsd(r.budget_max_usd)])
        }

        if (r.budget_exceeded || r.budget_max_turns != null || r.budget_max_usd != null) {
          rows.push(['Budget state', r.budget_exceeded ? 'exceeded' : 'not exceeded'])
        }

        const sections: PanelSection[] = [{ rows }]

        if (r.context_max) {
          sections.push({ text: `Context: ${f(r.context_used)} / ${f(r.context_max)} (${r.context_percent}%)` })
        }

        if (r.compressions) {
          sections.push({ text: `Compressions: ${r.compressions}` })
        }

        ctx.transcript.panel('Usage', sections)
      })
    }
  }
]
