import type { ReloadMcpResponse } from '../gatewayTypes.js'

import { getUiState, patchUiState } from './uiStore.js'

interface ApplyReloadedMcpStatusOptions {
  sessionId?: null | string
}

export const applyReloadedMcpStatus = (
  response: null | Pick<ReloadMcpResponse, 'mcp_servers'>,
  options: ApplyReloadedMcpStatusOptions = {}
): boolean => {
  const rows = response?.mcp_servers
  if (!Array.isArray(rows)) {
    return false
  }

  const state = getUiState()
  if (options.sessionId !== undefined && state.sid !== options.sessionId) {
    return false
  }
  if (!state.info) {
    return false
  }

  patchUiState({ info: { ...state.info, mcp_servers: rows } })
  return true
}
