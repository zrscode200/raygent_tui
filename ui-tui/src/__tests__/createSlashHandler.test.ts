import { beforeEach, describe, expect, it, vi } from 'vitest'

import { createSlashHandler } from '../app/createSlashHandler.js'
import { resetDelegationState } from '../app/delegationStore.js'
import { getOverlayState, resetOverlayState } from '../app/overlayStore.js'
import { clearSessionDraftCreateParams, getSessionDraftCreateParams } from '../app/sessionDraftStore.js'
import { DASHBOARD_EXIT_DISABLED_MESSAGE, DASHBOARD_UPDATE_DISABLED_MESSAGE } from '../app/slash/commands/core.js'
import { clearSpawnHistory, pushSnapshot } from '../app/spawnHistoryStore.js'
import { getUiState, patchUiState, resetUiState } from '../app/uiStore.js'
import type * as EnvModule from '../config/env.js'
import { TUI_SESSION_MODEL_FLAG } from '../domain/slash.js'
import { writeClipboardText } from '../lib/clipboard.js'
import { LIGHT_THEME } from '../theme.js'

const LIGHT_SKIN = {
  color_mode: 'truecolor' as const,
  colors: LIGHT_THEME.color,
  glyphs: LIGHT_THEME.glyph,
  id: 'raygent_light' as const,
  label: 'Raygent Light',
  schema_version: 1 as const,
  selection: 'raygent_light' as const,
  variant: 'light' as const
}

// DASHBOARD_TUI_MODE resolves once at module load from RAYGENT_TUI_DASHBOARD,
// so toggling process.env in a test body can't move it. Mock just that one
// export (everything else stays real) and flip the holder per test.
const envState = { dashboardTuiMode: false }
vi.mock('../config/env.js', async importActual => {
  const actual = await importActual<typeof EnvModule>()

  return {
    ...actual,
    get DASHBOARD_TUI_MODE() {
      return envState.dashboardTuiMode
    }
  }
})

vi.mock('../lib/clipboard.js', () => ({
  writeClipboardText: vi.fn(() => Promise.resolve(true))
}))

describe('createSlashHandler', () => {
  beforeEach(() => {
    resetOverlayState()
    resetUiState()
    resetDelegationState()
    clearSpawnHistory()
    clearSessionDraftCreateParams()
    envState.dashboardTuiMode = false
    vi.mocked(writeClipboardText).mockClear()
    vi.mocked(writeClipboardText).mockResolvedValue(true)
  })

  it('opens the unified sessions overlay for /resume', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/resume')).toBe(true)
    expect(getOverlayState().sessions).toBe(true)
  })

  it('/agents pause sends and accepts only the active session', async () => {
    patchUiState({ sid: 'sid-abc' })
    resetDelegationState('sid-abc')

    const request = vi.fn(() =>
      Promise.resolve({
        pause_supported: false,
        paused: false,
        session_id: 'sid-abc'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), gw: { ...buildGateway().gw, request } } })

    createSlashHandler(ctx)('/agents pause')

    expect(request).toHaveBeenCalledWith('delegation.pause', {
      paused: true,
      session_id: 'sid-abc'
    })
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('delegation · pause unsupported by runtime')
    })
  })

  it('/replay ignores snapshots from another session', () => {
    pushSnapshot(
      [
        {
          depth: 1,
          goal: 'Other session',
          id: 'agent-a',
          index: 0,
          notes: [],
          parentId: null,
          status: 'completed',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        }
      ],
      { sessionId: 'session-a' }
    )
    patchUiState({ sid: 'session-b' })
    const ctx = buildCtx()

    createSlashHandler(ctx)('/replay')

    expect(getOverlayState().agents).toBe(false)
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'no completed spawn trees this session · try /replay list'
    )
  })

  it('/replay list rejects a response for another session', async () => {
    patchUiState({ sid: 'session-b' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        entries: [{ count: 1, token: 'st1_1700000000000_0123456789abcdef' }],
        session_id: 'session-a'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    createSlashHandler(ctx)('/replay list')

    expect(rpc).toHaveBeenCalledWith('spawn_tree.list', {
      limit: 30,
      session_id: 'session-b'
    })
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'archived spawn-tree response belongs to a different session'
      )
    })
    expect(ctx.transcript.panel).not.toHaveBeenCalled()
  })

  it('resumes a prior session by id when /resume has an argument', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/resume sid-old')).toBe(true)
    expect(ctx.session.resumeById).toHaveBeenCalledWith('sid-old')
    expect(getOverlayState().sessions).toBe(false)
  })

  it('opens the unified sessions overlay locally even when the current session is busy', () => {
    patchUiState({ busy: true, sid: 'sid-abc' })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/sessions')).toBe(true)
    expect(getOverlayState().sessions).toBe(true)
    expect(ctx.session.guardBusySessionSwitch).not.toHaveBeenCalled()
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('blocks immediate resume-by-id while a turn is busy', () => {
    patchUiState({ busy: true, sid: 'sid-abc' })
    const ctx = buildCtx({ session: { ...buildSession(), guardBusySessionSwitch: vi.fn(() => true) } })

    expect(createSlashHandler(ctx)('/resume sid-old')).toBe(true)
    expect(ctx.session.guardBusySessionSwitch).toHaveBeenCalled()
    expect(ctx.session.resumeById).not.toHaveBeenCalled()
  })

  it('treats /session (singular) as an alias of the sessions overlay', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/session')).toBe(true)
    expect(getOverlayState().sessions).toBe(true)
  })

  it('opens durable session activity in the pager', async () => {
    const rpc = vi.fn((method: string) => {
      if (method === 'session.activity') {
        return Promise.resolve({
          events: [
            {
              kind: 'terminal',
              label: 'terminal: completed',
              payload: { reason: 'completed', usage: { input_tokens: 10, output_tokens: 3 } },
              sequence: 2
            }
          ],
          last_sequence: 2,
          session_id: 'sid-old',
          truncated: true,
          warning: 'Older events are unavailable'
        })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/activity sid-old')).toBe(true)
    await vi.waitFor(() => expect(ctx.transcript.page).toHaveBeenCalled())

    expect(rpc).toHaveBeenCalledWith('session.activity', { limit: 80, session_id: 'sid-old' })
    expect(ctx.transcript.page).toHaveBeenCalledWith(
      expect.stringContaining('terminal: completed'),
      'Activity sid-old'
    )
    expect(ctx.transcript.page).toHaveBeenCalledWith(
      expect.stringContaining('more after sequence 2'),
      'Activity sid-old'
    )
    expect(ctx.transcript.page).toHaveBeenCalledWith(
      expect.stringContaining('Activity stream needs attention · Older events are unavailable'),
      'Activity sid-old'
    )
    expect(ctx.transcript.page).not.toHaveBeenCalledWith(expect.stringContaining('warning:'), expect.any(String))
  })

  it('passes activity paging arguments to the gateway', async () => {
    const rpc = vi.fn((method: string) => {
      if (method === 'session.activity') {
        return Promise.resolve({ events: [], session_id: 'sid-old', truncated: false })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/activity sid-old --after 2 --limit 3')).toBe(true)
    await vi.waitFor(() => expect(ctx.transcript.page).toHaveBeenCalled())

    expect(rpc).toHaveBeenCalledWith('session.activity', {
      after_sequence: 2,
      limit: 3,
      session_id: 'sid-old'
    })
  })

  it('accepts activity flags before the session id and equals-form values', async () => {
    const rpc = vi.fn((method: string) => {
      if (method === 'session.activity') {
        return Promise.resolve({ events: [], session_id: 'sid-old', truncated: false })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/activity --after=2 --limit=3 sid-old')).toBe(true)
    await vi.waitFor(() => expect(ctx.transcript.page).toHaveBeenCalled())

    expect(rpc).toHaveBeenCalledWith('session.activity', {
      after_sequence: 2,
      limit: 3,
      session_id: 'sid-old'
    })
  })

  it('rejects non-advancing activity limits before calling the gateway', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/activity sid-old --limit 0')).toBe(true)

    expect(ctx.transcript.sys).toHaveBeenCalledWith('usage: /activity [session-id] [--after N] [--limit N]')
    expect(ctx.gateway.rpc).not.toHaveBeenCalled()
  })

  it('lists gateway-owned skin choices without applying a skin', async () => {
    const rpc = vi.fn((method: string) => {
      if (method === 'config.get') {
        return Promise.resolve({
          choices: [
            { id: 'auto', label: 'Auto' },
            { id: 'raygent_light', label: 'Raygent Light' }
          ],
          value: 'auto'
        })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/skin list')).toBe(true)
    await vi.waitFor(() => expect(ctx.transcript.sys).toHaveBeenCalled())

    expect(rpc).toHaveBeenCalledWith('config.get', { key: 'skin' })
    expect(rpc).not.toHaveBeenCalledWith('config.set', expect.anything())
    expect(ctx.transcript.sys).toHaveBeenCalledWith('skin: auto  choices: auto (Auto), raygent_light (Raygent Light)')
  })

  it('applies only the resolved descriptor returned by the gateway', async () => {
    const rpc = vi.fn((method: string) => {
      if (method === 'config.set') {
        return Promise.resolve({ skin: LIGHT_SKIN, value: 'raygent_light' })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/skin raygent_light')).toBe(true)
    await vi.waitFor(() => expect(ctx.transcript.sys).toHaveBeenCalledWith('skin → raygent_light'))

    expect(rpc).toHaveBeenCalledWith('config.set', { key: 'skin', value: 'raygent_light' })
    expect(getUiState().theme.color).toEqual(LIGHT_THEME.color)
    expect(getUiState().theme.skin).toMatchObject({ id: 'raygent_light', selection: 'raygent_light' })
  })

  it('handles /redraw locally without slash worker fallback', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/redraw')).toBe(true)
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('ui redrawn')
  })

  it('opens the composer editor locally for /editor and /compose', () => {
    const ctx = buildCtx()
    const handler = createSlashHandler(ctx)

    expect(handler('/editor')).toBe(true)
    expect(handler('/compose draft text')).toBe(true)
    expect(ctx.composer.openEditor).toHaveBeenNthCalledWith(1, '')
    expect(ctx.composer.openEditor).toHaveBeenNthCalledWith(2, 'draft text')
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('exits locally for /quit', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/quit')).toBe(true)
    expect(ctx.session.die).toHaveBeenCalledTimes(1)
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('keeps hosted dashboard chat alive for /exit', () => {
    envState.dashboardTuiMode = true
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/exit')).toBe(true)
    expect(ctx.session.die).not.toHaveBeenCalled()
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith(DASHBOARD_EXIT_DISABLED_MESSAGE)
  })

  it('keeps /quit available outside hosted dashboard chat', () => {
    envState.dashboardTuiMode = false
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/quit')).toBe(true)
    expect(ctx.session.die).toHaveBeenCalledTimes(1)
  })

  it('handles /update locally and exits with code 42 via dieWithCode', () => {
    vi.useFakeTimers()
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/update')).toBe(true)
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('exiting TUI to run update...')

    // Advance past the 100ms setTimeout
    vi.advanceTimersByTime(150)
    expect(ctx.session.dieWithCode).toHaveBeenCalledWith(42)

    vi.useRealTimers()
  })

  it('refuses /update in hosted dashboard chat instead of killing the PTY', () => {
    vi.useFakeTimers()
    envState.dashboardTuiMode = true
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/update')).toBe(true)
    expect(ctx.session.dieWithCode).not.toHaveBeenCalled()
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith(DASHBOARD_UPDATE_DISABLED_MESSAGE)

    vi.advanceTimersByTime(150)
    expect(ctx.session.dieWithCode).not.toHaveBeenCalled()

    vi.useRealTimers()
  })

  it('renders /status from the current truthful session descriptor without an RPC', () => {
    patchUiState({ info: { cwd: '/tmp/repo', model: 'demo-model', skills: {}, tools: {} }, sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/status')).toBe(true)
    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.panel).toHaveBeenCalledWith(
      'Session inspector',
      expect.arrayContaining([expect.objectContaining({ title: 'Session' }), expect.objectContaining({ title: 'Tools' })])
    )
  })

  it('renders /usage with Raygent cost source and budget facts', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        budget_exceeded: true,
        budget_max_turns: 12,
        budget_max_usd: 2.5,
        cache_read: 30,
        cache_write: 10,
        calls: 2,
        compressions: 1,
        context_max: 128000,
        context_percent: 50,
        context_used: 64000,
        cost_source: 'provider_usage',
        cost_status: 'actual',
        cost_usd: 0.1234,
        input: 120,
        last_result_subtype: 'error_max_budget_usd',
        model: 'demo-model',
        output: 80,
        total: 240
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/usage')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('session.usage', { session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalled()
    })

    const [title, sections] = ctx.transcript.panel.mock.calls[0]!
    const rows = sections[0].rows
    expect(title).toBe('Usage')
    expect(rows).toContainEqual(['Cost', '$0.1234 actual'])
    expect(rows).toContainEqual(['Cost source', 'provider_usage'])
    expect(rows).toContainEqual(['Budget max turns', '12'])
    expect(rows).toContainEqual(['Budget max spend', '$2.5000'])
    expect(rows).toContainEqual(['Budget state', 'exceeded'])
    expect(sections).toContainEqual({ text: 'Context: 64,000 / 128,000 (50%)' })
    expect(sections).toContainEqual({ text: 'Compressions: 1' })
    expect(getUiState().usage).toMatchObject({
      budget_exceeded: true,
      calls: 2,
      compressions: 1,
      context_max: 128000,
      context_percent: 50,
      context_used: 64000,
      cost_source: 'provider_usage',
      cost_status: 'actual',
      cost_usd: 0.1234,
      input: 120,
      output: 80,
      total: 240
    })
  })

  it('renders /usage unknown cost facts even before calls are counted', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        budget_max_turns: 100,
        calls: 0,
        cost_status: 'unknown',
        input: 0,
        model: 'demo-model',
        output: 0,
        total: 0
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/usage')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalled()
    })

    const rows = ctx.transcript.panel.mock.calls[0]![1][0].rows
    expect(rows).toContainEqual(['Cost', 'unknown'])
    expect(rows).toContainEqual(['Budget max turns', '100'])
    expect(ctx.transcript.sys).not.toHaveBeenCalledWith('no API calls yet')
  })

  it('renders /usage context facts even before calls are counted', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        calls: 0,
        context_max: 200000,
        context_percent: 25,
        context_used: 50000,
        input: 0,
        model: 'demo-model',
        output: 0,
        total: 0
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/usage')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalled()
    })

    expect(ctx.transcript.panel.mock.calls[0]![1]).toContainEqual({
      text: 'Context: 50,000 / 200,000 (25%)'
    })
    expect(ctx.transcript.sys).not.toHaveBeenCalledWith('no API calls yet')
  })

  it('keeps typed /model switches session-scoped by default', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        rpc: vi.fn(() => Promise.resolve({ value: 'x-model' }))
      }
    })

    expect(createSlashHandler(ctx)('/model x-model')).toBe(true)
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      confirm_expensive_model: false,
      key: 'model',
      session_id: 'sid-abc',
      value: 'x-model'
    })
  })

  it('honors TUI picker session scope without adding --global', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        rpc: vi.fn(() => Promise.resolve({ value: 'anthropic/claude-sonnet-4.6' }))
      },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ role: 'user', text: 'hello' }])
      }
    })

    expect(
      createSlashHandler(ctx)(
        `/model anthropic/claude-sonnet-4.6 --provider openrouter --tools project --context project --permission-mode plan --enable-bash ${TUI_SESSION_MODEL_FLAG}`
      )
    ).toBe(true)
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      confirm_expensive_model: false,
      key: 'model',
      session_id: 'sid-abc',
      value: 'anthropic/claude-sonnet-4.6 --provider openrouter'
    })
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('strips full-agent create-only flags from scoped /model config values', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        rpc: vi.fn(() => Promise.resolve({ value: 'anthropic/claude-sonnet-4.6' }))
      },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ role: 'user', text: 'hello' }])
      }
    })

    expect(
      createSlashHandler(ctx)(
        [
          '/model anthropic/claude-sonnet-4.6',
          '--provider openrouter',
          '--preset full_agent',
          '--ack full_agent,filesystem_mutation,shell,agents,mcp,worktree',
          '--memory-dir .raygent/memory',
          '--allow-full-agent',
          TUI_SESSION_MODEL_FLAG
        ].join(' ')
      )
    ).toBe(true)
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      confirm_expensive_model: false,
      key: 'model',
      session_id: 'sid-abc',
      value: 'anthropic/claude-sonnet-4.6 --provider openrouter'
    })
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('reattaches an empty TUI session when /model selects a provider-backed model', () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          { kind: 'intro', role: 'system', text: 'Raygent TUI' },
          { role: 'system', text: 'new live session started' },
          { kind: 'slash', role: 'system', text: '/model deepseek-v4-flash' }
        ])
      }
    })

    expect(
      createSlashHandler(ctx)(
        `/model deepseek-v4-flash --provider deepseek --tools none --context none --permission-mode default ${TUI_SESSION_MODEL_FLAG}`
      )
    ).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('model session started', undefined, {
      model: 'deepseek-v4-flash',
      provider_profile: 'deepseek',
      runtime_profile: {
        context: 'none',
        permission_mode: 'default',
        tools: 'none'
      }
    })
    expect(ctx.gateway.rpc).not.toHaveBeenCalledWith('config.set', expect.anything())
  })

  it('formats empty-session model creation failures through typed operational copy', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ kind: 'intro', role: 'system', text: 'Raygent TUI' }])
      },
      session: {
        ...buildSession(),
        newSession: vi.fn(() => Promise.reject(new Error('provider attach failed')))
      }
    })

    expect(
      createSlashHandler(ctx)(
        `/model deepseek-v4-flash --provider deepseek ${TUI_SESSION_MODEL_FLAG}`
      )
    ).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'Model session failed · provider attach failed · Retry /model or open /sessions'
      )
    })
  })

  it('formats invalid model-switch responses through typed operational copy', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc: vi.fn(() => Promise.resolve({})) },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ role: 'user', text: 'hello' }])
      }
    })

    expect(createSlashHandler(ctx)('/model demo-model')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'Model switch failed · Invalid response · Retry /model'
      )
    })
  })

  it('stores /model as a draft on the idle no-session shell', () => {
    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ kind: 'intro', role: 'system', text: 'Raygent TUI' }])
      }
    })

    expect(
      createSlashHandler(ctx)(
        `/model deepseek-v4-pro --provider deepseek --preset chat --tools none --context none ${TUI_SESSION_MODEL_FLAG}`
      )
    ).toBe(true)
    expect(ctx.session.newSession).not.toHaveBeenCalled()
    expect(ctx.gateway.rpc).not.toHaveBeenCalledWith('config.set', expect.anything())
    expect(getSessionDraftCreateParams()).toEqual({
      model: 'deepseek-v4-pro',
      preset: 'chat',
      provider_profile: 'deepseek',
      runtime_profile: {
        context: 'none',
        tools: 'none'
      }
    })
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'session draft → provider deepseek · model deepseek-v4-pro · preset chat · tools none · context none'
    )
    expect(getUiState().sid).toBeNull()
    expect(getUiState().info).toMatchObject({
      model: 'deepseek-v4-pro',
      profile_name: 'deepseek',
      runtime_profile: { context: 'none', preset: 'chat', tools: 'none' }
    })
  })

  it('routes typed /model preset selections through empty-session creation for gateway validation', () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          { kind: 'intro', role: 'system', text: 'Raygent TUI' },
          { kind: 'slash', role: 'system', text: '/model demo-model --preset repo_maintainer' }
        ])
      }
    })

    expect(createSlashHandler(ctx)('/model demo-model --preset repo_maintainer')).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('model session started', undefined, {
      model: 'demo-model',
      preset: 'repo_maintainer'
    })
    expect(ctx.gateway.rpc).not.toHaveBeenCalledWith('config.set', expect.anything())
  })

  it('opens the preset-agent picker locally', () => {
    patchUiState({ sid: 'sid-abc' })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/preset_agent')).toBe(true)
    expect(getOverlayState().modelPicker).toEqual({ mode: 'presetAgent' })
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('replaces an empty session for typed /preset_agent using current model/provider/cwd', () => {
    patchUiState({
      info: {
        cwd: '/tmp/project',
        model: 'deepseek-v4-flash',
        profile_name: 'deepseek',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })

    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ kind: 'intro', role: 'system', text: 'Raygent TUI' }])
      }
    })

    expect(createSlashHandler(ctx)('/preset_agent chat')).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('preset session started: chat', undefined, {
      cwd: '/tmp/project',
      model: 'deepseek-v4-flash',
      preset: 'chat',
      provider_profile: 'deepseek'
    })
    expect(ctx.session.newLiveSession).not.toHaveBeenCalled()
  })

  it('starts a new live runtime boundary for /preset_agent after conversation has started', () => {
    patchUiState({
      info: {
        cwd: '/tmp/project',
        model: 'deepseek-v4-flash',
        profile_name: 'deepseek',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })

    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          { kind: 'intro', role: 'system', text: 'Raygent TUI' },
          { role: 'user', text: 'hello' },
          { role: 'assistant', text: 'hi' }
        ])
      }
    })

    expect(createSlashHandler(ctx)('/preset_agent durable_session --overlay task_output')).toBe(true)
    expect(ctx.session.newLiveSession).toHaveBeenCalledWith('preset runtime boundary started: durable session', undefined, {
      cwd: '/tmp/project',
      model: 'deepseek-v4-flash',
      overlays: ['task_output'],
      preset: 'durable_session',
      provider_profile: 'deepseek'
    })
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('blocks typed full_developer /preset_agent without picker acknowledgement flags', () => {
    patchUiState({ sid: 'sid-abc' })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/preset_agent full_developer')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'Preset switch failed · full_developer was replaced by developer; run /preset_agent and select Developer · Open /preset_agent to choose an available preset'
    )
    expect(ctx.session.newSession).not.toHaveBeenCalled()
    expect(ctx.session.newLiveSession).not.toHaveBeenCalled()
  })

  it('surfaces gateway validation failures for unsupported typed /preset_agent presets', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      session: {
        ...buildSession(),
        newSession: vi.fn(() => Promise.reject(new Error('unsupported Raygent preset: repo_maintainer')))
      }
    })

    expect(createSlashHandler(ctx)('/preset_agent repo_maintainer')).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('preset session started: repo maintainer', undefined, {
      preset: 'repo_maintainer'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'Preset switch failed · unsupported Raygent preset: repo_maintainer · Open /preset_agent to choose an available preset'
      )
    })
  })

  it('allows picker-acknowledged developer /preset_agent flags through to session creation', () => {
    patchUiState({
      info: {
        model: 'deepseek-v4-flash',
        profile_name: 'deepseek',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })
    const ctx = buildCtx()

    expect(
      createSlashHandler(ctx)(
        '/preset_agent --preset developer --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree'
      )
    ).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('preset session started: developer', undefined, {
      model: 'deepseek-v4-flash',
      preset: 'developer',
      preset_options: {
        acknowledgements: {
          agents: true,
          filesystem_mutation: true,
          mcp: true,
          shell: true,
          worktree: true
        }
      },
      provider_profile: 'deepseek'
    })
  })

  it('allows acknowledged full-agent /preset_agent flags and memory dir through to session creation', () => {
    patchUiState({
      info: {
        cwd: '/tmp/project',
        model: 'deepseek-v4-flash',
        profile_name: 'deepseek',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })
    const ctx = buildCtx()

    expect(
      createSlashHandler(ctx)(
        [
          '/preset_agent',
          '--preset full_agent',
          '--ack full_agent,filesystem_mutation,shell,agents,mcp,worktree',
          '--memory-dir .raygent/memory'
        ].join(' ')
      )
    ).toBe(true)
    expect(ctx.session.newSession).toHaveBeenCalledWith('preset session started: full agent', undefined, {
      cwd: '/tmp/project',
      model: 'deepseek-v4-flash',
      preset: 'full_agent',
      preset_options: {
        acknowledgements: {
          agents: true,
          filesystem_mutation: true,
          full_agent: true,
          mcp: true,
          shell: true,
          worktree: true
        },
        memory_dir: '.raygent/memory'
      },
      provider_profile: 'deepseek'
    })
  })

  it('blocks /preset_agent on custom provider sessions because provider config is not replayable', () => {
    patchUiState({
      info: {
        model: 'custom-model',
        profile_name: 'custom',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/preset_agent chat')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'Preset switch failed · /preset_agent cannot replay custom provider sessions yet; start a new configured session from /sessions +new · Open /preset_agent to choose an available preset'
    )
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('blocks /preset_agent on non-built-in provider profiles', () => {
    patchUiState({
      info: {
        model: 'external-model',
        profile_name: 'openrouter',
        skills: {},
        tools: {}
      },
      sid: 'sid-abc'
    })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/preset_agent chat')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'Preset switch failed · /preset_agent cannot replay provider profile "openrouter" yet; start a new configured session from /sessions +new · Open /preset_agent to choose an available preset'
    )
    expect(ctx.session.newSession).not.toHaveBeenCalled()
  })

  it('creates a new live session with model/provider args from /sessions new', () => {
    const ctx = buildCtx()

    expect(
      createSlashHandler(ctx)(
        '/sessions new deepseek-v4-flash --provider deepseek --tools none --context none --permission-mode default'
      )
    ).toBe(true)
    expect(ctx.session.newLiveSession).toHaveBeenCalledWith('new live session started', undefined, {
      model: 'deepseek-v4-flash',
      provider_profile: 'deepseek',
      runtime_profile: {
        context: 'none',
        permission_mode: 'default',
        tools: 'none'
      }
    })
    expect(ctx.session.resumeById).not.toHaveBeenCalled()
  })

  it('does not duplicate --global for explicit persistent model switches', () => {
    patchUiState({ sid: 'sid-abc' })
    const ctx = buildCtx()

    createSlashHandler(ctx)('/model x-model --global')
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      confirm_expensive_model: false,
      key: 'model',
      session_id: 'sid-abc',
      value: 'x-model --global'
    })
  })

  it('formats new-session failures through typed operational copy', async () => {
    const ctx = buildCtx({
      session: {
        ...buildSession(),
        newLiveSession: vi.fn(() => Promise.reject(new Error('session capacity reached')))
      }
    })

    expect(createSlashHandler(ctx)('/sessions new')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'New session failed · session capacity reached · Retry /sessions new'
      )
    })
  })

  it('applies /reasoning hide to the thinking section immediately', async () => {
    patchUiState({ sections: { thinking: 'expanded' }, showReasoning: true, sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        rpc: vi.fn(() => Promise.resolve({ value: 'hide' }))
      }
    })

    expect(createSlashHandler(ctx)('/reasoning hide')).toBe(true)

    await vi.waitFor(() => {
      expect(getUiState().showReasoning).toBe(false)
      expect(getUiState().sections.thinking).toBe('hidden')
    })
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      key: 'reasoning',
      session_id: 'sid-abc',
      value: 'hide'
    })
  })

  it('applies /reasoning show to the thinking section immediately', async () => {
    patchUiState({ sections: { thinking: 'hidden' }, showReasoning: false, sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        rpc: vi.fn(() => Promise.resolve({ value: 'show' }))
      }
    })

    expect(createSlashHandler(ctx)('/reasoning show')).toBe(true)

    await vi.waitFor(() => {
      expect(getUiState().showReasoning).toBe(true)
      expect(getUiState().sections.thinking).toBe('expanded')
    })
  })

  it('passes /new <title> through to the session lifecycle', () => {
    const ctx = buildCtx()

    createSlashHandler(ctx)('/new sprint planning')
    getOverlayState().confirm?.onConfirm()

    expect(ctx.session.newSession).toHaveBeenCalledWith('new session started', 'sprint planning')
    expect(ctx.gateway.rpc).not.toHaveBeenCalled()
  })

  it('keeps visible scrollback when branching a TUI session', async () => {
    patchUiState({ sid: 'sid-parent' })
    const rpc = vi.fn(() => Promise.resolve({ session_id: 'sid-branch', title: 'branch title' }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/branch branch title')).toBe(true)

    expect(rpc).toHaveBeenCalledWith('session.branch', { name: 'branch title', session_id: 'sid-parent' })
    await vi.waitFor(() => {
      expect(getUiState().sid).toBe('sid-branch')
      expect(ctx.transcript.sys).toHaveBeenCalledWith('branched → branch title')
    })
    expect(ctx.transcript.setHistoryItems).not.toHaveBeenCalled()
  })

  it('/compress applies returned transcript rows, session info, and usage', async () => {
    patchUiState({ sid: 'sid-parent', usage: { calls: 1, input: 10, output: 5, total: 15 } })
    const info = { model: 'demo-model', session_id: 'sid-parent' }

    const rpc = vi.fn(() =>
      Promise.resolve({
        info,
        messages: [
          { role: 'user', text: 'summary of earlier context' },
          { role: 'assistant', text: 'recent answer' }
        ],
        removed: 4,
        summary: {
          headline: 'session transcript compressed',
          note: 'focus topic is operator context only',
          token_line: '10,000 -> 2,000 tokens'
        },
        usage: { calls: 2, compressions: 1, input: 100, output: 40, total: 140 }
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/compress plan handoff')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('session.compress', {
      focus_topic: 'plan handoff',
      session_id: 'sid-parent'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.setHistoryItems).toHaveBeenCalled()
    })
    expect(ctx.transcript.sys).toHaveBeenCalledWith('✓ session transcript compressed')
    expect(ctx.transcript.sys).toHaveBeenCalledWith('  10,000 -> 2,000 tokens')
    expect(ctx.transcript.sys).toHaveBeenCalledWith('  focus topic is operator context only')
    expect(getUiState().info).toEqual(info)
    expect(getUiState().usage).toMatchObject({ calls: 2, compressions: 1, total: 140 })
  })

  // Regressions from Copilot review on #19835: /voice output + frontend
  // binding state must both track the gateway's fresh ``record_key`` on
  // every response, or a config edit shows the new shortcut in text
  // while push-to-talk still fires the old one until the next mtime
  // poll (~5s).
  it('/voice status renders the gateway record_key and pushes it into frontend state', async () => {
    const rpc = vi.fn(() => Promise.resolve({ enabled: true, record_key: 'ctrl+space', tts: false }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/voice status')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('  Record key: Ctrl+Space')
    })
    expect(ctx.voice.setVoiceRecordKey).toHaveBeenCalledWith(
      expect.objectContaining({ ch: 'space', mod: 'ctrl', named: 'space' })
    )
  })

  it('/voice on renders the configured binding for the start/stop hint', async () => {
    const rpc = vi.fn(() => Promise.resolve({ enabled: true, record_key: 'alt+r', tts: false }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/voice on')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('Voice mode enabled')
      expect(ctx.transcript.sys).toHaveBeenCalledWith('  Alt+R to start/stop recording')
    })
    expect(ctx.voice.setVoiceRecordKey).toHaveBeenCalledWith(expect.objectContaining({ ch: 'r', mod: 'alt' }))
  })

  it('/voice falls back to Ctrl+B when the gateway response omits record_key', async () => {
    const rpc = vi.fn(() => Promise.resolve({ enabled: false, tts: false }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/voice status')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('  Record key: Ctrl+B')
    })
  })

  // Round-2 Copilot review on #19835: a response missing ``record_key``
  // (e.g. the old tts branch, or any future branch that forgets to
  // include it) MUST NOT clobber the user's cached binding back to
  // Ctrl+B. The label still renders the default for display; the
  // frontend state keeps whatever was last authoritatively set.
  it('/voice tts without record_key does not clobber cached frontend binding', async () => {
    const rpc = vi.fn(() => Promise.resolve({ enabled: true, tts: true }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/voice tts')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('Voice TTS enabled.')
    })
    expect(ctx.voice.setVoiceRecordKey).not.toHaveBeenCalled()
  })

  it('cycles details mode and persists it', async () => {
    const ctx = buildCtx()

    expect(getUiState().detailsMode).toBe('collapsed')
    expect(createSlashHandler(ctx)('/details toggle')).toBe(true)
    expect(getUiState().detailsMode).toBe('expanded')
    expect(getUiState().detailsModeCommandOverride).toBe(true)
    expect(getUiState().sections).toEqual({
      thinking: 'expanded',
      tools: 'expanded',
      subagents: 'expanded',
      activity: 'expanded'
    })
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      key: 'details_mode',
      value: 'expanded'
    })
    expect(ctx.transcript.sys).toHaveBeenCalledWith('details: expanded')
  })

  it('sets a per-section override and persists it under details_mode.<section>', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/details activity hidden')).toBe(true)
    expect(getUiState().sections.activity).toBe('hidden')
    expect(ctx.gateway.rpc).toHaveBeenCalledWith('config.set', {
      key: 'details_mode.activity',
      value: 'hidden'
    })
    expect(ctx.transcript.sys).toHaveBeenCalledWith('details activity: hidden')
  })

  it('clears a per-section override on /details <section> reset', () => {
    const ctx = buildCtx()
    createSlashHandler(ctx)('/details tools expanded')
    expect(getUiState().sections.tools).toBe('expanded')

    createSlashHandler(ctx)('/details tools reset')
    expect(getUiState().sections.tools).toBeUndefined()
    expect(ctx.gateway.rpc).toHaveBeenLastCalledWith('config.set', {
      key: 'details_mode.tools',
      value: ''
    })
    expect(ctx.transcript.sys).toHaveBeenCalledWith('details tools: reset')
  })

  it('rejects unknown section modes with a usage hint', () => {
    const ctx = buildCtx()
    createSlashHandler(ctx)('/details tools blink')
    expect(getUiState().sections.tools).toBeUndefined()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('usage: /details <section> [hidden|collapsed|expanded|reset]')
  })

  it('reports unsupported active tool mutation when names are missing', () => {
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/tools enable')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'Active tool mutation is not supported. Change workspace configuration or preset and start a new session.'
    )
  })

  it('shows the observed active tool inventory without slash execution', () => {
    patchUiState({
      info: {
        model: 'demo-model',
        tool_inventory: {
          available: true,
          count: 85,
          names: ['Read', 'Glob'],
          source: 'raygent_event',
          truncated: true
        },
        tools: { runtime: ['Read', 'Glob'] }
      }
    })
    const ctx = buildCtx()

    expect(createSlashHandler(ctx)('/tools')).toBe(true)
    expect(ctx.transcript.page).toHaveBeenCalledWith(
      '85 active tools observed by Raygent\nRead\nGlob\nShowing 2 bounded names.',
      'Active Tools'
    )
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it.each([
    ['/browser status', 'browser.manage', { action: 'status', session_id: null }],
    ['/browser connect', 'browser.manage', { action: 'connect', session_id: null, url: 'http://127.0.0.1:9222' }],
    ['/reload-mcp', 'reload.mcp', { session_id: null }],
    ['/reload', 'reload.env', {}],
    ['/stop', 'process.stop', {}],
    ['/fast status', 'config.get', { key: 'fast', session_id: null }],
    ['/busy status', 'config.get', { key: 'busy' }],
    ['/indicator', 'config.get', { key: 'indicator' }]
  ])('routes %s through native RPC (no slash worker)', (command, method, params) => {
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)(command)).toBe(true)
    expect(rpc).toHaveBeenCalledWith(method, params)
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('keeps active MCP rows unchanged and displays next-session configuration', async () => {
    patchUiState({
      info: {
        mcp_servers: [{ connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }],
        model: 'demo-model'
      },
      sid: 'sid-abc'
    })

    const rpc = vi.fn(() =>
      Promise.resolve({
        active_mcp_servers: [{ connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }],
        configured_mcp_servers: [{ connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }],
        message: 'Workspace MCP configuration refreshed for new sessions; the active session is unchanged.',
        scope: 'next_session',
        status: 'configuration_refreshed'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/reload-mcp')).toBe(true)

    await vi.waitFor(() => {
      expect(getUiState().info?.mcp_servers).toEqual([
        { connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }
      ])
    })
    expect(rpc).toHaveBeenCalledWith('reload.mcp', { session_id: 'sid-abc' })
    expect(ctx.transcript.page).toHaveBeenCalledWith(
      [
        'Workspace MCP configuration refreshed for new sessions; the active session is unchanged.',
        'active session: github: configured',
        'new sessions: github: configured'
      ].join('\n'),
      'MCP Configuration'
    )
  })

  it('reports the gateway unsupported result for named tool mutation', async () => {
    const rpc = vi.fn(() =>
      Promise.resolve({
        action: 'disable',
        changed: [],
        message: 'Active tool mutation is not supported. Raygent owns the live catalog.',
        requested: ['Read'],
        status: 'unsupported'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/tools disable Read')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'Active tool mutation is not supported. Raygent owns the live catalog.'
      )
    })
    expect(rpc).toHaveBeenCalledWith('tools.configure', {
      action: 'disable',
      names: ['Read'],
      session_id: null
    })
  })

  it('renders browser connect progress messages from the gateway', async () => {
    const rpc = vi.fn(() =>
      Promise.resolve({
        connected: false,
        messages: [
          "Chromium-family browser isn't running with remote debugging — attempting to launch...",
          'Browser not connected — start a Chromium-family browser with remote debugging and retry /browser connect'
        ],
        url: 'http://127.0.0.1:9222'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/browser connect')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith('checking Chromium-family browser remote debugging at http://127.0.0.1:9222...')

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        "Chromium-family browser isn't running with remote debugging — attempting to launch..."
      )
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'Browser not connected — start a Chromium-family browser with remote debugging and retry /browser connect'
      )
      expect(ctx.transcript.sys).not.toHaveBeenCalledWith('browser connect failed')
    })
  })

  it('lists artifacts through the active session gateway RPC', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        enabled: true,
        entries: [
          {
            bytes_total: 120,
            id: 'task-output:sid:task-1',
            kind: 'task_output',
            label: 'run tests',
            status: 'completed',
            task_id: 'task-1',
            tool_use_id: 'tool-1'
          },
          {
            id: 'checkpoint:abc123',
            kind: 'checkpoint_diff',
            label: 'before Edit',
            status: 'active',
            timestamp: '2026-07-07T12:00:00Z'
          }
        ]
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/artifacts')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('artifact.list', { limit: 50, session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalledWith('Artifacts', [
        {
          rows: [
            ['task-output:sid:task-1', 'run tests\n  task_output · completed · task task-1 · tool tool-1 · 120 bytes'],
            ['checkpoint:abc123', 'before Edit\n  checkpoint_diff · active · 2026-07-07T12:00:00Z']
          ]
        }
      ])
    })
  })

  it('opens a task-output artifact with paging arguments', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        bytes_read: 4,
        bytes_total: 10,
        enabled: true,
        found: true,
        id: 'task-output:sid:task-1',
        kind: 'task_output',
        mode: 'range',
        next_offset: 6,
        start_offset: 2,
        task_id: 'task-1',
        text: 'cdef',
        truncated_after: true
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/artifact task-output:sid:task-1 --offset 2 --bytes 4')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('artifact.open', {
      artifact_id: 'task-output:sid:task-1',
      bytes: 4,
      offset: 2,
      session_id: 'sid-abc'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.page).toHaveBeenCalledWith(
        'cdef\n\nTask: task-1 · Read: range · Offset: 2 · Next: 6 · Bytes: 4/10 · Later output available',
        'Artifact task-output:sid:task-1'
      )
    })
  })

  it('opens checkpoint diff artifacts through the artifact command', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        changes: [{ path: 'README.md', status: 'modified' }],
        enabled: true,
        found: true,
        id: 'checkpoint:checkpoint-1',
        kind: 'checkpoint_diff',
        rendered: 'diff --git a/README.md b/README.md',
        stat: '1 file: 1 modified'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/artifact checkpoint:checkpoint-1')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('artifact.open', {
      artifact_id: 'checkpoint:checkpoint-1',
      session_id: 'sid-abc'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.page).toHaveBeenCalledWith(
        '1 file: 1 modified\n\nmodified README.md\n\ndiff --git a/README.md b/README.md',
        'Artifact checkpoint:checkpoint-1'
      )
    })
  })

  it('/artifacts and /artifact require an active session', () => {
    const ctx = buildCtx()
    const handler = createSlashHandler(ctx)

    expect(handler('/artifacts')).toBe(true)
    expect(handler('/artifact task-output:sid:task-1')).toBe(true)
    expect(ctx.gateway.rpc).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no active session — no artifacts to browse')
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no active session — no artifact to open')
  })

  it('routes /rollback through native RPC when a session is active', () => {
    patchUiState({ sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/rollback')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('rollback.list', { session_id: 'sid-abc' })
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('renders /rollback diff from preview rows and patch text', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        changes: [{ path: 'README.md', status: 'modified' }],
        diff: 'diff --git a/README.md b/README.md',
        enabled: true,
        found: true,
        stat: '1 file: 1 modified'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/rollback diff checkpoint-1 README.md')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('rollback.diff', {
      file_path: 'README.md',
      hash: 'checkpoint-1',
      session_id: 'sid-abc'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.page).toHaveBeenCalledWith(
        '1 file: 1 modified\n\nmodified README.md\n\ndiff --git a/README.md b/README.md',
        'Rollback diff'
      )
    })
  })

  it('routes /rollback restore with explicit delete-created flag', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        enabled: true,
        message: 'restored checkpoint',
        restored_to: 'checkpoint-1',
        success: true
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/rollback restore checkpoint-1 README.md --delete-created')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('rollback.restore', {
      delete_created: true,
      file_path: 'README.md',
      hash: 'checkpoint-1',
      session_id: 'sid-abc'
    })

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('rollback restored README.md: restored checkpoint')
    })
  })

  it('routes /undo through checkpoint rollback without trimming transcript history', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        enabled: true,
        message: 'restored latest checkpoint',
        restored_to: 'checkpoint-1',
        success: true
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/undo')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('rollback.undo', { session_id: 'sid-abc' })
    expect(rpc).not.toHaveBeenCalledWith('session.undo', { session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        'undo restored checkpoint-1: restored latest checkpoint'
      )
    })
    expect(ctx.transcript.setHistoryItems).not.toHaveBeenCalled()
  })

  it('keeps /retry on transcript undo instead of checkpoint rollback', async () => {
    patchUiState({ sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({ removed: 2 }))

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc },
      local: { ...buildLocal(), getLastUserMsg: vi.fn(() => 'try again') }
    })

    expect(createSlashHandler(ctx)('/retry')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('session.undo', { session_id: 'sid-abc' })
    expect(rpc).not.toHaveBeenCalledWith('rollback.undo', { session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.send).toHaveBeenCalledWith('try again')
    })
  })

  it('renders /permissions from kernel policy rows', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        enabled: true,
        revoke_supported: false,
        revoke_unavailable_reason: 'Raygent permission policy store does not expose revoke yet',
        rules: [
          {
            behavior: 'allow',
            policy_id: 'permpol_1',
            rule: 'Write(README.md)',
            scope: 'session',
            source: 'session'
          }
        ],
        session_id: 'sid-abc'
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/permissions')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('permission.rules', { session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalledWith('Permission rules', [
        {
          rows: [['1. allow session', 'Write(README.md) · session · permpol_1']]
        }
      ])
      expect(ctx.transcript.sys).toHaveBeenCalledWith('Raygent permission policy store does not expose revoke yet')
    })
  })

  it('routes /permissions revoke through the explicit unsupported RPC', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() =>
      Promise.resolve({
        message: 'Raygent permission policy store does not expose revoke yet',
        ok: false,
        supported: false
      })
    )

    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/permissions revoke permpol_1')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('permission.rule.revoke', { policy_id: 'permpol_1', session_id: 'sid-abc' })

    await vi.waitFor(() =>
      expect(ctx.transcript.sys).toHaveBeenCalledWith('Raygent permission policy store does not expose revoke yet')
    )
  })

  it('hot-swaps the live indicator when /indicator <style> succeeds', async () => {
    const rpc = vi.fn(() => Promise.resolve({ value: 'emoji' }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/indicator emoji')).toBe(true)
    expect(rpc).toHaveBeenCalledWith('config.set', { key: 'indicator', value: 'emoji' })
    await vi.waitFor(() => expect(getUiState().indicatorStyle).toBe('emoji'))
  })

  it('rejects unknown indicator styles before hitting the gateway', () => {
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/indicator sparkle')).toBe(true)
    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('usage: /indicator [ascii|emoji|kaomoji|unicode]')
  })

  it('drops stale slash.exec output after a newer slash', async () => {
    let resolveLate: (v: { output?: string }) => void
    let slashExecCalls = 0

    const ctx = buildCtx({
      gateway: {
        gw: {
          getLogTail: vi.fn(() => ''),
          request: vi.fn((method: string) => {
            if (method === 'slash.exec') {
              slashExecCalls += 1

              if (slashExecCalls === 1) {
                return new Promise<{ output?: string }>(res => {
                  resolveLate = res
                })
              }

              return Promise.resolve({ output: 'fresh' })
            }

            return Promise.resolve({})
          })
        },
        rpc: vi.fn(() => Promise.resolve({}))
      }
    })

    const h = createSlashHandler(ctx)
    expect(h('/slow')).toBe(true)
    expect(h('/later')).toBe(true)
    resolveLate!({ output: 'too late' })
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalled()
    })

    expect(ctx.transcript.sys).not.toHaveBeenCalledWith('too late')
  })

  it('dispatches command.dispatch with typed alias', async () => {
    const ctx = buildCtx({
      gateway: {
        gw: {
          getLogTail: vi.fn(() => ''),
          request: vi.fn((method: string) => {
            if (method === 'slash.exec') {
              return Promise.reject(new Error('no'))
            }

            if (method === 'command.dispatch') {
              return Promise.resolve({ type: 'alias', target: 'help' })
            }

            return Promise.resolve({})
          })
        },
        rpc: vi.fn(() => Promise.resolve({}))
      }
    })

    const h = createSlashHandler(ctx)
    expect(h('/zzz')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.panel).toHaveBeenCalledWith(expect.any(String), expect.any(Array))
    })
  })

  it('formats command transport failures as typed operational facts', async () => {
    const request = vi.fn((method: string) =>
      Promise.reject(new Error(method === 'slash.exec' ? 'slash unavailable' : 'gateway offline'))
    )

    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        gw: { ...buildGateway().gw, request }
      }
    })

    expect(createSlashHandler(ctx)('/remote')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('/remote failed · gateway offline · Retry the command')
    })
  })

  it('formats command warnings without a mechanical severity prefix', async () => {
    const ctx = buildCtx({
      gateway: {
        ...buildGateway(),
        gw: {
          ...buildGateway().gw,
          request: vi.fn(() => Promise.resolve({ output: 'partial result', warning: 'Provider metadata is stale' }))
        }
      }
    })

    expect(createSlashHandler(ctx)('/remote')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        '/remote needs attention · Provider metadata is stale\npartial result'
      )
    })
  })

  it('resolves unique local aliases through the catalog', () => {
    const ctx = buildCtx({
      local: {
        catalog: {
          canon: {
            '/h': '/help',
            '/help': '/help'
          }
        }
      }
    })

    expect(createSlashHandler(ctx)('/h')).toBe(true)
    expect(ctx.transcript.panel).toHaveBeenCalledWith(expect.any(String), expect.any(Array))
  })

  it('lets exact catalog commands win over longer prefix matches', async () => {
    const ctx = buildCtx({
      local: {
        catalog: {
          canon: {
            '/profile': '/profile',
            '/plugins': '/plugins'
          }
        }
      }
    })

    expect(createSlashHandler(ctx)('/profile')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.gateway.gw.request).toHaveBeenCalledWith('slash.exec', {
        command: 'profile',
        session_id: null
      })
    })
    expect(ctx.transcript.sys).not.toHaveBeenCalledWith(expect.stringContaining('ambiguous command'))
  })

  it('keeps ambiguous prefix handling when there is no exact catalog match', () => {
    const ctx = buildCtx({
      local: {
        catalog: {
          canon: {
            '/status': '/status',
            '/statusbar': '/statusbar'
          }
        }
      }
    })

    expect(createSlashHandler(ctx)('/stat')).toBe(true)
    expect(ctx.transcript.sys).toHaveBeenCalledWith('ambiguous command: /status, /statusbar')
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('falls through to command.dispatch for skill commands and sends the message', async () => {
    const skillMessage = 'Use this skill to do X.\n\n## Steps\n1. First step'

    const ctx = buildCtx({
      gateway: {
        gw: {
          getLogTail: vi.fn(() => ''),
          request: vi.fn((method: string) => {
            if (method === 'slash.exec') {
              return Promise.reject(new Error('skill command: use command.dispatch'))
            }

            if (method === 'command.dispatch') {
              return Promise.resolve({ type: 'skill', message: skillMessage, name: 'raygent-agent-dev' })
            }

            return Promise.resolve({})
          })
        },
        rpc: vi.fn(() => Promise.resolve({}))
      }
    })

    const h = createSlashHandler(ctx)
    expect(h('/raygent-agent-dev')).toBe(true)
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('Loading skill raygent-agent-dev')
    })
    expect(ctx.transcript.send).toHaveBeenCalledWith(skillMessage)
  })

  it('handles command.dispatch payloads returned directly by slash.exec', async () => {
    patchUiState({ sid: 'sid-abc' })

    const ctx = buildCtx({
      gateway: {
        gw: {
          getLogTail: vi.fn(() => ''),
          request: vi.fn((method: string) => {
            if (method === 'slash.exec') {
              return Promise.resolve({
                message: 'complete all the steps and provide a final report',
                notice: '⊙ Goal set (20-turn budget): complete all the steps and provide a final report',
                type: 'send'
              })
            }

            return Promise.resolve({})
          })
        },
        rpc: vi.fn(() => Promise.resolve({}))
      }
    })

    const h = createSlashHandler(ctx)
    expect(h('/goal complete all the steps and provide a final report')).toBe(true)

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith(
        '⊙ Goal set (20-turn budget): complete all the steps and provide a final report'
      )
    })
    expect(ctx.transcript.send).toHaveBeenCalledWith('complete all the steps and provide a final report')
    expect(ctx.transcript.sys).not.toHaveBeenCalledWith('/goal: no output')
    expect(ctx.gateway.gw.request).not.toHaveBeenCalledWith('command.dispatch', expect.anything())
  })

  it('/history pages the current TUI transcript (user + assistant)', () => {
    const ctx = buildCtx({
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          { role: 'user', text: 'hello' },
          { role: 'system', text: 'ignore me' },
          { role: 'assistant', text: 'hi there' },
          { role: 'user', text: 'test' }
        ])
      }
    })

    createSlashHandler(ctx)('/history')
    expect(ctx.transcript.page).toHaveBeenCalledTimes(1)

    const [body, title] = ctx.transcript.page.mock.calls[0]!

    expect(title).toBe('History')
    expect(body).toContain('[You #1]')
    expect(body).toContain('hello')
    expect(body).toContain('[Raygent #2]')
    expect(body).toContain('hi there')
    expect(body).toContain('[You #3]')
    expect(body).not.toContain('ignore me')
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('/history reports empty state without paging', () => {
    const ctx = buildCtx()

    createSlashHandler(ctx)('/history')
    expect(ctx.transcript.page).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no conversation yet')
  })

  it('/save forwards to Markdown session.save RPC and reports the returned file', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn(() => Promise.resolve({ file: '/tmp/raygent_transcript_test.md', format: 'markdown' }))

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc }
    })

    createSlashHandler(ctx)('/save')

    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(rpc).toHaveBeenCalledWith('session.save', { format: 'markdown', session_id: 'sid-abc' })

    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('transcript exported to: /tmp/raygent_transcript_test.md')
    })
  })

  it('/copy without an argument uses the persisted last assistant message', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn((method: string) => {
      if (method === 'session.last_assistant') {
        return Promise.resolve({ available: false })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc }
    })

    createSlashHandler(ctx)('/copy')

    await vi.waitFor(() => {
      expect(rpc).toHaveBeenCalledWith('session.last_assistant', { session_id: 'sid-abc' })
    })
  })

  it('/copy number asks the gateway for the full hydrated assistant ordinal', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn((method: string) => {
      if (method === 'session.copy_text') {
        return Promise.resolve({
          available: true,
          session_id: 'sid-abc',
          text: 'Authorization: [redacted]'
        })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          {
            assistantOrdinal: 1,
            role: 'assistant' as const,
            text: 'truncated hydrated text…'
          }
        ])
      }
    })

    createSlashHandler(ctx)('/copy 1')

    await vi.waitFor(() => {
      expect(rpc).toHaveBeenCalledWith('session.copy_text', {
        assistant_ordinal: 1,
        session_id: 'sid-abc',
      })
      expect(writeClipboardText).toHaveBeenCalledWith('Authorization: [redacted]')
    })
    expect(writeClipboardText).not.toHaveBeenCalledWith('truncated hydrated text…')
  })

  it('/copy fallback still asks the gateway to redact local assistant text', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn((method: string) => {
      if (method === 'session.last_assistant') {
        return Promise.reject(new Error('transcript unavailable'))
      }

      if (method === 'session.copy_text') {
        return Promise.resolve({
          available: true,
          session_id: 'sid-abc',
          text: 'API_KEY=[redacted]'
        })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [
          { role: 'assistant' as const, text: 'API_KEY=actual-value' }
        ])
      }
    })

    createSlashHandler(ctx)('/copy')

    await vi.waitFor(() => {
      expect(rpc).toHaveBeenCalledWith('session.copy_text', {
        session_id: 'sid-abc',
        text: 'API_KEY=actual-value'
      })
      expect(writeClipboardText).toHaveBeenCalledWith('API_KEY=[redacted]')
    })
    expect(writeClipboardText).not.toHaveBeenCalledWith('API_KEY=actual-value')
  })

  it('/copy does not fall back to the newly active session after a delayed RPC failure', async () => {
    patchUiState({ sid: 'sid-old' })
    let rejectLookup: ((reason?: unknown) => void) | undefined

    const rpc = vi.fn((method: string) => {
      if (method === 'session.last_assistant') {
        return new Promise((_resolve, reject) => {
          rejectLookup = reject
        })
      }

      return Promise.resolve({})
    })

    const getHistoryItems = vi.fn(() => [
      { role: 'assistant' as const, text: 'new session answer' }
    ])

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc },
      local: { ...buildLocal(), getHistoryItems }
    })

    createSlashHandler(ctx)('/copy')
    patchUiState({ sid: 'sid-new' })
    rejectLookup?.(new Error('gateway unavailable'))
    await Promise.resolve()
    await Promise.resolve()

    expect(getHistoryItems).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).not.toHaveBeenCalledWith('copied to clipboard')
  })

  it('/last pages the persisted last assistant message', async () => {
    patchUiState({ sid: 'sid-abc' })

    const rpc = vi.fn((method: string) => {
      if (method === 'session.last_assistant') {
        return Promise.resolve({ available: true, text: 'persisted answer' })
      }

      return Promise.resolve({})
    })

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc }
    })

    createSlashHandler(ctx)('/last')

    await vi.waitFor(() => {
      expect(ctx.transcript.page).toHaveBeenCalledWith('persisted answer', 'Last Assistant')
    })
  })

  it('/save without an active session tells the user instead of hitting the RPC', () => {
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    createSlashHandler(ctx)('/save')

    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no active session — nothing to save')
  })

  it('/save without an active session still does not inspect visible history as export truth', () => {
    // sid stays null (default) but there IS visible conversation
    const rpc = vi.fn(() => Promise.resolve({}))

    const ctx = buildCtx({
      gateway: { ...buildGateway(), rpc },
      local: {
        ...buildLocal(),
        getHistoryItems: vi.fn(() => [{ role: 'user', text: 'hello' }])
      }
    })

    createSlashHandler(ctx)('/save')

    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no active session — nothing to save')
  })

  it('/rollback without an active session tells the user instead of hitting the RPC', () => {
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    createSlashHandler(ctx)('/rollback')

    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith('no active session — nothing to rollback')
  })

  it('/title <name> uses session.title RPC and bypasses slash.exec', async () => {
    patchUiState({ sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({ pending: false, title: 'my title' }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    createSlashHandler(ctx)('/title my title')

    expect(rpc).toHaveBeenCalledWith('session.title', { session_id: 'sid-abc', title: 'my title' })
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('session title set: my title')
    })
  })

  it('/title with no args fetches and displays the current title', async () => {
    patchUiState({ sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({ title: 'demo title' }))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    createSlashHandler(ctx)('/title')

    expect(rpc).toHaveBeenCalledWith('session.title', { session_id: 'sid-abc' })
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    await vi.waitFor(() => {
      expect(ctx.transcript.sys).toHaveBeenCalledWith('title: demo title')
    })
  })

  it('lists queued messages locally without gateway fallback', () => {
    const ctx = buildCtx({ composer: { ...buildComposer(), queueRef: { current: ['first', 'second'] } } })

    expect(createSlashHandler(ctx)('/queue list')).toBe(true)
    expect(ctx.transcript.page).toHaveBeenCalledWith('1. first\n2. second', 'Queued Messages')
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
  })

  it('drops a queued message by one-based index', () => {
    const queueRef = { current: ['first', 'second', 'third'] }
    const syncQueue = vi.fn()
    const ctx = buildCtx({ composer: { ...buildComposer(), queueRef, syncQueue } })

    expect(createSlashHandler(ctx)('/queue drop 2')).toBe(true)
    expect(queueRef.current).toEqual(['first', 'third'])
    expect(syncQueue).toHaveBeenCalledTimes(1)
    expect(ctx.transcript.sys).toHaveBeenCalledWith('dropped 2: "second"')
  })

  it('clears queued messages locally', () => {
    const queueRef = { current: ['first', 'second'] }
    const syncQueue = vi.fn()
    const ctx = buildCtx({ composer: { ...buildComposer(), queueRef, syncQueue } })

    expect(createSlashHandler(ctx)('/queue clear')).toBe(true)
    expect(queueRef.current).toEqual([])
    expect(syncQueue).toHaveBeenCalledTimes(1)
    expect(ctx.transcript.sys).toHaveBeenCalledWith('cleared 2 queued message(s)')
  })

  it('queues /steer honestly while busy without calling an unsupported gateway method', () => {
    patchUiState({ busy: true, sid: 'sid-abc' })
    const rpc = vi.fn(() => Promise.resolve({}))
    const ctx = buildCtx({ gateway: { ...buildGateway(), rpc } })

    expect(createSlashHandler(ctx)('/steer inspect this next')).toBe(true)
    expect(ctx.composer.enqueue).toHaveBeenCalledWith('inspect this next')
    expect(rpc).not.toHaveBeenCalled()
    expect(ctx.gateway.gw.request).not.toHaveBeenCalled()
    expect(ctx.transcript.sys).toHaveBeenCalledWith(
      'steer is not supported by this gateway yet — queued for next turn: "inspect this next"'
    )
  })
})

const buildCtx = (overrides: Partial<Ctx> = {}): Ctx => ({
  ...overrides,
  slashFlightRef: overrides.slashFlightRef ?? { current: 0 },
  composer: { ...buildComposer(), ...overrides.composer },
  gateway: { ...buildGateway(), ...overrides.gateway },
  local: { ...buildLocal(), ...overrides.local },
  session: { ...buildSession(), ...overrides.session },
  transcript: { ...buildTranscript(), ...overrides.transcript },
  voice: { ...buildVoice(), ...overrides.voice }
})

const buildComposer = () => ({
  enqueue: vi.fn(),
  hasSelection: false,
  openEditor: vi.fn(() => Promise.resolve()),
  paste: vi.fn(),
  queueRef: { current: [] as string[] },
  selection: { copySelection: vi.fn(async () => '') },
  setInput: vi.fn(),
  syncQueue: vi.fn()
})

const buildGateway = () => ({
  gw: {
    getLogTail: vi.fn(() => ''),
    kill: vi.fn(),
    request: vi.fn(() => Promise.resolve({}))
  },
  rpc: vi.fn(() => Promise.resolve({}))
})

const buildLocal = () => ({
  catalog: null,
  getHistoryItems: vi.fn(() => []),
  getLastUserMsg: vi.fn(() => ''),
  maybeWarn: vi.fn(),
  setCatalog: vi.fn()
})

const buildSession = () => ({
  closeSession: vi.fn(() => Promise.resolve(null)),
  die: vi.fn(),
  dieWithCode: vi.fn(),
  guardBusySessionSwitch: vi.fn(() => false),
  newLiveSession: vi.fn(),
  newSession: vi.fn(),
  resetVisibleHistory: vi.fn(),
  resumeById: vi.fn(),
  setSessionStartedAt: vi.fn()
})

const buildTranscript = () => ({
  page: vi.fn(),
  panel: vi.fn(),
  send: vi.fn(),
  setHistoryItems: vi.fn(),
  sys: vi.fn(),
  trimLastExchange: vi.fn(items => items)
})

const buildVoice = () => ({
  setVoiceEnabled: vi.fn(),
  setVoiceRecordKey: vi.fn(),
  setVoiceTts: vi.fn()
})

interface Ctx {
  slashFlightRef: { current: number }
  composer: ReturnType<typeof buildComposer>
  gateway: ReturnType<typeof buildGateway>
  local: ReturnType<typeof buildLocal>
  session: ReturnType<typeof buildSession>
  transcript: ReturnType<typeof buildTranscript>
  voice: ReturnType<typeof buildVoice>
}
