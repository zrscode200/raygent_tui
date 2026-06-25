import { spawn, spawnSync } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

// ui-tui/src/__tests__ -> repo root (raygent_TUI), where the tui_gateway/
// package lives and the .venv interpreter resolves.
const REPO_ROOT = resolve(import.meta.dirname, '../../..')
const PYTHON = resolve(REPO_ROOT, '.venv/bin/python')

type GatewayWireFrame = {
  error?: { code: number; message: string }
  id?: number
  method?: string
  params?: {
    payload?: Record<string, any>
    session_id?: string
    type?: string
  }
  result?: Record<string, any>
}

const withInteractiveGateway = async (
  body: (ctx: {
    frames: GatewayWireFrame[]
    waitForFrame: (predicate: (frame: GatewayWireFrame) => boolean) => Promise<GatewayWireFrame>
    writeFrame: (frame: Record<string, unknown>) => void
  }) => Promise<void>
) => {
  const proc = spawn(PYTHON, ['-m', 'tui_gateway.entry'], {
    cwd: REPO_ROOT,
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  const frames: GatewayWireFrame[] = []
  const wakeups: Array<() => void> = []
  let stdoutBuffer = ''
  let stderr = ''

  proc.stdout.setEncoding('utf8')
  proc.stdout.on('data', (chunk: string) => {
    stdoutBuffer += chunk
    let newline = stdoutBuffer.indexOf('\n')
    while (newline >= 0) {
      const line = stdoutBuffer.slice(0, newline)
      stdoutBuffer = stdoutBuffer.slice(newline + 1)
      if (line.trim()) {
        frames.push(JSON.parse(line) as GatewayWireFrame)
      }
      newline = stdoutBuffer.indexOf('\n')
    }
    wakeups.splice(0).forEach(resolve => resolve())
  })

  proc.stderr.setEncoding('utf8')
  proc.stderr.on('data', (chunk: string) => {
    stderr += chunk
  })

  const waitForFrame = async (
    predicate: (frame: GatewayWireFrame) => boolean,
    timeoutMs = 30_000
  ): Promise<GatewayWireFrame> => {
    const deadline = Date.now() + timeoutMs

    while (Date.now() < deadline) {
      const hit = frames.find(predicate)
      if (hit) {
        return hit
      }

      await new Promise<void>(resolve => {
        const timeout = setTimeout(resolve, Math.min(25, Math.max(1, deadline - Date.now())))
        wakeups.push(() => {
          clearTimeout(timeout)
          resolve()
        })
      })
    }

    throw new Error(`timed out waiting for gateway frame; stderr=${stderr}; frames=${JSON.stringify(frames)}`)
  }

  const writeFrame = (frame: Record<string, unknown>) => {
    proc.stdin.write(`${JSON.stringify(frame)}\n`)
  }

  try {
    await waitForFrame(frame => frame.method === 'event' && frame.params?.type === 'gateway.ready')
    await body({ frames, waitForFrame, writeFrame })
  } finally {
    proc.stdin.end()
  }

  const exitCode = await new Promise<number | null>((resolve, reject) => {
    const timeout = setTimeout(() => {
      proc.kill('SIGTERM')
      reject(new Error(`gateway did not exit; stderr=${stderr}`))
    }, 30_000)
    proc.on('exit', code => {
      clearTimeout(timeout)
      resolve(code)
    })
  })

  expect(exitCode).toBe(0)
}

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
    // RTUIH-011: Raygent's opt-in display-safe stream surface is now live.
    expect(ready.params.payload.rendering.message_delta).toBe(true)
    expect(ready.params.payload.rendering.tool_progress).toBe(true)
    expect(ready.params.payload.rendering.reasoning_available).toBe(true)
    // reasoning CONTENT/deltas stay gated (availability only, no hidden CoT)
    expect(ready.params.payload.rendering.reasoning_delta).toBe(false)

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

  it('keeps two prompt submissions in one Raygent gateway session over stdio', async () => {
    const workdir = mkdtempSync(resolve(tmpdir(), 'raygent-tui-gateway-'))
    const sessionId = 'vitest-two-turn-session'
    await withInteractiveGateway(async ({ frames, waitForFrame, writeFrame }) => {
      writeFrame({
        id: 1,
        jsonrpc: '2.0',
        method: 'session.create',
        params: {
          cwd: workdir,
          model: 'demo-model',
          session_id: sessionId
        }
      })
      await waitForFrame(frame => frame.id === 1)

      writeFrame({
        id: 2,
        jsonrpc: '2.0',
        method: 'prompt.submit',
        params: {
          session_id: sessionId,
          text: 'first prompt'
        }
      })
      await waitForFrame(frame => frame.id === 2)

      writeFrame({
        id: 3,
        jsonrpc: '2.0',
        method: 'prompt.submit',
        params: {
          session_id: sessionId,
          text: 'second prompt'
        }
      })
      await waitForFrame(frame => frame.id === 3)

      writeFrame({
        id: 4,
        jsonrpc: '2.0',
        method: 'session.active_list',
        params: {
          current_session_id: sessionId
        }
      })
      await waitForFrame(frame => frame.id === 4)

      writeFrame({
        id: 5,
        jsonrpc: '2.0',
        method: 'session.activate',
        params: {
          session_id: sessionId
        }
      })
      await waitForFrame(frame => frame.id === 5)

      const events = frames.filter((frame) => frame.method === 'event').map((frame) => frame.params)
      const responses = frames.filter((frame) => frame.id)

      const eventTypes = events.map((event) => event?.type)
      expect(eventTypes[0]).toBe('gateway.ready')
      expect(eventTypes[1]).toBe('session.info')
      expect(eventTypes.at(-1)).toBe('status.update')
      expect(events.some((event) => event?.payload?.kind === 'activity')).toBe(true)

      const completeEvents = events.filter((event) => event?.type === 'message.complete')
      expect(completeEvents).toHaveLength(2)
      expect(completeEvents[0]?.session_id).toBe(sessionId)
      expect(completeEvents[1]?.session_id).toBe(sessionId)
      expect(completeEvents[0]?.payload?.text).toContain('Raygent gateway session is connected')
      expect(completeEvents[1]?.payload?.text).toContain('Raygent gateway session is connected')
      expect(responses.map((frame) => frame.id)).toEqual([1, 2, 3, 4, 5])
      expect(responses[1].result?.session_id).toBe(sessionId)
      expect(responses[2].result?.session_id).toBe(sessionId)
      expect(responses[3].result?.sessions).toEqual([
        expect.objectContaining({
          current: true,
          id: sessionId,
          message_count: 4,
          status: 'idle'
        })
      ])
      expect(responses[4].result?.session_id).toBe(sessionId)
      expect(responses[4].result?.message_count).toBe(4)
      expect(responses[4].result?.messages).toEqual([
        expect.objectContaining({ role: 'user', text: 'first prompt' }),
        expect.objectContaining({ role: 'assistant' }),
        expect.objectContaining({ role: 'user', text: 'second prompt' }),
        expect.objectContaining({ role: 'assistant' })
      ])
    })
  })
})
