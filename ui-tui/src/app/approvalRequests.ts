import type { ApprovalRequestPayload, ApprovalRetiredPayload } from '../gatewayTypes.js'
import type { ApprovalReq } from '../types.js'

import { getOverlayState, patchOverlayState } from './overlayStore.js'

const cachedRequests = new Map<string, ApprovalReq[]>()
const snapshotRevisions = new Map<string, number>()
const retiredRequestRevisions = new Map<string, Map<string, number>>()

const requestKey = (request: ApprovalReq) =>
  request.requestId ?? `${request.command}\u0000${request.description}`

const approvalRevision = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : undefined

const orderedRequests = (requests: ApprovalReq[]) =>
  [...requests].sort((left, right) => {
    if (left.approvalRevision === undefined || right.approvalRevision === undefined) {
      return 0
    }

    return left.approvalRevision - right.approvalRevision
  })

const requestIsRetired = (request: ApprovalReq) => {
  if (!request.sessionId) {
    return false
  }

  const retiredRevision = retiredRequestRevisions.get(request.sessionId)?.get(requestKey(request))

  return (
    retiredRevision !== undefined &&
    (request.approvalRevision === undefined || request.approvalRevision <= retiredRevision)
  )
}

const recordRetiredRevision = (sessionId: string, key: string, revision?: number) => {
  if (revision === undefined) {
    return
  }

  const revisions = retiredRequestRevisions.get(sessionId) ?? new Map<string, number>()
  const existing = revisions.get(key)

  if (existing === undefined || revision > existing) {
    revisions.set(key, revision)
    retiredRequestRevisions.set(sessionId, revisions)
  }
}

const cacheRequest = (request: ApprovalReq) => {
  if (!request.sessionId) {
    return false
  }

  const snapshotRevision = snapshotRevisions.get(request.sessionId)

  if (
    snapshotRevision !== undefined &&
    (request.approvalRevision === undefined || request.approvalRevision <= snapshotRevision)
  ) {
    return false
  }

  if (requestIsRetired(request)) {
    return false
  }

  const requests = cachedRequests.get(request.sessionId) ?? []
  const key = requestKey(request)
  const index = requests.findIndex(item => requestKey(item) === key)
  const next = [...requests]

  if (index >= 0) {
    const existingRevision = requests[index]?.approvalRevision

    if (
      existingRevision !== undefined &&
      (request.approvalRevision === undefined || request.approvalRevision <= existingRevision)
    ) {
      return false
    }

    next[index] = request
  } else {
    next.push(request)
  }

  cachedRequests.set(request.sessionId, orderedRequests(next))

  return true
}

const removeCachedRequest = (request: ApprovalReq, revision = request.approvalRevision) => {
  if (!request.sessionId) {
    return false
  }

  const key = requestKey(request)

  recordRetiredRevision(request.sessionId, key, revision)

  const requests = cachedRequests.get(request.sessionId) ?? []

  const remaining = requests.filter(item => {
    if (requestKey(item) !== key) {
      return true
    }

    return (
      revision !== undefined &&
      item.approvalRevision !== undefined &&
      item.approvalRevision > revision
    )
  })

  if (remaining.length) {
    cachedRequests.set(request.sessionId, remaining)
  } else {
    cachedRequests.delete(request.sessionId)
  }

  return remaining.length !== requests.length
}

const removeOverlayRequest = (request: ApprovalReq, revision = request.approvalRevision) => {
  let removed = false

  patchOverlayState(state => {
    const requests = [
      ...(state.approval ? [state.approval] : []),
      ...state.approvalQueue
    ]

    const key = requestKey(request)

    const remaining = requests.filter(item => {
      if (item.sessionId !== request.sessionId || requestKey(item) !== key) {
        return true
      }

      return (
        revision !== undefined &&
        item.approvalRevision !== undefined &&
        item.approvalRevision > revision
      )
    })

    if (remaining.length === requests.length) {
      return state
    }

    removed = true
    const [approval, ...approvalQueue] = orderedRequests(remaining)

    return {
      ...state,
      approval: approval ? { ...approval, queueDepth: approvalQueue.length } : null,
      approvalQueue
    }
  })

  return removed
}

export const approvalRequestFromPayload = (
  payload: ApprovalRequestPayload,
  sessionId?: string
): ApprovalReq => {
  const choices = Array.isArray(payload.choices)
    ? payload.choices
        .map(choice =>
          choice && typeof choice === 'object'
            ? {
                id: String(choice.id ?? ''),
                kind: choice.kind ? String(choice.kind) : undefined,
                label: String(choice.label ?? choice.id ?? ''),
                requiresFeedback: choice.requires_feedback === true || choice.requiresFeedback === true,
                ruleCount: typeof choice.rule_count === 'number' ? choice.rule_count : undefined,
                rules: Array.isArray(choice.rules) ? choice.rules.map(String) : undefined,
                scope: choice.scope ? String(choice.scope) : undefined
              }
            : null
        )
        .filter((choice): choice is NonNullable<typeof choice> => Boolean(choice?.id && choice.label))
    : undefined

  return {
    approvalRevision: approvalRevision(payload.approval_revision),
    allowPermanent: payload.allow_permanent !== false,
    allowSession: payload.allow_session !== false,
    choices,
    command: String(payload.command ?? ''),
    description: String(payload.description ?? 'dangerous command'),
    requestId: payload.request_id ? String(payload.request_id) : undefined,
    sessionId: sessionId ? String(sessionId) : undefined
  }
}

export const setApprovalRequests = (requests: ApprovalReq[]) => {
  const [approval, ...approvalQueue] = requests

  patchOverlayState(state => ({
    ...state,
    approval: approval ? { ...approval, queueDepth: approvalQueue.length } : null,
    approvalQueue
  }))
}

export const enqueueApprovalRequest = (approval: ApprovalReq) => {
  if (!cacheRequest(approval) || !approval.sessionId) {
    return false
  }

  setApprovalRequests(cachedRequests.get(approval.sessionId) ?? [])

  return true
}

export const hydratePendingApprovalRequests = (
  payloads: ApprovalRequestPayload[] | undefined,
  sessionId: string,
  snapshotRevision?: number
) => {
  const authoritativeRevision = approvalRevision(snapshotRevision)
  const appliedSnapshotRevision = snapshotRevisions.get(sessionId)

  if (
    (authoritativeRevision === undefined && appliedSnapshotRevision !== undefined) ||
    (authoritativeRevision !== undefined &&
      appliedSnapshotRevision !== undefined &&
      authoritativeRevision < appliedSnapshotRevision)
  ) {
    const requests = cachedRequests.get(sessionId) ?? []

    setApprovalRequests(requests)

    return requests.length
  }

  const merged = new Map<string, ApprovalReq>()

  for (const payload of payloads ?? []) {
    const request = approvalRequestFromPayload(payload, sessionId)

    if (!requestIsRetired(request)) {
      merged.set(requestKey(request), request)
    }
  }

  for (const request of cachedRequests.get(sessionId) ?? []) {
    if (
      authoritativeRevision !== undefined &&
      (request.approvalRevision === undefined || request.approvalRevision <= authoritativeRevision)
    ) {
      continue
    }

    if (!requestIsRetired(request)) {
      merged.set(requestKey(request), request)
    }
  }

  const requests = orderedRequests([...merged.values()])

  if (requests.length) {
    cachedRequests.set(sessionId, requests)
  } else {
    cachedRequests.delete(sessionId)
  }

  if (authoritativeRevision !== undefined) {
    snapshotRevisions.set(sessionId, authoritativeRevision)
    const retired = retiredRequestRevisions.get(sessionId)

    if (retired) {
      for (const [key, revision] of retired) {
        if (revision <= authoritativeRevision) {
          retired.delete(key)
        }
      }

      if (!retired.size) {
        retiredRequestRevisions.delete(sessionId)
      }
    }
  }

  setApprovalRequests(requests)

  return requests.length
}

export const cacheHiddenApprovalRequest = (
  payload: ApprovalRequestPayload,
  sessionId: string
) => {
  const request = approvalRequestFromPayload(payload, sessionId)

  return cacheRequest(request) ? request : null
}

export const forgetApprovalRequest = (request: ApprovalReq | null) => {
  if (request) {
    removeCachedRequest(request)
  }
}

export const approvalRequestBelongsToSession = (
  request: ApprovalReq | null,
  sessionId: null | string
) => !request?.sessionId || request.sessionId === sessionId

export const completeApprovalResponse = (
  request: ApprovalReq | null,
  currentSessionId: null | string
) => {
  if (!request) {
    return false
  }

  removeCachedRequest(request)

  if (!approvalRequestBelongsToSession(request, currentSessionId)) {
    return false
  }

  return removeOverlayRequest(request) || getOverlayState().approval === null
}

export const retireApprovalRequest = (
  payload: ApprovalRetiredPayload,
  sessionId: string,
  currentSessionId: null | string
) => {
  const request: ApprovalReq = {
    approvalRevision: approvalRevision(payload.approval_revision),
    command: '',
    description: '',
    requestId: String(payload.request_id),
    sessionId
  }

  removeCachedRequest(request)

  return currentSessionId === sessionId ? removeOverlayRequest(request) : false
}

export const clearApprovalRequestsForSession = (sessionId: string) => {
  cachedRequests.delete(sessionId)
  snapshotRevisions.delete(sessionId)
  retiredRequestRevisions.delete(sessionId)
}

export const resetApprovalRequestCache = () => {
  cachedRequests.clear()
  snapshotRevisions.clear()
  retiredRequestRevisions.clear()
}
