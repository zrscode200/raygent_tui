import { writeFileSync } from 'node:fs'

import type { ScrollBoxHandle } from '@raygent/ink'
import { evictInkCaches } from '@raygent/ink'
import { type RefObject, useCallback } from 'react'

import { buildSetupRequiredSections, SETUP_REQUIRED_TITLE } from '../content/setup.js'
import { VOICE_STATUS } from '../content/voice.js'
import { parseDisplayReplay } from '../displayTypes.js'
import { buildHydratedDisplayHistory, displayCapabilitiesMessage } from '../domain/displayTimeline.js'
import { introMsg } from '../domain/messages.js'
import { ZERO } from '../domain/usage.js'
import { withDefaultSessionCwd } from '../domain/workspace.js'
import { type GatewayClient } from '../gatewayClient.js'
import type {
  SessionActivateResponse,
  SessionCloseResponse,
  SessionCreateParams,
  SessionCreateResponse,
  SessionInflightTurn,
  SessionRecoveryInfo,
  SessionResumeResponse,
  SessionTitleResponse,
  SetupStatusResponse
} from '../gatewayTypes.js'
import { asRpcResult } from '../lib/rpc.js'
import type { Msg, PanelSection, SessionInfo, Usage } from '../types.js'

import { hydratePendingApprovalRequests } from './approvalRequests.js'
import { resetDelegationState } from './delegationStore.js'
import {
  forgetDisplayState,
  getDisplayState,
  hydrateDisplayState,
  hydrateDisplayStateWithLiveCache,
  pushDisplayDiagnostic,
  reconcileDisplayState,
  resetDisplayState,
  restoreDisplayState
} from './displayStore.js'
import { resetInspectionState } from './inspectionStore.js'
import type { ComposerActions, GatewayRpc, StateSetter } from './interfaces.js'
import { patchOverlayState, resetFlowOverlays } from './overlayStore.js'
import { clearDiffPair } from './spawnHistoryStore.js'
import { turnController } from './turnController.js'
import { patchTurnState } from './turnStore.js'
import { getUiState, patchUiState } from './uiStore.js'

const usageFrom = (info: null | SessionInfo): Usage => (info?.usage ? { ...ZERO, ...info.usage } : ZERO)

const statusFromLiveSession = (status?: string, running = false) => {
  if (status === 'waiting') {
    return VOICE_STATUS.waitingInput
  }

  if (status === 'starting') {
    return VOICE_STATUS.startingAgent
  }

  return running || status === 'working' ? VOICE_STATUS.runningTurn : VOICE_STATUS.ready
}

export const writeActiveSessionFile = (sessionId: null | string, file = process.env.RAYGENT_TUI_ACTIVE_SESSION_FILE) => {
  if (!file || !sessionId) {
    return
  }

  try {
    writeFileSync(file, JSON.stringify({ session_id: sessionId }), { mode: 0o600 })
  } catch {
    // Best-effort shell epilogue hint only; never break live session changes.
  }
}

export const liveSessionInflightMessages = (inflight?: null | SessionInflightTurn): Msg[] => {
  const user = String(inflight?.user ?? '').trim()

  return user ? [{ role: 'user', text: user }] : []
}

export const recoveryNotice = (recovery?: SessionRecoveryInfo) => {
  if (!recovery) {
    return ''
  }

  const events = recovery.runtime_events
  const parts = [`recovered ${recovery.message_count ?? 0} messages`]

  if (events?.event_count) {
    parts.push(`${events.event_count} runtime events`)
  }

  if (typeof events?.settlement_events_written_count === 'number' && events.settlement_events_written_count > 0) {
    parts.push(`${events.settlement_events_written_count} interrupted work settled`)
  } else if (typeof events?.existing_settlement_count === 'number' && events.existing_settlement_count > 0) {
    parts.push(`${events.existing_settlement_count} settlements present`)
  }

  if (events?.last_terminal_reason) {
    parts.push(`last terminal ${events.last_terminal_reason}`)
  }

  return parts.join(' · ')
}

export const resetSessionScopedStores = (nextSessionId: null | string = null) => {
  turnController.fullReset()
  resetDelegationState(nextSessionId)
  resetDisplayState(nextSessionId)
  resetInspectionState()
  resetFlowOverlays()
  clearDiffPair()
}

export const hydrateSessionDisplayReplay = (
  sessionId: string,
  value: unknown,
  messages: readonly { role: 'assistant' | 'system' | 'tool' | 'user' }[] = [],
  preferLiveCache = false
) => {
  if (value === undefined) {
    return preferLiveCache && restoreDisplayState(sessionId)
  }

  try {
    const replay = parseDisplayReplay(value, sessionId)

    if (preferLiveCache && hydrateDisplayStateWithLiveCache(sessionId, replay)) {
      if (replay.available) {
        reconcileDisplayState(messages)
      }

      return true
    }

    hydrateDisplayState(sessionId, replay)
    reconcileDisplayState(messages)

    return true
  } catch {
    resetDisplayState(sessionId)
    pushDisplayDiagnostic('invalid_event')

    return false
  }
}

const trimTail = (items: Msg[]) => {
  const q = [...items]

  while (q.at(-1)?.role === 'assistant' || q.at(-1)?.role === 'tool') {
    q.pop()
  }

  if (q.at(-1)?.role === 'user') {
    q.pop()
  }

  return q
}

export interface CreateSessionThenClosePreviousOptions<T extends { session_id: string }> {
  closePreviousSession: (sessionId: string) => Promise<unknown>
  createSession: () => Promise<null | T>
  currentSessionId: () => null | string
  keepCurrent?: boolean
  onClosePreviousError?: (error: unknown, sessionId: string) => void
}

export const createSessionThenClosePrevious = async <T extends { session_id: string }>({
  closePreviousSession,
  createSession,
  currentSessionId,
  keepCurrent = false,
  onClosePreviousError
}: CreateSessionThenClosePreviousOptions<T>): Promise<null | T> => {
  const previousSid = currentSessionId()
  const result = await createSession()

  if (!result || keepCurrent || !previousSid || previousSid === result.session_id) {
    return result
  }

  void closePreviousSession(previousSid).catch((error: unknown) => {
    onClosePreviousError?.(error, previousSid)
  })

  return result
}

export interface UseSessionLifecycleOptions {
  colsRef: { current: number }
  composerActions: ComposerActions
  gw: GatewayClient
  panel: (title: string, sections: PanelSection[]) => void
  rpc: GatewayRpc
  scrollRef: RefObject<null | ScrollBoxHandle>
  setHistoryItems: StateSetter<Msg[]>
  setLastUserMsg: StateSetter<string>
  setSessionStartedAt: StateSetter<number>
  setStickyPrompt: StateSetter<string>
  setVoiceProcessing: StateSetter<boolean>
  setVoiceRecording: StateSetter<boolean>
  sys: (text: string) => void
}

export function useSessionLifecycle(opts: UseSessionLifecycleOptions) {
  const {
    colsRef,
    composerActions,
    gw,
    panel,
    rpc,
    scrollRef,
    setHistoryItems,
    setLastUserMsg,
    setSessionStartedAt,
    setStickyPrompt,
    setVoiceProcessing,
    setVoiceRecording,
    sys
  } = opts

  const closeSession = useCallback(async (targetSid?: null | string) => {
    if (!targetSid) {
      return null
    }

    const result = await rpc<SessionCloseResponse>('session.close', { session_id: targetSid })

    if (result?.closed) {
      forgetDisplayState(targetSid)
    }

    return result
  }, [rpc])

  const resetSession = useCallback((nextSessionId: null | string = null) => {
    resetSessionScopedStores(nextSessionId)
    setVoiceRecording(false)
    setVoiceProcessing(false)
    patchUiState({ bgTasks: new Set(), info: null, sid: null, usage: ZERO })
    setHistoryItems([])
    setLastUserMsg('')
    setStickyPrompt('')
    composerActions.setPasteSnips([])
    // Half-prune: new session has new keys, but keep a warm pool in case
    // the user resumes back to the prior session.
    evictInkCaches('half')
  }, [composerActions, setHistoryItems, setLastUserMsg, setStickyPrompt, setVoiceProcessing, setVoiceRecording])

  const resetVisibleHistory = useCallback(
    (info: null | SessionInfo = null) => {
      turnController.idle()

      const capabilities = displayCapabilitiesMessage(info)

      setHistoryItems(info ? [introMsg(info), ...(capabilities ? [capabilities] : [])] : [])
      setStickyPrompt('')
      setLastUserMsg('')
      composerActions.setPasteSnips([])
      patchTurnState({ activity: [] })
      patchUiState({ info, usage: usageFrom(info) })
    },
    [composerActions, setHistoryItems, setLastUserMsg, setStickyPrompt]
  )

  const startNewSession = useCallback(
    async (msg?: string, title?: string, keepCurrent = false, createParams: SessionCreateParams = {}) => {
      const setup = await rpc<SetupStatusResponse>('setup.status', {})

      if (setup?.provider_configured === false) {
        panel(SETUP_REQUIRED_TITLE, buildSetupRequiredSections())
        patchUiState({ status: VOICE_STATUS.setupRequired })

        return null
      }

      const r = await createSessionThenClosePrevious({
        closePreviousSession: closeSession,
        createSession: () =>
          rpc<SessionCreateResponse>('session.create', {
            cols: colsRef.current,
            ...withDefaultSessionCwd(createParams)
          }),
        currentSessionId: () => getUiState().sid,
        keepCurrent,
        onClosePreviousError: (error, sessionId) => {
          const message = error instanceof Error ? error.message : String(error)
          sys(`warning: failed to close previous session ${sessionId}: ${message}`)
        }
      })

      if (!r) {
        patchUiState({ status: VOICE_STATUS.ready })

        return null
      }

      const info = r.info ?? null
      const requestedTitle = title?.trim() ?? ''

      resetSession(r.session_id)
      setSessionStartedAt(Date.now())

      writeActiveSessionFile(r.session_id)
      patchUiState({
        info,
        sid: r.session_id,
        status: info?.version ? VOICE_STATUS.ready : VOICE_STATUS.startingAgent,
        usage: usageFrom(info)
      })

      if (info) {
        const capabilities = displayCapabilitiesMessage(info)

        setHistoryItems([introMsg(info), ...(capabilities ? [capabilities] : [])])
      }

      if (info?.credential_warning) {
        sys(`warning: ${info.credential_warning}`)
      }

      if (info?.config_warning) {
        sys(`warning: ${info.config_warning}`)
      }

      if (msg) {
        sys(msg)
      }

      if (requestedTitle) {
        rpc<SessionTitleResponse>('session.title', {
          session_id: r.session_id,
          title: requestedTitle
        })
          .then(result => {
            if (!result || getUiState().sid !== r.session_id) {
              return
            }

            const nextTitle = (result.title ?? requestedTitle).trim()
            const suffix = result.pending ? ' (queued while session initializes)' : ''
            sys(`session title set: ${nextTitle}${suffix}`)
          })
          .catch((err: unknown) => {
            if (getUiState().sid !== r.session_id) {
              return
            }

            const message = err instanceof Error ? err.message : String(err)
            sys(`warning: failed to set session title: ${message}`)
          })
      }

      return r.session_id
    },
    [closeSession, colsRef, panel, resetSession, rpc, setHistoryItems, setSessionStartedAt, sys]
  )

  const newSession = useCallback(
    (msg?: string, title?: string, createParams: SessionCreateParams = {}) =>
      startNewSession(msg, title, false, createParams),
    [startNewSession]
  )

  const newLiveSession = useCallback(
    (msg = 'new live session started', title?: string, createParams: SessionCreateParams = {}) => {
      patchOverlayState({ sessions: false })

      return startNewSession(msg, title, true, createParams)
    },
    [startNewSession]
  )

  const activateLiveSession = useCallback(
    (id: string) => {
      patchOverlayState({ sessions: false })
      patchUiState({ status: VOICE_STATUS.switchingSession })

      gw.request<SessionActivateResponse>('session.activate', { session_id: id })
        .then(raw => {
          const r = asRpcResult<SessionActivateResponse>(raw)

          if (!r) {
            sys('error: invalid response: session.activate')

            return patchUiState({ status: VOICE_STATUS.ready })
          }

          const info = r.info ?? null
          const running = Boolean(r.running || r.status === 'working' || r.status === 'waiting')

          resetSession(r.session_id)
          hydrateSessionDisplayReplay(r.session_id, r.display_replay, r.messages, true)

          const pendingApprovalCount = hydratePendingApprovalRequests(
            r.pending_approvals,
            r.session_id,
            r.approval_revision
          )

          setSessionStartedAt(r.started_at ? r.started_at * 1000 : Date.now())

          const transcript = buildHydratedDisplayHistory(
            r.messages,
            getDisplayState(),
            info,
            liveSessionInflightMessages(r.inflight)
          )

          setHistoryItems(info ? [introMsg(info), ...transcript] : transcript)
          writeActiveSessionFile(r.session_key ?? r.session_id)
          patchUiState({
            busy: running,
            info,
            sid: r.session_id,
            status: pendingApprovalCount ? VOICE_STATUS.waitingApproval : statusFromLiveSession(r.status, running),
            usage: usageFrom(info)
          })
          setTimeout(() => scrollRef.current?.scrollToBottom(), 0)
        })
        .catch((e: Error) => {
          sys(`error: ${e.message}`)
          patchUiState({ status: VOICE_STATUS.ready })
        })
    },
    [gw, resetSession, scrollRef, setHistoryItems, setSessionStartedAt, sys]
  )

  const resumeById = useCallback(
    (id: string) => {
      patchOverlayState({ sessions: false })
      patchUiState({ status: VOICE_STATUS.resumingSession })

      rpc<SetupStatusResponse>('setup.status', {}).then(setup => {
        if (setup?.provider_configured === false) {
          panel(SETUP_REQUIRED_TITLE, buildSetupRequiredSections())
          patchUiState({ status: VOICE_STATUS.setupRequired })

          return
        }

        const previousSid = getUiState().sid

        gw.request<SessionResumeResponse>('session.resume', { cols: colsRef.current, session_id: id })
          .then(raw => {
            const r = asRpcResult<SessionResumeResponse>(raw)

            if (!r) {
              sys('error: invalid response: session.resume')

              return patchUiState({ status: VOICE_STATUS.ready })
            }

            const info = r.info ?? null
            const running = Boolean(r.running || r.status === 'working' || r.status === 'waiting')

            resetSession(r.session_id)
            hydrateSessionDisplayReplay(r.session_id, r.display_replay, r.messages, !r.recovery)

            const pendingApprovalCount = hydratePendingApprovalRequests(
              r.pending_approvals,
              r.session_id,
              r.approval_revision
            )

            setSessionStartedAt(r.started_at ? r.started_at * 1000 : Date.now())

            const resumed = buildHydratedDisplayHistory(
              r.messages,
              getDisplayState(),
              info,
              liveSessionInflightMessages(r.inflight)
            )

            setHistoryItems(info ? [introMsg(info), ...resumed] : resumed)
            writeActiveSessionFile(r.resumed ?? r.session_id)
            patchUiState({
              busy: running,
              info,
              sid: r.session_id,
              status: pendingApprovalCount ? VOICE_STATUS.waitingApproval : statusFromLiveSession(r.status, running),
              usage: usageFrom(info)
            })
            const notice = recoveryNotice(r.recovery)

            if (notice) {
              sys(notice)
            }

            if (previousSid && previousSid !== r.session_id) {
              void closeSession(previousSid)
            }

            setTimeout(() => scrollRef.current?.scrollToBottom(), 0)
          })
          .catch((e: Error) => {
            sys(`error: ${e.message}`)
            patchUiState({ status: VOICE_STATUS.ready })
          })
      })
    },
    [closeSession, colsRef, gw, panel, resetSession, rpc, scrollRef, setHistoryItems, setSessionStartedAt, sys]
  )

  const guardBusySessionSwitch = useCallback(
    (what = 'switch sessions') => {
      if (!getUiState().busy) {
        return false
      }

      sys(`interrupt the current turn before trying to ${what}`)

      return true
    },
    [sys]
  )

  return {
    activateLiveSession,
    closeSession,
    guardBusySessionSwitch,
    newLiveSession,
    newSession,
    resetSession,
    resetVisibleHistory,
    resumeById,
    trimLastExchange: trimTail
  }
}
