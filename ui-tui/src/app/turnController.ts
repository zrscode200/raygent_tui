import { VOICE_STATUS } from '../content/voice.js'
import type { SessionInterruptResponse, SubagentEventPayload } from '../gatewayTypes.js'
import type { ActivityItem, Msg, SubagentProgress } from '../types.js'

import type { Notice } from './interfaces.js'
import { resetFlowOverlays } from './overlayStore.js'
import { pushSnapshot } from './spawnHistoryStore.js'
import { getTurnState, patchTurnState, resetTurnState } from './turnStore.js'
import { getUiState, patchUiState } from './uiStore.js'

const INTERRUPT_COOLDOWN_MS = 1500
const ACTIVITY_LIMIT = 8

export interface InterruptDeps {
  appendMessage: (msg: Msg) => void
  gw: { request: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T> }
  sid: string
  sys: (text: string) => void
}

type Timer = null | ReturnType<typeof setTimeout>

const clear = (timer: Timer): null => {
  if (timer) {
    clearTimeout(timer)
  }

  return null
}

class TurnController {
  interrupted = false
  lastStatusNote = ''
  persistSpawnTree?: (subagents: SubagentProgress[], sessionId: null | string) => Promise<void>
  protocolWarned = false
  statusTimer: Timer = null

  private activityId = 0
  private pendingNotice: Notice | null = null
  private noticeTimer: Timer = null
  private noticeIdSeq = 0

  clearStatusTimer() {
    this.statusTimer = clear(this.statusTimer)
  }

  showNotice(notice: Notice) {
    const stamped: Notice = { ...notice, id: notice.id || `n${++this.noticeIdSeq}` }

    if (getUiState().busy) {
      this.pendingNotice = stamped

      return
    }

    this.applyNotice(stamped)
  }

  clearNotice(key?: string) {
    if (this.pendingNotice?.key === key) {
      this.pendingNotice = null
    }

    if (getUiState().notice?.key === key) {
      this.clearNoticeTimer()
      patchUiState({ notice: null })
    }
  }

  private applyNotice(notice: Notice) {
    this.clearNoticeTimer()
    patchUiState({ notice })

    if (notice.kind === 'ttl' && typeof notice.ttl_ms === 'number' && notice.ttl_ms > 0) {
      const id = notice.id

      this.noticeTimer = setTimeout(() => {
        this.noticeTimer = null

        if (getUiState().notice?.id === id) {
          patchUiState({ notice: null })
        }
      }, notice.ttl_ms)
    }
  }

  private clearNoticeTimer() {
    this.noticeTimer = clear(this.noticeTimer)
  }

  private flushPendingNotice() {
    if (!this.pendingNotice) {
      return
    }

    const notice = this.pendingNotice

    this.pendingNotice = null
    this.applyNotice(notice)
  }

  private clearNoticeState() {
    this.pendingNotice = null
    this.clearNoticeTimer()

    if (getUiState().notice) {
      patchUiState({ notice: null })
    }
  }

  idle() {
    patchTurnState({ subagents: [] })
    patchUiState({ busy: false })
    resetFlowOverlays()
  }

  interruptTurn({ gw, sid, sys }: InterruptDeps, opts: { keepBusy?: boolean } = {}) {
    this.interrupted = true
    gw.request<SessionInterruptResponse>('session.interrupt', { session_id: sid }).catch(() => {})

    this.idle()
    patchTurnState({ activity: [], outcome: '' })
    sys('interrupted')
    this.clearStatusTimer()

    if (opts.keepBusy) {
      patchUiState({ busy: true, status: VOICE_STATUS.interrupting })

      return
    }

    patchUiState({ status: VOICE_STATUS.interrupted })
    this.statusTimer = setTimeout(() => {
      this.statusTimer = null
      patchUiState({ status: VOICE_STATUS.ready })
    }, INTERRUPT_COOLDOWN_MS)
    this.flushPendingNotice()
  }

  pushActivity(text: string, tone: ActivityItem['tone'] = 'info', replaceText?: string) {
    patchTurnState(state => {
      const base = replaceText ? state.activity.filter(item => item.text !== replaceText) : state.activity
      const tail = base.at(-1)

      if (tail?.text === text && tail.tone === tone) {
        return state
      }

      return {
        ...state,
        activity: [...base, { id: ++this.activityId, text, tone }].slice(-ACTIVITY_LIMIT)
      }
    })
  }

  recordError() {
    this.idle()
    this.clearStatusTimer()
    this.flushPendingNotice()
  }

  recordMessageComplete(payload: { rendered?: string; text?: string }) {
    const finalText = (payload.text ?? payload.rendered ?? '').trimStart()
    const wasInterrupted = this.interrupted
    const finishedSubagents = getTurnState().subagents
    const sessionId = getUiState().sid

    if (finishedSubagents.length > 0) {
      pushSnapshot(finishedSubagents, { sessionId, startedAt: null })
      void this.persistSpawnTree?.(finishedSubagents, sessionId)
    }

    this.idle()
    this.interrupted = false
    patchTurnState({ activity: [], outcome: '' })
    this.flushPendingNotice()

    return {
      finalMessages: finalText ? ([{ role: 'assistant', text: finalText }] satisfies Msg[]) : [],
      finalText,
      wasInterrupted
    }
  }

  reset() {
    this.clearStatusTimer()
    this.idle()
    this.interrupted = false
    this.lastStatusNote = ''
    this.protocolWarned = false
    this.clearNoticeState()
    patchTurnState({ activity: [], outcome: '' })
  }

  fullReset() {
    this.reset()
    resetTurnState()
  }

  startMessage() {
    const currentActivity = getTurnState().activity
    const yieldingNoticeKey = getUiState().notice?.key

    this.interrupted = false

    if (yieldingNoticeKey === 'quota.usage' || yieldingNoticeKey === 'quota.grant_used') {
      this.clearNotice(yieldingNoticeKey)
    }

    patchUiState({ busy: true })
    patchTurnState({
      activity: currentActivity,
      outcome: '',
      subagents: []
    })
  }

  upsertSubagent(
    payload: SubagentEventPayload,
    patch: (current: SubagentProgress) => Partial<SubagentProgress>,
    options: { createIfMissing?: boolean } = { createIfMissing: true }
  ) {
    const id = payload.subagent_id || `sa:${payload.task_index}:${payload.goal || 'subagent'}`

    patchTurnState(state => {
      const existing = state.subagents.find(item => item.id === id)

      if (!existing && !options.createIfMissing) {
        return state
      }

      const base: SubagentProgress = existing ?? {
        agentType: payload.agent_type,
        depth: payload.depth ?? 0,
        goal: payload.goal,
        id,
        index: payload.task_index,
        model: payload.model,
        notes: [],
        parentId: payload.parent_id ?? null,
        startedAt: Date.now(),
        status: 'running',
        taskCount: payload.task_count ?? 1,
        thinking: [],
        toolCount: payload.tool_count ?? 0,
        tools: [],
        toolsets: payload.toolsets
      }

      const outputTail = payload.output_tail
        ? payload.output_tail.map(event => ({
            isError: Boolean(event.is_error),
            preview: String(event.preview ?? ''),
            tool: String(event.tool ?? 'tool')
          }))
        : base.outputTail

      const next: SubagentProgress = {
        ...base,
        agentType: payload.agent_type ?? base.agentType,
        apiCalls: payload.api_calls ?? base.apiCalls,
        costUsd: payload.cost_usd ?? base.costUsd,
        depth: payload.depth ?? base.depth,
        filesRead: payload.files_read ?? base.filesRead,
        filesWritten: payload.files_written ?? base.filesWritten,
        goal: payload.goal || base.goal,
        inputTokens: payload.input_tokens ?? base.inputTokens,
        iteration: payload.iteration ?? base.iteration,
        model: payload.model ?? base.model,
        outputTail,
        outputTokens: payload.output_tokens ?? base.outputTokens,
        parentId: payload.parent_id ?? base.parentId,
        reasoningTokens: payload.reasoning_tokens ?? base.reasoningTokens,
        taskCount: payload.task_count ?? base.taskCount,
        toolCount: payload.tool_count ?? base.toolCount,
        toolsets: payload.toolsets ?? base.toolsets,
        ...patch(base)
      }

      const subagents = existing
        ? state.subagents.map(item => (item.id === id ? next : item))
        : [...state.subagents, next].sort((left, right) => left.depth - right.depth || left.index - right.index)

      return { ...state, subagents }
    })
  }
}

export const turnController = new TurnController()

export type { TurnController }
