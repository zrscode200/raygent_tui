import { describe, expect, it } from 'vitest'

import { asRpcResult, isSessionBusyError, rpcErrorMessage, SESSION_BUSY_ERROR_CODE } from '../lib/rpc.js'

describe('asRpcResult', () => {
  it('keeps plain object payloads', () => {
    expect(asRpcResult({ ok: true, value: 'x' })).toEqual({ ok: true, value: 'x' })
  })

  it('rejects missing or non-object payloads', () => {
    expect(asRpcResult(undefined)).toBeNull()
    expect(asRpcResult(null)).toBeNull()
    expect(asRpcResult('oops')).toBeNull()
    expect(asRpcResult(['bad'])).toBeNull()
  })
})

describe('rpcErrorMessage', () => {
  it('prefers Error messages', () => {
    expect(rpcErrorMessage(new Error('boom'))).toBe('boom')
  })

  it('falls back for unknown errors', () => {
    expect(rpcErrorMessage('broken')).toBe('broken')
    expect(rpcErrorMessage({ code: 500 })).toBe('request failed')
  })
})

describe('isSessionBusyError', () => {
  it('requires the typed gateway busy code and data kind', () => {
    const err = Object.assign(new Error('RaygentSession already has an active turn'), {
      code: SESSION_BUSY_ERROR_CODE,
      data: { kind: 'session_busy', retryable: true }
    })

    expect(isSessionBusyError(err)).toBe(true)
  })

  it('does not classify plain message text as session busy', () => {
    expect(isSessionBusyError(new Error('session busy, maybe'))).toBe(false)
    expect(isSessionBusyError(Object.assign(new Error('busy'), { code: SESSION_BUSY_ERROR_CODE }))).toBe(false)
    expect(
      isSessionBusyError(
        Object.assign(new Error('busy'), {
          code: SESSION_BUSY_ERROR_CODE,
          data: { kind: 'provider_failed' }
        })
      )
    ).toBe(false)
  })
})
