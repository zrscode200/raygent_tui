import { describe, expect, it } from 'vitest'

import { stringWidth } from '@raygent/ink'

import { OPERATOR_EMOJI_FRAMES, padVerb, VERB_PAD_LEN } from '../components/appChrome.js'
import { VERBS } from '../content/verbs.js'

describe('FaceTicker verb padding', () => {
  it('pads every verb to the same width', () => {
    for (const verb of VERBS) {
      expect(padVerb(verb)).toHaveLength(VERB_PAD_LEN)
    }
  })

  it('keeps trailing ellipsis attached', () => {
    for (const verb of VERBS) {
      expect(padVerb(verb).startsWith(`${verb}…`)).toBe(true)
    }
  })

  it('uses fixed-width Raygent operator frames for emoji indicator style', () => {
    const widths = new Set(OPERATOR_EMOJI_FRAMES.map(frame => stringWidth(frame)))
    const joined = OPERATOR_EMOJI_FRAMES.join('')

    expect(widths).toEqual(new Set([2]))
    expect(joined).toContain('◆')
    expect(joined).not.toMatch(/[⚕🌀🤔✨🍵🔮]/u)
  })
})
