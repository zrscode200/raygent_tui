import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  hydratePendingApprovalRequests,
  resetApprovalRequestCache
} from '../app/approvalRequests.js'
import { createGatewayEventHandler } from '../app/createGatewayEventHandler.js'
import { getDelegationState, resetDelegationState } from '../app/delegationStore.js'
import { getDisplayState, resetDisplayState, restoreDisplayState } from '../app/displayStore.js'
import { getOverlayState, patchOverlayState, resetOverlayState } from '../app/overlayStore.js'
import { turnController } from '../app/turnController.js'
import { getTurnState, resetTurnState } from '../app/turnStore.js'
import { getUiState, patchUiState, resetUiState } from '../app/uiStore.js'
import { VOICE_STATUS } from '../content/voice.js'
import type { Msg } from '../types.js'

const ref = <T>(current: T) => ({ current })

const settledToolDisplayEvent = (
  sequence: number,
  toolName = 'clarify',
  toolUseId = 'clar-1'
) =>
  ({
    payload: {
      event_id: `event-${sequence}`,
      occurred_at: sequence,
      payload: {
        fields: [],
        mutations: [],
        status: 'completed',
        tool_name: toolName,
        tool_use_id: toolUseId,
        unavailable: []
      },
      schema_version: 1,
      scope: {
        depth: 0,
        root_session_id: 'session-1',
        runtime_session_id: 'runtime-1'
      },
      sequence,
      settlement_id: `settlement-${sequence}`,
      type: 'tool.settled'
    },
    session_id: 'session-1',
    type: 'display.event'
  }) as const

const toolLifecycleDisplayEvents = (toolName = 'clarify', toolUseId = 'clar-1') => {
  const scope = {
    depth: 0,
    root_session_id: 'session-1',
    runtime_session_id: 'runtime-1'
  }

  return [
    {
      payload: {
        event_id: `queued-${toolUseId}`,
        occurred_at: 1,
        payload: { tool_name: toolName, tool_use_id: toolUseId },
        schema_version: 1,
        scope,
        sequence: 1,
        type: 'tool.queued'
      },
      session_id: 'session-1',
      type: 'display.event'
    },
    {
      payload: {
        event_id: `prepared-${toolUseId}`,
        occurred_at: 2,
        payload: {
          fields: [],
          revision: 1,
          targets: [],
          tool_name: toolName,
          tool_use_id: toolUseId,
          unavailable: []
        },
        schema_version: 1,
        scope,
        sequence: 2,
        type: 'tool.prepared'
      },
      session_id: 'session-1',
      type: 'display.event'
    },
    {
      payload: {
        event_id: `running-${toolUseId}`,
        occurred_at: 3,
        payload: {
          fields: [],
          revision: 1,
          targets: [],
          tool_name: toolName,
          tool_use_id: toolUseId,
          unavailable: []
        },
        schema_version: 1,
        scope,
        sequence: 3,
        type: 'tool.running'
      },
      session_id: 'session-1',
      type: 'display.event'
    },
    {
      ...settledToolDisplayEvent(4, toolName, toolUseId),
      payload: { ...settledToolDisplayEvent(4, toolName, toolUseId).payload, scope }
    }
  ] as const
}

const buildCtx = (appended: Msg[]) =>
  ({
    composer: {
      dequeue: () => undefined,
      queueEditRef: ref<null | number>(null),
      sendQueued: vi.fn(),
      setInput: vi.fn()
    },
    gateway: {
      gw: { request: vi.fn() },
      rpc: vi.fn(async () => null)
    },
    session: {
      STARTUP_RESUME_ID: '',
      colsRef: ref(80),
      newSession: vi.fn(),
      resetSession: vi.fn(),
      resumeById: vi.fn(),
      setCatalog: vi.fn()
    },
    submission: {
      submitRef: { current: vi.fn() }
    },
    system: {
      bellOnComplete: false,
      sys: vi.fn()
    },
    transcript: {
      appendMessage: (msg: Msg) => appended.push(msg),
      panel: (title: string, sections: any[]) =>
        appended.push({ kind: 'panel', panelData: { sections, title }, role: 'system', text: '' }),
      setHistoryItems: vi.fn()
    },
    voice: {
      setProcessing: vi.fn(),
      setRecording: vi.fn(),
      setVoiceEnabled: vi.fn()
    }
  }) as any

describe('createGatewayEventHandler', () => {
  beforeEach(() => {
    resetOverlayState()
    resetApprovalRequestCache()
    resetUiState()
    resetTurnState()
    resetDisplayState()
    turnController.fullReset()
    patchUiState({ showReasoning: true })
  })

  it('renders the Raygent gateway session prompt event sequence into transcript state', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({
      payload: { model: 'demo-model', skills: {}, tools: {} },
      session_id: 'rtuih-001',
      type: 'session.info'
    } as any)
    onEvent({
      payload: { kind: 'busy', text: 'running prompt' },
      session_id: 'rtuih-001',
      type: 'status.update'
    } as any)
    onEvent({ payload: undefined, session_id: 'rtuih-001', type: 'message.start' } as any)
    onEvent({
      payload: { text: 'Raygent gateway session is connected. Echo: hello from vitest' },
      session_id: 'rtuih-001',
      type: 'message.complete'
    } as any)

    expect(getUiState().info).toMatchObject({ model: 'demo-model', skills: {}, tools: {} })
    expect(getUiState().status).toBe(VOICE_STATUS.ready)
    expect(appended).toContainEqual({
      role: 'assistant',
      text: 'Raygent gateway session is connected. Echo: hello from vitest'
    })
  })

  it('adds and removes the named capability row as session information changes', () => {
    const history: Msg[] = [
      { info: undefined, kind: 'intro', role: 'system', text: '' },
      { role: 'assistant', text: 'Existing answer' }
    ]

    const ctx = buildCtx([])

    ctx.transcript.setHistoryItems = vi.fn((update: (items: Msg[]) => Msg[]) => {
      history.splice(0, history.length, ...update(history))
    })

    const onEvent = createGatewayEventHandler(ctx)
    const enabled = { available: true, enabled: true, supported: true }

    const limitedInfo = {
      display: {
        capabilities: {
          child_streams: enabled,
          live_reasoning: enabled,
          mutation_diffs: enabled,
          reasoning_persistence: { available: true, enabled: false, reason: 'disabled', supported: true },
          result_excerpts: enabled,
          settled_replay: enabled,
          tool_previews: enabled
        },
        schema_version: 1,
        transport: 'typed_v1'
      },
      model: 'demo-model',
      skills: {},
      tools: {}
    }

    patchUiState({ sid: 'session-1' })
    onEvent({ payload: limitedInfo, session_id: 'session-1', type: 'session.info' } as any)

    expect(history[0]).toMatchObject({ info: limitedInfo, kind: 'intro' })
    expect(history[1]).toMatchObject({ info: limitedInfo, kind: 'display-capabilities' })
    expect(history[2]).toMatchObject({ role: 'assistant', text: 'Existing answer' })

    const enabledInfo = {
      ...limitedInfo,
      display: {
        ...limitedInfo.display,
        capabilities: { ...limitedInfo.display.capabilities, reasoning_persistence: enabled }
      }
    }

    onEvent({ payload: enabledInfo, session_id: 'session-1', type: 'session.info' } as any)

    expect(history.filter(message => message.kind === 'display-capabilities')).toHaveLength(0)
    expect(history[0]).toMatchObject({ info: enabledInfo, kind: 'intro' })
  })

  it('routes typed display events into session chronology independent of message completion', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    onEvent({
      payload: {
        event_id: 'event-1',
        occurred_at: 1,
        payload: { tool_name: 'Read', tool_use_id: 'tool-1' },
        schema_version: 1,
        scope: {
          depth: 0,
          root_session_id: 'session-1',
          runtime_session_id: 'runtime-1'
        },
        sequence: 1,
        type: 'tool.queued'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent({ payload: { text: 'done' }, session_id: 'session-1', type: 'message.complete' } as any)

    expect(getDisplayState().blocks[0]).toMatchObject({ kind: 'tool', stage: 'queued', toolUseId: 'tool-1' })
  })

  it('keeps one transcript placeholder while typed tool revisions settle in place', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    const scope = {
      depth: 0,
      root_session_id: 'session-1',
      runtime_session_id: 'runtime-1'
    }

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    onEvent({
      payload: {
        event_id: 'queued-1',
        occurred_at: 1,
        payload: { tool_name: 'Read', tool_use_id: 'tool-1' },
        schema_version: 1,
        scope,
        sequence: 1,
        type: 'tool.queued'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent({
      payload: {
        event_id: 'prepared-1',
        occurred_at: 2,
        payload: {
          fields: [],
          revision: 1,
          targets: [],
          tool_name: 'Read',
          tool_use_id: 'tool-1',
          unavailable: []
        },
        schema_version: 1,
        scope,
        sequence: 2,
        type: 'tool.prepared'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent({
      payload: {
        event_id: 'running-1',
        occurred_at: 3,
        payload: {
          fields: [],
          revision: 1,
          targets: [],
          tool_name: 'Read',
          tool_use_id: 'tool-1',
          unavailable: []
        },
        schema_version: 1,
        scope,
        sequence: 3,
        type: 'tool.running'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent({
      ...settledToolDisplayEvent(4, 'Read', 'tool-1'),
      payload: {
        ...settledToolDisplayEvent(4, 'Read', 'tool-1').payload,
        scope
      }
    } as any)

    expect(appended.filter(message => message.kind === 'display')).toHaveLength(1)
    expect(getDisplayState().blocks).toEqual([
      expect.objectContaining({ kind: 'tool', stage: 'settled', toolUseId: 'tool-1' })
    ])
  })

  it('replaces a typed assistant placeholder with the canonical completed message', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)

    ctx.transcript.setHistoryItems = vi.fn((update: (items: Msg[]) => Msg[]) => {
      appended.splice(0, appended.length, ...update(appended))
    })
    const onEvent = createGatewayEventHandler(ctx)

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    onEvent({
      payload: {
        event_id: 'assistant-1',
        occurred_at: 1,
        payload: { is_final: false, stream_id: 'stream-1', text: 'partial' },
        schema_version: 1,
        scope: {
          depth: 0,
          root_session_id: 'session-1',
          runtime_session_id: 'runtime-1'
        },
        sequence: 1,
        type: 'assistant.delta'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent({ payload: { text: 'complete answer' }, session_id: 'session-1', type: 'message.complete' } as any)

    expect(appended).toEqual([{ role: 'assistant', text: 'complete answer' }])
    expect(getDisplayState().blocks[0]).toMatchObject({ canonicalized: true, kind: 'assistant' })
  })

  it('canonicalizes multiple assistant messages in place around interleaved tools', () => {
    const history: Msg[] = []
    const ctx = buildCtx(history)

    ctx.transcript.setHistoryItems = vi.fn((update: (items: Msg[]) => Msg[]) => {
      history.splice(0, history.length, ...update(history))
    })

    const onEvent = createGatewayEventHandler(ctx)

    const scope = {
      depth: 0,
      root_session_id: 'session-1',
      runtime_session_id: 'runtime-1'
    }

    const assistant = (sequence: number, streamId: string, text: string) => ({
      payload: {
        event_id: `assistant-${sequence}`,
        occurred_at: sequence,
        payload: { is_final: true, stream_id: streamId, text },
        schema_version: 1,
        scope,
        sequence,
        type: 'assistant.delta'
      },
      session_id: 'session-1',
      type: 'display.event'
    })

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    onEvent(assistant(1, 'stream-1', 'partial A') as any)
    onEvent({
      payload: {
        event_id: 'tool-2',
        occurred_at: 2,
        payload: { tool_name: 'Read', tool_use_id: 'tool-1' },
        schema_version: 1,
        scope,
        sequence: 2,
        type: 'tool.queued'
      },
      session_id: 'session-1',
      type: 'display.event'
    } as any)
    onEvent(assistant(3, 'stream-2', 'partial B') as any)
    onEvent({ payload: { text: 'canonical A' }, session_id: 'session-1', type: 'message.complete' } as any)
    onEvent({ payload: { text: 'canonical B' }, session_id: 'session-1', type: 'message.complete' } as any)

    const toolKey = getDisplayState().blocks.find(block => block.kind === 'tool')?.key

    expect(toolKey).toBeDefined()
    expect(history).toEqual([
      { role: 'assistant', text: 'canonical A' },
      { displayBlockKeys: [toolKey!], kind: 'display', role: 'system', text: '' },
      { role: 'assistant', text: 'canonical B' }
    ])
    expect(getDisplayState().blocks.filter(block => block.kind === 'assistant')).toEqual([
      expect.objectContaining({ canonicalized: true, text: 'partial A' }),
      expect.objectContaining({ canonicalized: true, text: 'partial B' })
    ])
  })

  it('caches typed display events for inactive sessions without leaking them into the active transcript', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-2')
    resetDisplayState('session-1')
    onEvent({
      payload: {
        event_id: 'event-1',
        occurred_at: 1,
        payload: { tool_name: 'Read', tool_use_id: 'tool-1' },
        schema_version: 1,
        scope: { depth: 0, root_session_id: 'session-2', runtime_session_id: 'runtime-2' },
        sequence: 1,
        type: 'tool.queued'
      },
      session_id: 'session-2',
      type: 'display.event'
    } as any)
    onEvent({
      payload: { code: 'subscription_failed' },
      session_id: 'session-1',
      type: 'display.diagnostic'
    } as any)

    expect(getDisplayState().blocks).toEqual([])
    expect(getDisplayState().issues.at(-1)?.diagnosticCode).toBe('subscription_failed')

    resetDisplayState('session-2')
    expect(restoreDisplayState('session-2')).toBe(true)
    expect(getDisplayState().blocks[0]).toMatchObject({ kind: 'tool', stage: 'queued', toolName: 'Read' })
  })

  it('canonicalizes completed assistant blocks while their live session is hidden', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-2')
    resetDisplayState('session-1')
    onEvent({
      payload: {
        event_id: 'assistant-1',
        occurred_at: 1,
        payload: { is_final: true, stream_id: 'stream-1', text: 'partial answer' },
        schema_version: 1,
        scope: { depth: 0, root_session_id: 'session-2', runtime_session_id: 'runtime-2' },
        sequence: 1,
        type: 'assistant.delta'
      },
      session_id: 'session-2',
      type: 'display.event'
    } as any)
    onEvent({
      payload: { text: 'canonical answer' },
      session_id: 'session-2',
      type: 'message.complete'
    } as any)

    resetDisplayState('session-2')
    expect(restoreDisplayState('session-2')).toBe(true)
    expect(getDisplayState().blocks).toEqual([
      expect.objectContaining({ canonicalized: true, kind: 'assistant', text: 'partial answer' })
    ])
  })

  it('applies gateway-global Profile skin changes before the session scope guard', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    const current = getUiState().theme

    patchUiState({ sid: 'session-a' })
    onEvent({
      payload: {
        color_mode: 'truecolor',
        colors: { ...current.color, accent: '#E5B85C' },
        glyphs: current.glyph,
        id: 'profile',
        label: 'Profile',
        profile_preset: 'developer',
        schema_version: 1,
        selection: 'profile',
        variant: 'dark'
      },
      session_id: 'session-b',
      type: 'skin.changed'
    } as any)

    expect(getUiState().theme.skin).toMatchObject({
      id: 'profile',
      profile_preset: 'developer',
      selection: 'profile'
    })
    expect(getUiState().theme.color.accent).toBe('#E5B85C')
  })

  it('ignores a delayed delegation response after the active session changes', async () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    let resolveStatus: ((value: unknown) => void) | undefined
    ctx.gateway.rpc = vi.fn((method: string) => {
      if (method === 'delegation.status') {
        return new Promise(resolve => {
          resolveStatus = resolve
        })
      }

      return Promise.resolve(null)
    })
    patchUiState({ sid: 'session-a' })
    resetDelegationState('session-a')
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({
      payload: {
        goal: 'Old session agent',
        subagent_id: 'agent-a',
        task_index: 0
      },
      session_id: 'session-a',
      type: 'subagent.spawn_requested'
    } as any)

    expect(ctx.gateway.rpc).toHaveBeenCalledWith('delegation.status', {
      session_id: 'session-a'
    })

    patchUiState({ sid: 'session-b' })
    resetDelegationState('session-b')
    resetTurnState()
    resolveStatus?.({
      active: [
        {
          goal: 'Old session agent',
          status: 'running',
          subagent_id: 'agent-a'
        }
      ],
      session_id: 'session-a'
    })
    await Promise.resolve()
    await Promise.resolve()

    expect(getDelegationState().sessionId).toBe('session-b')
    expect(getTurnState().subagents).toEqual([])
  })

  it('ignores scoped status and error events from a hidden live session', () => {
    const ctx = buildCtx([])
    const onEvent = createGatewayEventHandler(ctx)
    patchUiState({ sid: 'session-b', status: VOICE_STATUS.ready })

    onEvent({
      payload: { kind: 'busy', text: 'running session A' },
      session_id: 'session-a',
      type: 'status.update'
    } as any)
    onEvent({
      payload: { message: 'session A failed' },
      session_id: 'session-a',
      type: 'error'
    } as any)

    expect(getUiState().status).toBe(VOICE_STATUS.ready)
    expect(ctx.system.sys).not.toHaveBeenCalled()
    expect(getTurnState().activity).toEqual([])
  })

  it('caches a hidden session approval until that live session is selected', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    patchUiState({ sid: 'session-b', status: VOICE_STATUS.ready })

    onEvent({
      payload: {
        approval_revision: 2,
        command: 'Write README.md',
        description: 'session A write',
        request_id: 'approval-a'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)

    expect(getOverlayState().approval).toBeNull()
    expect(getUiState().status).toBe(VOICE_STATUS.ready)

    hydratePendingApprovalRequests([], 'session-a', 1)

    expect(getOverlayState().approval).toMatchObject({
      description: 'session A write',
      requestId: 'approval-a',
      sessionId: 'session-a'
    })
  })

  it('merges usage.update without appending an assistant message', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)

    patchUiState({ usage: { calls: 1, input: 10, output: 5, total: 15 } })

    onEvent({
      payload: {
        budget_exceeded: true,
        budget_max_turns: 5,
        budget_max_usd: 0.25,
        cache_read: 4,
        cache_write: 6,
        calls: 2,
        cost_source: 'provider_usage',
        cost_status: 'estimated',
        cost_usd: 0.12,
        input: 20,
        last_result_subtype: 'error_max_budget_usd',
        output: 10,
        total: 40
      },
      session_id: 'rtuih-usage',
      type: 'usage.update'
    } as any)

    expect(appended).toEqual([])
    expect(getUiState().usage).toMatchObject({
      budget_exceeded: true,
      budget_max_turns: 5,
      budget_max_usd: 0.25,
      cache_read: 4,
      cache_write: 6,
      calls: 2,
      cost_source: 'provider_usage',
      cost_status: 'estimated',
      cost_usd: 0.12,
      input: 20,
      last_result_subtype: 'error_max_budget_usd',
      output: 10,
      total: 40
    })
  })

  it('keeps two Raygent gateway turns ordered in the main transcript without catalog noise', async () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        return { config: { display: { tui_auto_resume_recent: false } } }
      }

      if (method === 'commands.catalog') {
        return { canon: {}, categories: [], pairs: [], skill_count: 0, sub: {} }
      }

      return null
    })
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({ payload: {}, type: 'gateway.ready' } as any)
    await Promise.resolve()
    await Promise.resolve()

    appended.push({ role: 'user', text: 'first prompt' })
    onEvent({ payload: undefined, session_id: 'rtuih-002', type: 'message.start' } as any)
    onEvent({
      payload: { text: 'first answer' },
      session_id: 'rtuih-002',
      type: 'message.complete'
    } as any)

    appended.push({ role: 'user', text: 'second prompt' })
    onEvent({ payload: undefined, session_id: 'rtuih-002', type: 'message.start' } as any)
    onEvent({
      payload: { text: 'second answer' },
      session_id: 'rtuih-002',
      type: 'message.complete'
    } as any)

    expect(ctx.session.newSession).not.toHaveBeenCalled()
    expect(getUiState().status).toBe(VOICE_STATUS.ready)
    expect(getTurnState().activity.some(item => item.text.includes('command catalog unavailable'))).toBe(false)
    expect(appended.filter(msg => msg.role === 'user' || msg.role === 'assistant')).toEqual([
      { role: 'user', text: 'first prompt' },
      { role: 'assistant', text: 'first answer' },
      { role: 'user', text: 'second prompt' },
      { role: 'assistant', text: 'second answer' }
    ])
  })

  it('routes compaction progress status into activity instead of transcript', () => {
    vi.useFakeTimers()

    try {
      const appended: Msg[] = []
      const ctx = buildCtx(appended)
      const onEvent = createGatewayEventHandler(ctx)

      onEvent({
        payload: { kind: 'compressing', text: 'compressing 968 messages (~123,400 tok)...' },
        type: 'status.update'
      } as any)

      expect(ctx.system.sys).not.toHaveBeenCalled()
      expect(appended).toEqual([])
      expect(getUiState().status).toBe(VOICE_STATUS.compressingContext)
      expect(getTurnState().activity).toEqual([
        expect.objectContaining({ text: 'compressing 968 messages (~123,400 tok)...', tone: 'info' })
      ])

      vi.advanceTimersByTime(4001)
      expect(getUiState().status).toBe(VOICE_STATUS.ready)
    } finally {
      vi.useRealTimers()
    }
  })

  it('routes metadata kernel activity status into activity instead of transcript', () => {
    vi.useFakeTimers()

    try {
      const appended: Msg[] = []
      const ctx = buildCtx(appended)
      const onEvent = createGatewayEventHandler(ctx)

      onEvent({
        payload: { kind: 'activity', text: 'model stream activity - iter 3' },
        type: 'status.update'
      } as any)

      expect(ctx.system.sys).not.toHaveBeenCalled()
      expect(appended).toEqual([])
      expect(getTurnState().activity).toEqual([
        expect.objectContaining({ text: 'model stream activity - iter 3', tone: 'info' })
      ])
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps pre-message kernel activity when the assistant message starts', () => {
    vi.useFakeTimers()

    try {
      const appended: Msg[] = []
      const ctx = buildCtx(appended)
      const onEvent = createGatewayEventHandler(ctx)

      onEvent({
        payload: { kind: 'activity', text: 'turn started - iter 2' },
        type: 'status.update'
      } as any)
      onEvent({ payload: {}, type: 'message.start' } as any)

      expect(ctx.system.sys).not.toHaveBeenCalled()
      expect(appended).toEqual([])
      expect(getTurnState().activity).toEqual([
        expect.objectContaining({ text: 'turn started - iter 2', tone: 'info' })
      ])
    } finally {
      vi.useRealTimers()
    }
  })

  it('keeps goal verdict text in transcript but shows a brief idle status (#goal statusbar)', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)
    const verdict = '✓ Goal achieved: long judge reason goes only in transcript, not merged with cwd label.'

    vi.useFakeTimers()

    try {
      onEvent({
        payload: { kind: 'goal', text: verdict },
        type: 'status.update'
      } as any)

      expect(ctx.system.sys).toHaveBeenCalledWith(verdict)
      expect(getUiState().status).toBe(VOICE_STATUS.goalComplete)

      vi.advanceTimersByTime(6001)
      expect(getUiState().status).toBe(VOICE_STATUS.ready)
    } finally {
      vi.useRealTimers()
    }
  })

  it('maps goal status.update prefixes to short status strings', () => {
    const ctx = buildCtx([])
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({
      payload: { kind: 'goal', text: '↻ Continuing toward goal (1/10): reason' },
      type: 'status.update'
    } as any)
    expect(getUiState().status).toBe(VOICE_STATUS.goalContinuing)

    onEvent({
      payload: { kind: 'goal', text: '⏸ Goal paused — budget exhausted.' },
      type: 'status.update'
    } as any)
    expect(getUiState().status).toBe(VOICE_STATUS.goalPaused)
  })

  it('surfaces self-improvement review summaries as a persistent system line', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({
      payload: { text: "💾 Self-improvement review: Skill 'raygent-release' patched" },
      type: 'review.summary'
    } as any)

    expect(ctx.system.sys).toHaveBeenCalledWith(
      "💾 Self-improvement review: Skill 'raygent-release' patched"
    )
  })

  it('ignores review.summary events with empty or missing text', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({ payload: { text: '' }, type: 'review.summary' } as any)
    onEvent({ payload: { text: '   ' }, type: 'review.summary' } as any)
    onEvent({ payload: undefined, type: 'review.summary' } as any)

    expect(ctx.system.sys).not.toHaveBeenCalled()
  })

  it('renders browser.progress events as system transcript lines as they stream in', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const handler = createGatewayEventHandler(ctx)

    handler({
      payload: { message: 'Chromium-family browser launched and listening on port 9222' },
      type: 'browser.progress'
    } as any)

    expect(ctx.system.sys).toHaveBeenCalledWith('Chromium-family browser launched and listening on port 9222')
  })

  it('annotates gateway.start_timeout with stderr tail lines so users can diagnose without /logs', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    onEvent({
      payload: {
        cwd: '/repo',
        python: '/opt/venv/bin/python',
        stderr_tail:
          '[startup] timed out\nModuleNotFoundError: No module named openai\nFileNotFoundError: ~/.raygent/config.yaml'
      },
      type: 'gateway.start_timeout'
    } as any)

    const messages = getTurnState().activity.map(a => a.text)

    expect(messages.some(m => m.includes('gateway startup timed out'))).toBe(true)
    expect(messages.some(m => m.includes('ModuleNotFoundError'))).toBe(true)
    expect(messages.some(m => m.includes('FileNotFoundError'))).toBe(true)
  })

  it('prefers raw text over Rich-rendered ANSI on message.complete (#16391)', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))
    const raw = 'Raygent here.\n\nLine two.'
    // Rich-rendered ANSI (`final_response_markdown: render`) used to win,
    // which left visible escape codes in Ink output. Raw text must win.
    const rendered = '\u001b[33mRaygent here.\u001b[0m\n\n\u001b[2mLine two.\u001b[0m'

    onEvent({ payload: { rendered, text: raw }, type: 'message.complete' } as any)

    const assistant = appended.find(msg => msg.role === 'assistant')
    expect(assistant?.text).toBe(raw)
    expect(assistant?.text).not.toContain('\u001b[')
  })

  it('falls back to payload.rendered when text is missing on message.complete', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))
    const rendered = 'fallback when gateway omitted text'

    onEvent({ payload: { rendered }, type: 'message.complete' } as any)

    const assistant = appended.find(msg => msg.role === 'assistant')
    expect(assistant?.text).toBe(rendered)
  })

  it('shows setup panel for missing provider startup error', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    onEvent({
      payload: {
        message:
          'agent init failed: No LLM provider configured. Run `raygent model` to select a provider, or run `raygent setup` for first-time configuration.'
      },
      type: 'error'
    } as any)

    expect(appended).toHaveLength(1)
    expect(appended[0]).toMatchObject({
      kind: 'panel',
      panelData: { title: 'Setup Required' },
      role: 'system'
    })
  })

  it('does not fetch config while constructing the gateway event handler', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)

    ctx.gateway.rpc = vi.fn(async () => null)

    createGatewayEventHandler(ctx)

    expect(ctx.gateway.rpc).not.toHaveBeenCalled()
  })

  it('on gateway.ready with no STARTUP_RESUME_ID and auto_resume off, opens idle workspace', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    let history: Msg[] = [{ kind: 'intro', role: 'system', text: '' }]
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        return { config: { display: { tui_auto_resume_recent: false } } }
      }

      if (method === 'setup.status') {
        return {
          workspace_capabilities: {
            skills: { enabled: true, items: [{ name: 'clean', type: 'skill' }] },
            valid: true
          },
          workspace_profile: {
            config_present: true,
            name: 'Clean Space',
            session_defaults: { model: 'deepseek-v4-flash', provider_profile: 'deepseek' },
            valid: true
          }
        }
      }

      return null
    })
    ctx.transcript.setHistoryItems = vi.fn((next: any) => {
      history = typeof next === 'function' ? next(history) : next
    })

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(getUiState().status).toBe(VOICE_STATUS.ready))
    expect(getUiState().sid).toBeNull()
    expect(newSession).not.toHaveBeenCalled()
    expect(ctx.gateway.rpc).not.toHaveBeenCalledWith('session.create', expect.anything())
    expect(resumeById).not.toHaveBeenCalled()
    await vi.waitFor(() => expect(history[0]?.info?.workspace_profile?.name).toBe('Clean Space'))
    expect(getUiState().info?.model).toBe('')
    expect(getUiState().info?.workspace_capabilities?.skills?.items?.[0]?.name).toBe('clean')
  })

  it('on gateway.ready after a crash, resumes the recovered session once and skips forge', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    // Mimic resumeById's synchronous status write so the test proves the
    // "recovering session…" label is applied *after* (and survives) it.
    ctx.session.resumeById = resumeById.mockImplementation(() => patchUiState({ status: VOICE_STATUS.resumingSession }))
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.session.recoverSidRef = ref<null | string>('sess-crashed')

    const onEvent = createGatewayEventHandler(ctx)

    onEvent({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(resumeById).toHaveBeenCalledWith('sess-crashed'))
    expect(newSession).not.toHaveBeenCalled()
    // One-shot: the ref is consumed so a later ordinary restart forges/resumes
    // per config instead of re-resuming the recovered session.
    expect(ctx.session.recoverSidRef.current).toBeNull()
    expect(getUiState().status).toBe(VOICE_STATUS.recoveringSession)
  })

  it('on gateway.ready with auto_resume on and a recent session, resumes it', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        return { config: { display: { tui_auto_resume_recent: true } } }
      }

      if (method === 'session.most_recent') {
        return { session_id: 'sess-most-recent' }
      }

      return null
    })

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(resumeById).toHaveBeenCalledWith('sess-most-recent'))
    expect(newSession).not.toHaveBeenCalled()
  })

  it('on gateway.ready with auto_resume on but no eligible session, stays idle', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        return { config: { display: { tui_auto_resume_recent: true } } }
      }

      if (method === 'session.most_recent') {
        return { session_id: null }
      }

      return null
    })

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(getUiState().status).toBe(VOICE_STATUS.ready))
    expect(getUiState().sid).toBeNull()
    expect(newSession).not.toHaveBeenCalled()
    expect(resumeById).not.toHaveBeenCalled()
  })

  it('on gateway.ready when config.get rejects, stays idle instead of creating a session', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        throw new Error('gateway timeout')
      }

      return null
    })

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(getUiState().status).toBe(VOICE_STATUS.ready))
    expect(getUiState().sid).toBeNull()
    expect(newSession).not.toHaveBeenCalled()
    expect(resumeById).not.toHaveBeenCalled()
  })

  it('on gateway.ready when session.most_recent rejects, stays idle', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = ''
    ctx.gateway.rpc = vi.fn(async (method: string) => {
      if (method === 'config.get') {
        return { config: { display: { tui_auto_resume_recent: true } } }
      }

      if (method === 'session.most_recent') {
        throw new Error('db locked')
      }

      return null
    })

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(getUiState().status).toBe(VOICE_STATUS.ready))
    expect(getUiState().sid).toBeNull()
    expect(newSession).not.toHaveBeenCalled()
    expect(resumeById).not.toHaveBeenCalled()
  })

  it('on gateway.ready with STARTUP_RESUME_ID set, the env wins over config auto_resume', async () => {
    const appended: Msg[] = []
    const newSession = vi.fn()
    const resumeById = vi.fn()
    const ctx = buildCtx(appended)

    ctx.session.newSession = newSession
    ctx.session.resumeById = resumeById
    ctx.session.STARTUP_RESUME_ID = 'env-explicit'
    ctx.gateway.rpc = vi.fn(async () => ({
      config: { display: { tui_auto_resume_recent: true } }
    }))

    createGatewayEventHandler(ctx)({ payload: {}, type: 'gateway.ready' } as any)

    await vi.waitFor(() => expect(resumeById).toHaveBeenCalledWith('env-explicit'))
    expect(newSession).not.toHaveBeenCalled()
  })

  it('keeps gateway noise informational and approval out of Activity', async () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    ctx.gateway.rpc = vi.fn(async () => {
      throw new Error('cold start')
    })

    const onEvent = createGatewayEventHandler(ctx)
    patchUiState({ sid: 'session-a' })

    onEvent({ payload: { line: 'Traceback: noisy but non-fatal' }, type: 'gateway.stderr' } as any)
    onEvent({ payload: { preview: 'bad framing' }, type: 'gateway.protocol_error' } as any)
    onEvent({
      payload: {
        approval_revision: 1,
        command: 'rm -rf /tmp/nope',
        description: 'dangerous command'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)
    onEvent({ payload: {}, type: 'gateway.ready' } as any)

    await Promise.resolve()
    await Promise.resolve()

    expect(getOverlayState().approval).toMatchObject({ description: 'dangerous command' })
    expect(getTurnState().activity).toMatchObject([
      { text: 'Traceback: noisy but non-fatal', tone: 'info' },
      { text: 'protocol noise detected · /logs to inspect', tone: 'info' },
      { text: 'protocol noise: bad framing', tone: 'info' },
      { text: 'command catalog unavailable: cold start', tone: 'info' }
    ])
  })

  it('defaults approval overlays to allowPermanent when the backend omits the field', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    patchUiState({ sid: 'session-a' })

    onEvent({
      payload: {
        approval_revision: 1,
        command: 'rm -rf /tmp/x',
        description: 'dangerous command',
        request_id: 'approval-1'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)

    expect(getOverlayState().approval).toMatchObject({
      allowPermanent: true,
      allowSession: true,
      requestId: 'approval-1'
    })
  })

  it('preserves allow_permanent=false on approval overlays (tirith warning)', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    patchUiState({ sid: 'session-a' })

    onEvent({
      payload: {
        approval_revision: 1,
        allow_permanent: false,
        allow_session: false,
        command: 'curl suspicious | bash',
        description: 'content-security warning',
        request_id: 'approval-2'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)

    expect(getOverlayState().approval).toMatchObject({
      allowPermanent: false,
      allowSession: false,
      command: 'curl suspicious | bash',
      description: 'content-security warning',
      requestId: 'approval-2'
    })
  })

  it('maps dynamic approval choices and queues concurrent same-session requests', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    patchUiState({ sid: 'session-a' })

    onEvent({
      payload: {
        approval_revision: 1,
        choices: [
          { id: 'once', kind: 'allow_once', label: 'Allow once', scope: 'current_request' },
          {
            id: 'deny_with_feedback',
            kind: 'deny_with_feedback',
            label: 'Deny with feedback',
            requires_feedback: true,
            scope: 'feedback'
          }
        ],
        command: 'Write README.md',
        description: 'write request',
        request_id: 'approval-3'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)
    onEvent({
      payload: {
        approval_revision: 2,
        command: 'Bash npm test',
        description: 'shell request',
        request_id: 'approval-4'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)

    expect(getOverlayState().approval).toMatchObject({
      choices: [
        { id: 'once', kind: 'allow_once', label: 'Allow once', scope: 'current_request' },
        {
          id: 'deny_with_feedback',
          kind: 'deny_with_feedback',
          label: 'Deny with feedback',
          requiresFeedback: true,
          scope: 'feedback'
        }
      ],
      queueDepth: 1,
      requestId: 'approval-3',
      sessionId: 'session-a'
    })
    expect(getOverlayState().approvalQueue).toMatchObject([
      {
        command: 'Bash npm test',
        description: 'shell request',
        requestId: 'approval-4',
        sessionId: 'session-a'
      }
    ])
  })

  it('retires the exact visible approval when the gateway cancels it', () => {
    const onEvent = createGatewayEventHandler(buildCtx([]))
    patchUiState({ sid: 'session-a', status: 'ready' })

    onEvent({
      payload: {
        approval_revision: 4,
        command: 'Write README.md',
        description: 'write request',
        request_id: 'approval-cancelled'
      },
      session_id: 'session-a',
      type: 'approval.request'
    } as any)
    onEvent({
      payload: { approval_revision: 5, request_id: 'approval-cancelled' },
      session_id: 'session-a',
      type: 'approval.retired'
    } as any)

    expect(getOverlayState().approval).toBeNull()
    expect(getOverlayState().approvalQueue).toEqual([])
    expect(getUiState().status).toBe(VOICE_STATUS.ready)
  })

  it('still surfaces terminal turn failures as errors', () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    const onEvent = createGatewayEventHandler(ctx)

    onEvent({ payload: { message: 'boom' }, type: 'error' } as any)

    expect(getTurnState().activity).toMatchObject([{ text: 'boom', tone: 'error' }])
    expect(ctx.system.sys).toHaveBeenCalledWith('Turn failed · boom · Retry or open /logs')
  })

  it('accepts timeout/error subagent terminal statuses and ignores stale live events', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    onEvent({
      payload: { goal: 'timeout child', subagent_id: 'sa-timeout', task_index: 0 },
      type: 'subagent.start'
    } as any)
    onEvent({
      payload: { goal: 'timeout child', status: 'timeout', subagent_id: 'sa-timeout', task_index: 0 },
      type: 'subagent.complete'
    } as any)

    expect(getTurnState().subagents.find(s => s.id === 'sa-timeout')?.status).toBe('timeout')

    // Late start/spawn updates must not clobber terminal timeout/error states.
    onEvent({
      payload: { goal: 'timeout child', subagent_id: 'sa-timeout', task_index: 0 },
      type: 'subagent.start'
    } as any)
    onEvent({
      payload: { goal: 'timeout child', subagent_id: 'sa-timeout', task_index: 0 },
      type: 'subagent.spawn_requested'
    } as any)

    expect(getTurnState().subagents.find(s => s.id === 'sa-timeout')?.status).toBe('timeout')

    onEvent({
      payload: { goal: 'error child', subagent_id: 'sa-error', task_index: 1 },
      type: 'subagent.start'
    } as any)
    onEvent({
      payload: { goal: 'error child', status: 'error', subagent_id: 'sa-error', task_index: 1 },
      type: 'subagent.complete'
    } as any)

    expect(getTurnState().subagents.find(s => s.id === 'sa-error')?.status).toBe('error')
  })

  it('normalizes unknown subagent.complete statuses to completed', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    onEvent({
      payload: { goal: 'weird child', subagent_id: 'sa-weird', task_index: 2 },
      type: 'subagent.start'
    } as any)
    onEvent({
      payload: { goal: 'weird child', status: 'mystery_status', subagent_id: 'sa-weird', task_index: 2 },
      type: 'subagent.complete'
    } as any)

    expect(getTurnState().subagents.find(s => s.id === 'sa-weird')?.status).toBe('completed')
  })

  it('nudges toward /agents on the first spawn_requested of a turn', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.spawn_requested'
    } as any)

    const hints = getTurnState().activity.filter(a => a.text.includes('/agents'))
    expect(hints).toHaveLength(1)
    expect(hints[0]).toMatchObject({ tone: 'info' })
  })

  it('nudges toward /agents on subagent.start (spawn_requested dropped in CLI path)', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    // In the real CLI→gateway path the delegate callback drops
    // spawn_requested, so `start` is the first event the TUI sees.
    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.start'
    } as any)

    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(1)
  })

  it('nudges at most once per turn and resets on the next message.start', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    // Multiple spawns in one turn → a single hint.
    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.start'
    } as any)
    onEvent({
      payload: { goal: 'child b', subagent_id: 'sa-b', task_index: 1 },
      type: 'subagent.start'
    } as any)
    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(1)

    // New turn clears activity AND the once-per-turn guard → nudges again.
    onEvent({ payload: {}, type: 'message.start' } as any)
    onEvent({
      payload: { goal: 'child c', subagent_id: 'sa-c', task_index: 0 },
      type: 'subagent.start'
    } as any)
    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(1)
  })

  it('does not nudge when the /agents overlay is already open', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    // User already has the dashboard open → nothing to advertise.
    patchOverlayState({ agents: true })

    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.start'
    } as any)

    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(0)
  })

  it('nudges if the /agents overlay is closed mid-turn while delegation continues', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    // Overlay open on the first delegation event → suppressed, but the
    // turn's nudge credit must NOT be burned (the user is watching).
    patchOverlayState({ agents: true })
    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.start'
    } as any)
    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(0)

    // User closes the dashboard mid-turn → the next delegation event nudges.
    patchOverlayState({ agents: false })
    onEvent({
      payload: { goal: 'child b', subagent_id: 'sa-b', task_index: 1 },
      type: 'subagent.start'
    } as any)
    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(1)
  })

  it('does not nudge when display.tui_agents_nudge is false', async () => {
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    // config.get → full returns the disable flag.
    ctx.gateway.rpc = vi.fn(async (method: string) =>
      method === 'config.get' ? { config: { display: { tui_agents_nudge: false } } } : null
    )
    const onEvent = createGatewayEventHandler(ctx)

    // Config fetch starts once the gateway is ready; let it resolve before any
    // spawn (mirrors real usage — config lands well before first delegation).
    onEvent({ payload: {}, type: 'gateway.ready' } as any)
    await Promise.resolve()
    await Promise.resolve()

    onEvent({
      payload: { goal: 'child a', subagent_id: 'sa-a', task_index: 0 },
      type: 'subagent.start'
    } as any)

    expect(getTurnState().activity.filter(a => a.text.includes('/agents'))).toHaveLength(0)
  })

  it('keepBusy interrupt holds busy until the gateway settles and suppresses the cancelled turn’s final_response', () => {
    // Force-send: interrupt holds busy so the drain waits for the real settle
    // instead of racing it (the race duplicated the bubble, leaked a "queued: …"
    // note, and surfaced the cancelled turn's "Operation interrupted…" reply).
    const appended: Msg[] = []
    const ctx = buildCtx(appended)
    ctx.gateway.gw.request = vi.fn(async () => ({ status: 'interrupted' }))
    const onEvent = createGatewayEventHandler(ctx)

    patchUiState({ sid: 'sess-1' })
    onEvent({ payload: {}, type: 'message.start' } as any)
    expect(getUiState().busy).toBe(true)

    turnController.interruptTurn(
      { appendMessage: (msg: Msg) => appended.push(msg), gw: ctx.gateway.gw, sid: 'sess-1', sys: ctx.system.sys },
      { keepBusy: true }
    )

    // Held busy: the drain effect keys off busy→false, so it must not fire yet.
    expect(getUiState().busy).toBe(true)

    // The cancelled turn settles with a backend interrupted final_response.
    const before = appended.length
    onEvent({
      payload: { text: 'Operation interrupted: waiting for model response (4.1s elapsed).' },
      type: 'message.complete'
    } as any)

    // Settle flips busy false (the single drain edge) and the backend
    // "Operation interrupted…" line is suppressed (not appended).
    expect(getUiState().busy).toBe(false)
    expect(appended.slice(before).some(m => typeof m.text === 'string' && m.text.includes('Operation interrupted'))).toBe(
      false
    )
  })

  it('persists an abandoned clarify when its typed tool settlement arrives', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    patchOverlayState({
      clarify: { choices: ['Scope A', 'Scope B'], question: 'How do you want to scope?', requestId: 'req-1' }
    })

    toolLifecycleDisplayEvents().forEach(onEvent as any)

    const record = appended.find(msg => msg.role === 'system' && msg.text.startsWith('ask How do you want to scope?'))
    expect(record).toBeDefined()
    expect(record?.text).toContain('1. Scope A')
    expect(record?.text).toContain('2. Scope B')
    expect(record?.text).toContain('timed out — no selection')
    // The live overlay is cleared so it doesn't double-render with the record.
    expect(getOverlayState().clarify).toBeNull()
  })

  it('only persists an abandoned clarify once when a settlement is replayed', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    patchOverlayState({
      clarify: { choices: ['A'], question: 'Pick?', requestId: 'req-3' }
    })

    toolLifecycleDisplayEvents().forEach(onEvent as any)
    onEvent(settledToolDisplayEvent(4) as any)

    const records = appended.filter(msg => msg.role === 'system' && msg.text.startsWith('ask Pick?'))
    expect(records).toHaveLength(1)
  })

  it('does not flush the clarify overlay when another typed tool settles', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    patchOverlayState({
      clarify: { choices: ['A', 'B'], question: 'Pick?', requestId: 'req-4' }
    })

    toolLifecycleDisplayEvents('search', 'tool-1').forEach(onEvent as any)

    expect(appended.some(msg => msg.role === 'system' && msg.text.startsWith('ask '))).toBe(false)
    expect(getOverlayState().clarify).not.toBeNull()
  })

  it('does not persist when an answered clarify is gone before typed settlement', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    toolLifecycleDisplayEvents().forEach(onEvent as any)

    expect(appended.some(msg => msg.role === 'system' && msg.text.startsWith('ask '))).toBe(false)
  })

  it('does not flush the clarify overlay for a rejected stale settlement', () => {
    const appended: Msg[] = []
    const onEvent = createGatewayEventHandler(buildCtx(appended))

    patchUiState({ sid: 'session-1' })
    resetDisplayState('session-1')
    patchOverlayState({ clarify: { choices: ['A'], question: 'Pick?', requestId: 'req-5' } })

    onEvent(toolLifecycleDisplayEvents('search', 'tool-1')[0] as any)
    onEvent(settledToolDisplayEvent(1) as any)

    expect(appended.some(msg => msg.role === 'system' && msg.text.startsWith('ask '))).toBe(false)
    expect(getOverlayState().clarify).not.toBeNull()
    expect(getDisplayState().issues.at(-1)?.code).toBe('stale_sequence')
  })

  // ── Quota notice (Strategy B) ──────────────────────────────────────
  describe('quota notice', () => {
    it('shows a notice immediately when idle (no turn in flight)', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({
        payload: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ quota exhausted' },
        type: 'notification.show'
      } as any)

      expect(getUiState().notice).toMatchObject({
        key: 'quota.depleted',
        kind: 'sticky',
        level: 'error',
        text: '✕ quota exhausted'
      })
    })

    it('holds a notice arriving mid-turn (busy) and flushes it at message.complete', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({ payload: {}, type: 'message.start' } as any)
      expect(getUiState().busy).toBe(true)

      onEvent({
        payload: { key: 'quota.90', kind: 'sticky', level: 'warn', text: '⚠ 90% used' },
        type: 'notification.show'
      } as any)

      // Mid-turn: busy wins, notice is held, not visible yet.
      expect(getUiState().notice).toBeNull()

      onEvent({ payload: { text: 'done' }, type: 'message.complete' } as any)

      // Turn end flushes the held notice.
      expect(getUiState().notice).toMatchObject({ key: 'quota.90', text: '⚠ 90% used' })
    })

    it('flushes a held notice at interruptTurn (turn-end via ctrl-c)', () => {
      vi.useFakeTimers()

      try {
        const ctx = buildCtx([])
        ctx.gateway.gw.request = vi.fn(async () => ({ status: 'interrupted' }))
        const onEvent = createGatewayEventHandler(ctx)

        patchUiState({ sid: 'sess-1' })
        onEvent({ payload: {}, type: 'message.start' } as any)
        onEvent({
          payload: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ out' },
          type: 'notification.show'
        } as any)
        expect(getUiState().notice).toBeNull()

        turnController.interruptTurn({
          appendMessage: vi.fn(),
          gw: ctx.gateway.gw,
          sid: 'sess-1',
          sys: ctx.system.sys
        })

        expect(getUiState().notice).toMatchObject({ key: 'quota.depleted', text: '✕ out' })
      } finally {
        vi.runAllTimers()
        vi.useRealTimers()
      }
    })

    it('flushes a held notice at recordError (turn-end via error)', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({ payload: {}, type: 'message.start' } as any)
      onEvent({
        payload: { key: 'quota.90', kind: 'sticky', level: 'warn', text: '⚠ 90% used' },
        type: 'notification.show'
      } as any)
      expect(getUiState().notice).toBeNull()

      onEvent({ payload: { message: 'boom' }, type: 'error' } as any)

      expect(getUiState().notice).toMatchObject({ key: 'quota.90', text: '⚠ 90% used' })
    })

    it('latest-wins: a second mid-turn notice replaces the first held one', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({ payload: {}, type: 'message.start' } as any)
      onEvent({
        payload: { key: 'quota.90', kind: 'sticky', level: 'warn', text: '⚠ 90% used' },
        type: 'notification.show'
      } as any)
      onEvent({
        payload: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ exhausted' },
        type: 'notification.show'
      } as any)

      onEvent({ payload: { text: 'done' }, type: 'message.complete' } as any)

      // Only the latest held notice surfaces.
      expect(getUiState().notice).toMatchObject({ key: 'quota.depleted', text: '✕ exhausted' })
    })

    it('clears a visible notice only when the clear key matches (no-op otherwise)', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({
        payload: { key: 'quota.grant_used', kind: 'sticky', level: 'warn', text: '⚠ grant spent' },
        type: 'notification.show'
      } as any)
      expect(getUiState().notice).not.toBeNull()

      // Stale/late clear for a DIFFERENT key must not wipe the newer notice.
      onEvent({ payload: { key: 'quota.something_else' }, type: 'notification.clear' } as any)
      expect(getUiState().notice).toMatchObject({ key: 'quota.grant_used' })

      // Matching key clears.
      onEvent({ payload: { key: 'quota.grant_used' }, type: 'notification.clear' } as any)
      expect(getUiState().notice).toBeNull()
    })

    it('drops a held pending notice on a matching clear before it can surface', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({ payload: {}, type: 'message.start' } as any)
      onEvent({
        payload: { key: 'quota.grant_used', kind: 'sticky', level: 'warn', text: '⚠ grant spent' },
        type: 'notification.show'
      } as any)
      // Clear arrives mid-turn before the held notice flushes.
      onEvent({ payload: { key: 'quota.grant_used' }, type: 'notification.clear' } as any)

      onEvent({ payload: { text: 'done' }, type: 'message.complete' } as any)

      // Nothing surfaces — the pending notice was dropped by the matching clear.
      expect(getUiState().notice).toBeNull()
    })

    it('a ttl notice self-expires after ttl_ms when applied while idle', () => {
      vi.useFakeTimers()

      try {
        const onEvent = createGatewayEventHandler(buildCtx([]))

        onEvent({
          payload: { key: 'quota.restored', kind: 'ttl', level: 'success', text: '✓ access restored', ttl_ms: 8000 },
          type: 'notification.show'
        } as any)
        expect(getUiState().notice).toMatchObject({ key: 'quota.restored' })

        vi.advanceTimersByTime(7999)
        expect(getUiState().notice).not.toBeNull()

        vi.advanceTimersByTime(2)
        expect(getUiState().notice).toBeNull()
      } finally {
        vi.useRealTimers()
      }
    })

    it('R3-C2: a ttl notice self-expires even when statusTimer is also armed (timer isolation)', () => {
      // Regression guard for the whole reason `noticeTimer` is a separate
      // timer from `statusTimer`. A concurrent `status.update` (goal path)
      // arms `statusTimer` via restoreStatusAfter; if the two timers shared
      // a slot, clearing statusTimer would cancel the TTL and the notice
      // would never self-expire.
      vi.useFakeTimers()

      try {
        const ctx = buildCtx([])
        const onEvent = createGatewayEventHandler(ctx)

        // 1. While idle, show a ttl notice → applies immediately, arms noticeTimer.
        onEvent({
          payload: { key: 'quota.restored', kind: 'ttl', level: 'success', text: '✓ restored', ttl_ms: 8000 },
          type: 'notification.show'
        } as any)
        expect(getUiState().notice).toMatchObject({ key: 'quota.restored' })

        // 2. A goal status.update arms turnController.statusTimer (via restoreStatusAfter).
        onEvent({
          payload: { kind: 'goal', text: '✓ Goal achieved: some reason' },
          type: 'status.update'
        } as any)
        // statusTimer is now live; notice must still be visible.
        expect(getUiState().notice).toMatchObject({ key: 'quota.restored' })

        // 3. Advance past the TTL — the notice's own dedicated timer fires.
        vi.advanceTimersByTime(8001)

        // 4. Notice self-expired: statusTimer did NOT cancel noticeTimer.
        expect(getUiState().notice).toBeNull()
      } finally {
        vi.runAllTimers()
        vi.useRealTimers()
      }
    })

    it('starts the ttl clock when the notice becomes VISIBLE (at turn end), not on arrival', () => {
      vi.useFakeTimers()

      try {
        const onEvent = createGatewayEventHandler(buildCtx([]))

        onEvent({ payload: {}, type: 'message.start' } as any)
        onEvent({
          payload: { key: 'quota.restored', kind: 'ttl', level: 'success', text: '✓ restored', ttl_ms: 8000 },
          type: 'notification.show'
        } as any)

        // Long busy turn: the TTL must NOT have started while held.
        vi.advanceTimersByTime(10_000)
        expect(getUiState().notice).toBeNull()

        onEvent({ payload: { text: 'done' }, type: 'message.complete' } as any)
        expect(getUiState().notice).toMatchObject({ key: 'quota.restored' })

        // Full 8s starts now (on apply), so it survives nearly that long.
        vi.advanceTimersByTime(7999)
        expect(getUiState().notice).not.toBeNull()
        vi.advanceTimersByTime(2)
        expect(getUiState().notice).toBeNull()
      } finally {
        vi.useRealTimers()
      }
    })

    it('latest-wins cancels a prior ttl timer so it cannot wipe the newer notice', () => {
      vi.useFakeTimers()

      try {
        const onEvent = createGatewayEventHandler(buildCtx([]))

        onEvent({
          payload: { id: 'a', key: 'quota.restored', kind: 'ttl', level: 'success', text: '✓ a', ttl_ms: 5000 },
          type: 'notification.show'
        } as any)

        vi.advanceTimersByTime(4000)

        // A newer sticky arrives before the first's TTL fires.
        onEvent({
          payload: { id: 'b', key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ b' },
          type: 'notification.show'
        } as any)
        expect(getUiState().notice).toMatchObject({ id: 'b' })

        // The first notice's stale TTL must NOT clear the newer one.
        vi.advanceTimersByTime(2000)
        expect(getUiState().notice).toMatchObject({ id: 'b', text: '✕ b' })
      } finally {
        vi.useRealTimers()
      }
    })

    it('sticky survives a turn: applied with no pending notice does not clear it', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      // A standing sticky notice from a prior turn.
      onEvent({
        payload: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ exhausted' },
        type: 'notification.show'
      } as any)
      expect(getUiState().notice).toMatchObject({ key: 'quota.depleted' })

      // A new turn runs with NO new notice arriving.
      onEvent({ payload: {}, type: 'message.start' } as any)
      onEvent({ payload: { text: 'reply' }, type: 'message.complete' } as any)

      // The standing sticky must REappear untouched at turn end.
      expect(getUiState().notice).toMatchObject({ key: 'quota.depleted', text: '✕ exhausted' })
    })

    it('reset()/fullReset() clears pending + timer + visible notice (no cross-session leak)', () => {
      vi.useFakeTimers()

      try {
        const onEvent = createGatewayEventHandler(buildCtx([]))

        // Session A: a visible sticky + a held pending notice mid-turn.
        onEvent({
          payload: { key: 'quota.depleted', kind: 'sticky', level: 'error', text: '✕ A cut' },
          type: 'notification.show'
        } as any)
        onEvent({ payload: {}, type: 'message.start' } as any)
        onEvent({
          payload: { key: 'quota.90', kind: 'sticky', level: 'warn', text: '⚠ A 90%' },
          type: 'notification.show'
        } as any)
        expect(getUiState().notice).toMatchObject({ key: 'quota.depleted' })

        // Session boundary.
        turnController.fullReset()
        expect(getUiState().notice).toBeNull()

        // Session B: a turn ends with nothing held — A's notice must not bleed in.
        onEvent({ payload: {}, type: 'message.start' } as any)
        onEvent({ payload: { text: 'B reply' }, type: 'message.complete' } as any)
        expect(getUiState().notice).toBeNull()
      } finally {
        vi.runAllTimers()
        vi.useRealTimers()
      }
    })

    it('ignores a notification.show with no text', () => {
      const onEvent = createGatewayEventHandler(buildCtx([]))

      onEvent({ payload: { key: 'quota.90', level: 'warn' }, type: 'notification.show' } as any)
      expect(getUiState().notice).toBeNull()
    })
  })

})
