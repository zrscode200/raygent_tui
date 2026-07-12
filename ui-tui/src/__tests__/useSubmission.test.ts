import { describe, expect, it, vi } from 'vitest'

import { submitAfterDropDetection } from '../app/useSubmission.js'
import type { InputDetectDropResponse } from '../gatewayTypes.js'

describe('drop-detection submission routing', () => {
  it('submits a detected file only while the originating session remains selected', async () => {
    let currentSession = 'session-a'
    let resolveDetection: ((value: InputDetectDropResponse) => void) | undefined

    const detected = new Promise<InputDetectDropResponse>(resolve => {
      resolveDetection = resolve
    })

    const onDetected = vi.fn()
    const submit = vi.fn()

    const pending = submitAfterDropDetection({
      detect: () => detected,
      expand: value => `expanded:${value}`,
      isCurrentSession: () => currentSession === 'session-a',
      onDetected,
      submit,
      text: '/tmp/report.txt'
    })

    currentSession = 'session-b'
    resolveDetection?.({ matched: true, name: 'report.txt', text: 'attached report' })

    await expect(pending).resolves.toBe(false)
    expect(onDetected).not.toHaveBeenCalled()
    expect(submit).not.toHaveBeenCalled()
  })

  it('does not fall back to a raw submission after detection rejects in another session', async () => {
    let currentSession = 'session-a'
    let rejectDetection: ((reason: Error) => void) | undefined

    const detected = new Promise<InputDetectDropResponse>((_resolve, reject) => {
      rejectDetection = reject
    })

    const submit = vi.fn()

    const pending = submitAfterDropDetection({
      detect: () => detected,
      expand: value => value,
      isCurrentSession: () => currentSession === 'session-a',
      onDetected: vi.fn(),
      submit,
      text: 'private prompt'
    })

    currentSession = 'session-b'
    rejectDetection?.(new Error('detection failed'))

    await expect(pending).resolves.toBe(false)
    expect(submit).not.toHaveBeenCalled()
  })

  it('preserves the normal same-session fallback when no file is detected', async () => {
    const submit = vi.fn()

    await expect(
      submitAfterDropDetection({
        detect: async () => ({ matched: false }),
        expand: value => `expanded:${value}`,
        isCurrentSession: () => true,
        onDetected: vi.fn(),
        submit,
        text: 'hello'
      })
    ).resolves.toBe(true)
    expect(submit).toHaveBeenCalledWith('hello', 'expanded:hello')
  })
})
