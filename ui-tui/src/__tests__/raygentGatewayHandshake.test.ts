import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

// ui-tui/src/__tests__ -> repo root (raygent_TUI), where the tui_gateway/
// package lives and the .venv interpreter resolves.
const REPO_ROOT = resolve(import.meta.dirname, '../../..')
const PYTHON = resolve(REPO_ROOT, '.venv/bin/python')

// Cross-language proof for RTUIH-000c: the Ink UI's runtime (Node) can spawn
// `python -m tui_gateway.entry` exactly as gatewayClient.ts does, receive the
// `gateway.ready` event, and get a JSON-RPC response — i.e. both halves agree
// on the wire protocol. The visual Ink render needs a real TTY and is verified
// manually.
describe('Raygent gateway handshake (Node <-> Python)', () => {
  it('emits gateway.ready then answers a ping over `python -m tui_gateway.entry`', () => {
    const res = spawnSync(PYTHON, ['-m', 'tui_gateway.entry'], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
      input: '{"jsonrpc":"2.0","method":"gateway.ping","id":7}\n',
      timeout: 30_000,
    })

    expect(res.error).toBeUndefined()
    expect(res.status).toBe(0)

    const lines = res.stdout.split('\n').filter((l) => l.trim())
    expect(lines.length).toBeGreaterThanOrEqual(2)

    const ready = JSON.parse(lines[0])
    expect(ready.method).toBe('event')
    expect(ready.params.type).toBe('gateway.ready')
    expect(ready.params.payload.gateway).toBe('raygent')

    const pong = JSON.parse(lines[1])
    expect(pong.id).toBe(7)
    expect(pong.result.pong).toBe(true)
  })
})
