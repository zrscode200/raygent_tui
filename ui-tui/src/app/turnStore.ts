import { atom } from 'nanostores'
import { useSyncExternalStore } from 'react'

import type { DelegationStatusResponse } from '../gatewayTypes.js'
import { isTodoDone } from '../lib/liveProgress.js'
import type { ActiveTool, ActivityItem, Msg, SubagentProgress, SubagentStatus, TodoItem } from '../types.js'

const buildTurnState = (): TurnState => ({
  activity: [],
  outcome: '',
  reasoning: '',
  reasoningActive: false,
  reasoningStreaming: false,
  reasoningTokens: 0,
  streamPendingTools: [],
  streamSegments: [],
  streaming: '',
  subagents: [],
  todoCollapsed: false,
  todos: [],
  toolTokens: 0,
  tools: [],
  turnTrail: []
})

export const $turnState = atom<TurnState>(buildTurnState())

export const getTurnState = () => $turnState.get()

const subscribeTurn = (cb: () => void) => $turnState.listen(() => cb())

export const useTurnSelector = <T>(selector: (state: TurnState) => T): T =>
  useSyncExternalStore(
    subscribeTurn,
    () => selector($turnState.get()),
    () => selector($turnState.get())
  )

export const patchTurnState = (next: Partial<TurnState> | ((state: TurnState) => TurnState)) =>
  $turnState.set(typeof next === 'function' ? next($turnState.get()) : { ...$turnState.get(), ...next })

export const toggleTodoCollapsed = () => patchTurnState(state => ({ ...state, todoCollapsed: !state.todoCollapsed }))

const ACTIVE_ROW_STATUSES = new Set<SubagentStatus>([
  'completed',
  'error',
  'failed',
  'interrupted',
  'queued',
  'running',
  'timeout'
])

const TERMINAL_SUBAGENT_STATUSES = new Set<SubagentStatus>([
  'completed',
  'error',
  'failed',
  'interrupted',
  'timeout'
])

const normalizeActiveRowStatus = (status: unknown): SubagentStatus => {
  if (typeof status !== 'string') {
    return 'running'
  }

  const normalized = status.toLowerCase() as SubagentStatus

  return ACTIVE_ROW_STATUSES.has(normalized) ? normalized : 'running'
}

export const mergeDelegationActiveRows = (r: DelegationStatusResponse | null | undefined) => {
  const rows = r?.active

  if (!Array.isArray(rows)) {
    return
  }

  if (rows.length === 0) {
    patchTurnState(state => ({
      ...state,
      subagents: state.subagents.filter(item => TERMINAL_SUBAGENT_STATUSES.has(item.status))
    }))
    return
  }

  const liveRows: SubagentProgress[] = rows.flatMap((row, index) => {
    if (!row.subagent_id) {
      return []
    }

    return [
      {
        agentType: row.agent_type ?? undefined,
        depth: row.depth ?? 1,
        goal: row.goal ?? 'subagent',
        id: row.subagent_id,
        index,
        model: row.model ?? undefined,
        notes: [],
        parentId: row.parent_id ?? null,
        startedAt: typeof row.started_at === 'number' ? row.started_at * 1000 : undefined,
        status: normalizeActiveRowStatus(row.status),
        taskCount: 1,
        thinking: [],
        toolCount: row.tool_count ?? 0,
        tools: [],
        toolsets: row.toolsets
      }
    ]
  })

  patchTurnState(state => {
    const existingById = new Map(state.subagents.map(item => [item.id, item]))
    const byId = new Map(
      state.subagents
        .filter(item => TERMINAL_SUBAGENT_STATUSES.has(item.status))
        .map(item => [item.id, item])
    )

    liveRows.forEach(row => {
      const existing = existingById.get(row.id)
      if (!existing) {
        byId.set(row.id, row)
        return
      }

      byId.set(row.id, {
        ...existing,
        agentType: row.agentType ?? existing.agentType,
        depth: row.depth,
        goal: row.goal || existing.goal,
        index: row.index,
        model: row.model ?? existing.model,
        parentId: row.parentId ?? existing.parentId,
        startedAt: row.startedAt ?? existing.startedAt,
        status: TERMINAL_SUBAGENT_STATUSES.has(existing.status) ? existing.status : row.status,
        taskCount: row.taskCount,
        toolCount: row.toolCount,
        toolsets: row.toolsets ?? existing.toolsets
      })
    })

    return {
      ...state,
      subagents: [...byId.values()].sort((a, b) => a.depth - b.depth || a.index - b.index)
    }
  })
}

export const archiveDoneTodos = () => archiveTodosAtTurnEnd()

export const archiveTodosAtTurnEnd = () => {
  const state = $turnState.get()

  if (!state.todos.length) {
    return []
  }

  const done = isTodoDone(state.todos)

  const msg: Msg = {
    kind: 'trail',
    role: 'system',
    text: '',
    todos: state.todos,
    ...(done ? { todoCollapsedByDefault: true } : { todoIncomplete: true })
  }

  patchTurnState({ todoCollapsed: false, todos: [] })

  return [msg]
}

export const resetTurnState = () => $turnState.set(buildTurnState())

export interface TurnState {
  activity: ActivityItem[]
  outcome: string
  reasoning: string
  reasoningActive: boolean
  reasoningStreaming: boolean
  reasoningTokens: number
  streamPendingTools: string[]
  streamSegments: Msg[]
  streaming: string
  subagents: SubagentProgress[]
  todoCollapsed: boolean
  todos: TodoItem[]
  toolTokens: number
  tools: ActiveTool[]
  turnTrail: string[]
}
