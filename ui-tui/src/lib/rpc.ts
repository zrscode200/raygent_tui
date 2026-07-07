import type { CommandDispatchResponse } from '../gatewayTypes.js'

export type RpcResult = Record<string, any>

export const SESSION_BUSY_ERROR_CODE = -32020
export const SESSION_BUSY_ERROR_KIND = 'session_busy'

export const asRpcResult = <T extends RpcResult = RpcResult>(value: unknown): T | null =>
  !value || typeof value !== 'object' || Array.isArray(value) ? null : (value as T)

const asRecord = (value: unknown): Record<string, unknown> | null =>
  !value || typeof value !== 'object' || Array.isArray(value) ? null : (value as Record<string, unknown>)

export const asCommandDispatch = (value: unknown): CommandDispatchResponse | null => {
  const o = asRpcResult(value)

  if (!o || typeof o.type !== 'string') {
    return null
  }

  const t = o.type

  if (t === 'exec' || t === 'plugin') {
    return { type: t, output: typeof o.output === 'string' ? o.output : undefined }
  }

  if (t === 'alias' && typeof o.target === 'string') {
    return { type: 'alias', target: o.target }
  }

  if (t === 'skill' && typeof o.name === 'string') {
    return { type: 'skill', name: o.name, message: typeof o.message === 'string' ? o.message : undefined }
  }

  if (t === 'send' && typeof o.message === 'string') {
    return {
      type: 'send',
      message: o.message,
      notice: typeof o.notice === 'string' ? o.notice : undefined,
    }
  }

  if (t === 'prefill' && typeof o.message === 'string') {
    return {
      type: 'prefill',
      message: o.message,
      notice: typeof o.notice === 'string' ? o.notice : undefined,
    }
  }

  return null
}

export const rpcErrorMessage = (err: unknown) =>
  err instanceof Error && err.message ? err.message : typeof err === 'string' && err.trim() ? err : 'request failed'

export const isSessionBusyError = (err: unknown) => {
  if (!(err instanceof Error)) {
    return false
  }

  const error = err as Error & { code?: unknown; data?: unknown }
  const data = asRecord(error.data)

  return error.code === SESSION_BUSY_ERROR_CODE && data?.kind === SESSION_BUSY_ERROR_KIND
}
