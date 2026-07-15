import { stringWidth } from '@raygent/ink'
import { describe, expect, it } from 'vitest'

import { busyIndicatorWidth, OPERATOR_EMOJI_FRAMES } from '../components/appChrome.js'
import { VOICE_STATUS } from '../content/voice.js'

describe('deterministic activity ticker', () => {
  it('reserves the same stable operational label for every indicator style', () => {
    for (const style of ['kaomoji', 'emoji', 'ascii', 'unicode'] as const) {
      expect(busyIndicatorWidth(style, false)).toBeGreaterThan(stringWidth(VOICE_STATUS.runningTurn))
    }
  })

  it('uses fixed-width Raygent product frames instead of random operational faces', () => {
    const widths = new Set(OPERATOR_EMOJI_FRAMES.map(frame => stringWidth(frame)))
    const joined = OPERATOR_EMOJI_FRAMES.join('')

    expect(widths).toEqual(new Set([2]))
    expect(joined).toContain('◆')
    expect(joined).not.toMatch(/[⚕🌀🤔✨🍵🔮]/u)
  })

  it('reserves elapsed time without changing the live label', () => {
    for (const style of ['kaomoji', 'emoji', 'ascii', 'unicode'] as const) {
      expect(busyIndicatorWidth(style, true)).toBeGreaterThan(busyIndicatorWidth(style, false))
    }
  })
})
