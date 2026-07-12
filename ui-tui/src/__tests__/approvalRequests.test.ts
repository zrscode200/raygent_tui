import { beforeEach, describe, expect, it } from 'vitest'

import {
  approvalRequestBelongsToSession,
  approvalRequestFromPayload,
  cacheHiddenApprovalRequest,
  completeApprovalResponse,
  enqueueApprovalRequest,
  forgetApprovalRequest,
  hydratePendingApprovalRequests,
  resetApprovalRequestCache,
  retireApprovalRequest
} from '../app/approvalRequests.js'
import { getOverlayState, resetOverlayState } from '../app/overlayStore.js'

describe('approval request state', () => {
  beforeEach(() => {
    resetOverlayState()
    resetApprovalRequestCache()
  })

  it('normalizes gateway choices and retains the originating session', () => {
    expect(
      approvalRequestFromPayload(
        {
          approval_revision: 1,
          allow_permanent: false,
          allow_session: true,
          choices: [
            { id: 'once', kind: 'allow_once', label: 'Allow once', scope: 'current_request' }
          ],
          command: 'Write README.md',
          description: 'write request',
          request_id: 'approval-1'
        },
        'session-a'
      )
    ).toMatchObject({
      approvalRevision: 1,
      allowPermanent: false,
      allowSession: true,
      choices: [{ id: 'once', kind: 'allow_once', label: 'Allow once', scope: 'current_request' }],
      requestId: 'approval-1',
      sessionId: 'session-a'
    })
  })

  it('hydrates only the selected live session pending approvals in order', () => {
    const count = hydratePendingApprovalRequests(
      [
        {
          approval_revision: 2,
          command: 'Write README.md',
          description: 'first request',
          request_id: 'approval-1'
        },
        {
          approval_revision: 3,
          command: 'Bash npm test',
          description: 'second request',
          request_id: 'approval-2'
        }
      ],
      'session-b',
      3
    )

    expect(count).toBe(2)
    expect(getOverlayState().approval).toMatchObject({
      description: 'first request',
      queueDepth: 1,
      requestId: 'approval-1',
      sessionId: 'session-b'
    })
    expect(getOverlayState().approvalQueue).toMatchObject([
      {
        approvalRevision: 3,
        description: 'second request',
        requestId: 'approval-2',
        sessionId: 'session-b'
      }
    ])
  })

  it('forgets a resolved cached request before the session is selected again', () => {
    const request = cacheHiddenApprovalRequest(
      {
        approval_revision: 4,
        command: 'Write README.md',
        description: 'write request',
        request_id: 'approval-3'
      },
      'session-c'
    )

    forgetApprovalRequest(request)
    resetOverlayState()

    expect(hydratePendingApprovalRequests([], 'session-c', 5)).toBe(0)
    expect(getOverlayState().approval).toBeNull()
  })

  it('retires stale cache entries while preserving events newer than the snapshot', () => {
    cacheHiddenApprovalRequest(
      {
        approval_revision: 5,
        command: 'Old request',
        description: 'stale request',
        request_id: 'approval-old'
      },
      'session-d'
    )
    cacheHiddenApprovalRequest(
      {
        approval_revision: 8,
        command: 'Newest request',
        description: 'later post-snapshot request',
        request_id: 'approval-newest'
      },
      'session-d'
    )
    cacheHiddenApprovalRequest(
      {
        approval_revision: 7,
        command: 'New request',
        description: 'post-snapshot request',
        request_id: 'approval-new'
      },
      'session-d'
    )

    expect(hydratePendingApprovalRequests([], 'session-d', 6)).toBe(2)
    expect(getOverlayState().approval).toMatchObject({
      approvalRevision: 7,
      requestId: 'approval-new'
    })
    expect(getOverlayState().approvalQueue).toMatchObject([
      { approvalRevision: 8, requestId: 'approval-newest' }
    ])
  })

  it('deduplicates replay followed by delivery of the same approval event', () => {
    hydratePendingApprovalRequests(
      [
        {
          approval_revision: 8,
          command: 'Write README.md',
          description: 'write request',
          request_id: 'approval-8'
        }
      ],
      'session-e',
      8
    )
    enqueueApprovalRequest(
      approvalRequestFromPayload(
        {
          approval_revision: 8,
          command: 'Write README.md',
          description: 'write request',
          request_id: 'approval-8'
        },
        'session-e'
      )
    )

    expect(getOverlayState().approval).toMatchObject({
      queueDepth: 0,
      requestId: 'approval-8'
    })
    expect(getOverlayState().approvalQueue).toEqual([])
  })

  it('rejects stale events and snapshots after a newer authoritative snapshot', () => {
    hydratePendingApprovalRequests(
      [
        {
          approval_revision: 8,
          command: 'Current request',
          description: 'current request',
          request_id: 'approval-current'
        }
      ],
      'session-f',
      8
    )

    expect(
      enqueueApprovalRequest(
        approvalRequestFromPayload(
          {
            approval_revision: 7,
            command: 'Stale event',
            description: 'stale event',
            request_id: 'approval-stale'
          },
          'session-f'
        )
      )
    ).toBe(false)
    expect(
      hydratePendingApprovalRequests(
        [
          {
            approval_revision: 6,
            command: 'Older snapshot',
            description: 'older snapshot',
            request_id: 'approval-older'
          }
        ],
        'session-f',
        7
      )
    ).toBe(1)
    expect(getOverlayState().approval).toMatchObject({ requestId: 'approval-current' })
    expect(getOverlayState().approvalQueue).toEqual([])
  })

  it('keeps the newest event for one request while accepting distinct out-of-order requests', () => {
    const newest = approvalRequestFromPayload(
      {
        approval_revision: 12,
        command: 'Newest request',
        description: 'newest request',
        request_id: 'approval-shared'
      },
      'session-g'
    )

    expect(enqueueApprovalRequest(newest)).toBe(true)
    expect(
      enqueueApprovalRequest(
        approvalRequestFromPayload(
          {
            approval_revision: 10,
            command: 'Stale replacement',
            description: 'stale replacement',
            request_id: 'approval-shared'
          },
          'session-g'
        )
      )
    ).toBe(false)
    expect(
      enqueueApprovalRequest(
        approvalRequestFromPayload(
          {
            approval_revision: 11,
            command: 'Distinct earlier request',
            description: 'distinct earlier request',
            request_id: 'approval-distinct'
          },
          'session-g'
        )
      )
    ).toBe(true)
    expect(getOverlayState().approval).toMatchObject({ requestId: 'approval-distinct' })
    expect(getOverlayState().approvalQueue).toMatchObject([{ requestId: 'approval-shared' }])
  })

  it('retires a canceled request and prevents an older snapshot from reviving it', () => {
    hydratePendingApprovalRequests(
      [
        {
          approval_revision: 4,
          command: 'Cancelable request',
          description: 'cancelable request',
          request_id: 'approval-cancelled'
        }
      ],
      'session-h',
      4
    )

    expect(
      retireApprovalRequest(
        { approval_revision: 5, request_id: 'approval-cancelled' },
        'session-h',
        'session-h'
      )
    ).toBe(true)
    expect(getOverlayState().approval).toBeNull()
    expect(
      hydratePendingApprovalRequests(
        [
          {
            approval_revision: 4,
            command: 'Cancelable request',
            description: 'cancelable request',
            request_id: 'approval-cancelled'
          }
        ],
        'session-h',
        4
      )
    ).toBe(0)
    expect(getOverlayState().approval).toBeNull()
  })

  it('does not let a late same-session callback dequeue a newer request', () => {
    const oldRequest = approvalRequestFromPayload(
      {
        approval_revision: 1,
        command: 'Old request',
        description: 'old request',
        request_id: 'approval-old'
      },
      'session-i'
    )

    enqueueApprovalRequest(oldRequest)
    hydratePendingApprovalRequests(
      [
        {
          approval_revision: 3,
          command: 'New request',
          description: 'new request',
          request_id: 'approval-new'
        }
      ],
      'session-i',
      3
    )

    expect(completeApprovalResponse(oldRequest, 'session-i')).toBe(false)
    expect(getOverlayState().approval).toMatchObject({ requestId: 'approval-new' })
    expect(getOverlayState().approvalQueue).toEqual([])
  })

  it('accepts an idempotent response callback after its retirement event', () => {
    const request = approvalRequestFromPayload(
      {
        approval_revision: 4,
        command: 'Retiring request',
        description: 'retiring request',
        request_id: 'approval-retiring'
      },
      'session-j'
    )

    enqueueApprovalRequest(request)
    retireApprovalRequest(
      { approval_revision: 5, request_id: 'approval-retiring' },
      'session-j',
      'session-j'
    )

    expect(completeApprovalResponse(request, 'session-j')).toBe(true)
    expect(getOverlayState().approval).toBeNull()
  })

  it('guards late approval responses by the captured session', () => {
    const request = cacheHiddenApprovalRequest(
      {
        approval_revision: 9,
        command: 'Write README.md',
        description: 'write request',
        request_id: 'approval-9'
      },
      'session-a'
    )

    expect(approvalRequestBelongsToSession(request, 'session-a')).toBe(true)
    expect(approvalRequestBelongsToSession(request, 'session-b')).toBe(false)
    expect(completeApprovalResponse(request, 'session-b')).toBe(false)

    resetOverlayState()
    expect(hydratePendingApprovalRequests([], 'session-a', 8)).toBe(0)
  })
})
