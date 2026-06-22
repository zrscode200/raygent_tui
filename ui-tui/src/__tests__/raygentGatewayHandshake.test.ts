import { spawnSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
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
    expect(ready.params.payload.rendering.assistant_complete).toBe(true)
    expect(ready.params.payload.rendering.message_delta).toBe(false)
    expect(ready.params.payload.rendering.tool_progress).toBe(false)

    const pong = JSON.parse(lines[1])
    expect(pong.id).toBe(7)
    expect(pong.result.pong).toBe(true)
  })

  it('streams a fake-provider Raygent session event sequence over stdio', () => {
    const workdir = mkdtempSync(resolve(tmpdir(), 'raygent-tui-gateway-'))
    const sessionId = 'vitest-session'
    const input = [
      {
        id: 1,
        jsonrpc: '2.0',
        method: 'session.create',
        params: {
          cwd: workdir,
          model: 'demo-model',
          session_id: sessionId
        }
      },
      {
        id: 2,
        jsonrpc: '2.0',
        method: 'prompt.submit',
        params: {
          session_id: sessionId,
          text: 'hello from vitest'
        }
      }
    ].map(frame => `${JSON.stringify(frame)}\n`).join('')

    const res = spawnSync(PYTHON, ['-m', 'tui_gateway.entry'], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
      input,
      timeout: 30_000,
    })

    expect(res.error).toBeUndefined()
    expect(res.status).toBe(0)

    const frames = res.stdout.split('\n').filter((l) => l.trim()).map((line) => JSON.parse(line))
    const events = frames.filter((frame) => frame.method === 'event').map((frame) => frame.params)
    const responses = frames.filter((frame) => frame.id)

    const eventTypes = events.map((event) => event.type)
    expect(eventTypes[0]).toBe('gateway.ready')
    expect(eventTypes[1]).toBe('session.info')
    expect(eventTypes[2]).toBe('status.update')
    expect(eventTypes.at(-1)).toBe('status.update')
    const messageStartIndex = eventTypes.indexOf('message.start')
    const messageCompleteIndex = eventTypes.indexOf('message.complete')
    expect(messageStartIndex).toBeGreaterThan(2)
    expect(messageCompleteIndex).toBeGreaterThan(messageStartIndex)
    expect(events.some((event) => event.payload?.kind === 'activity')).toBe(true)
    expect(events[1].session_id).toBe(sessionId)
    expect(events[1].payload).toMatchObject({
      model: 'demo-model',
      skills: {},
      tools: {}
    })
    expect(events[messageCompleteIndex].payload.text).toContain('Raygent gateway session is connected')
    expect(responses.map((frame) => frame.id)).toEqual([1, 2])
    expect(responses[0].result.session_id).toBe(sessionId)
    expect(responses[1].result.ok).toBe(true)
  })

  it('keeps two prompt submissions in one Raygent gateway session over stdio', () => {
    const workdir = mkdtempSync(resolve(tmpdir(), 'raygent-tui-gateway-'))
    const sessionId = 'vitest-two-turn-session'
    const input = [
      {
        id: 1,
        jsonrpc: '2.0',
        method: 'session.create',
        params: {
          cwd: workdir,
          model: 'demo-model',
          session_id: sessionId
        }
      },
      {
        id: 2,
        jsonrpc: '2.0',
        method: 'prompt.submit',
        params: {
          session_id: sessionId,
          text: 'first prompt'
        }
      },
      {
        id: 3,
        jsonrpc: '2.0',
        method: 'prompt.submit',
        params: {
          session_id: sessionId,
          text: 'second prompt'
        }
      },
      {
        id: 4,
        jsonrpc: '2.0',
        method: 'session.active_list',
        params: {
          current_session_id: sessionId
        }
      }
    ].map(frame => `${JSON.stringify(frame)}\n`).join('')

    const res = spawnSync(PYTHON, ['-m', 'tui_gateway.entry'], {
      cwd: REPO_ROOT,
      encoding: 'utf8',
      input,
      timeout: 30_000,
    })

    expect(res.error).toBeUndefined()
    expect(res.status).toBe(0)

    const frames = res.stdout.split('\n').filter((l) => l.trim()).map((line) => JSON.parse(line))
    const events = frames.filter((frame) => frame.method === 'event').map((frame) => frame.params)
    const responses = frames.filter((frame) => frame.id)

    const eventTypes = events.map((event) => event.type)
    expect(eventTypes[0]).toBe('gateway.ready')
    expect(eventTypes[1]).toBe('session.info')
    expect(eventTypes.at(-1)).toBe('status.update')
    expect(events.some((event) => event.payload?.kind === 'activity')).toBe(true)

    const completeEvents = events.filter((event) => event.type === 'message.complete')
    expect(completeEvents).toHaveLength(2)
    expect(completeEvents[0].session_id).toBe(sessionId)
    expect(completeEvents[1].session_id).toBe(sessionId)
    expect(completeEvents[0].payload.text).toContain('Raygent gateway session is connected')
    expect(completeEvents[1].payload.text).toContain('Raygent gateway session is connected')
    expect(responses.map((frame) => frame.id)).toEqual([1, 2, 3, 4])
    expect(responses[1].result.session_id).toBe(sessionId)
    expect(responses[2].result.session_id).toBe(sessionId)
    expect(responses[3].result.sessions).toEqual([
      expect.objectContaining({
        current: true,
        id: sessionId,
        message_count: 4,
        status: 'idle'
      })
    ])
  })
})
