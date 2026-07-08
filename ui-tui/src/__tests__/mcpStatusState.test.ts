import { beforeEach, describe, expect, it } from 'vitest'

import { applyReloadedMcpStatus } from '../app/mcpStatusState.js'
import { $uiState, patchUiState, resetUiState } from '../app/uiStore.js'

describe('applyReloadedMcpStatus', () => {
  beforeEach(() => {
    resetUiState()
  })

  it('updates visible session info with freshly reloaded MCP rows', () => {
    patchUiState({
      info: {
        mcp_servers: [{ connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }],
        model: 'demo-model'
      }
    })

    const updated = applyReloadedMcpStatus({
      mcp_servers: [{ connected: true, name: 'github', status: 'connected', tools: 2, transport: 'stdio' }]
    })

    expect(updated).toBe(true)
    expect($uiState.get().info?.mcp_servers).toEqual([
      { connected: true, name: 'github', status: 'connected', tools: 2, transport: 'stdio' }
    ])
  })

  it('leaves state untouched when no session info is visible', () => {
    const updated = applyReloadedMcpStatus({
      mcp_servers: [{ connected: true, name: 'github', status: 'connected', tools: 2, transport: 'stdio' }]
    })

    expect(updated).toBe(false)
    expect($uiState.get().info).toBeNull()
  })

  it('does not apply rows for a stale session id', () => {
    patchUiState({
      info: {
        mcp_servers: [{ connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }],
        model: 'demo-model'
      },
      sid: 'current-session'
    })

    const updated = applyReloadedMcpStatus(
      {
        mcp_servers: [{ connected: true, name: 'github', status: 'connected', tools: 2, transport: 'stdio' }]
      },
      { sessionId: 'old-session' }
    )

    expect(updated).toBe(false)
    expect($uiState.get().info?.mcp_servers).toEqual([
      { connected: false, name: 'github', status: 'configured', tools: 0, transport: 'stdio' }
    ])
  })
})
