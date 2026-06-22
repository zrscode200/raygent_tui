import { describe, expect, it } from 'vitest'

import { hero, HERO_WIDTH, logo, LOGO_WIDTH } from '../banner.js'
import { DEFAULT_THEME } from '../theme.js'

const textOf = (lines: [string, string][]) => lines.map(([, text]) => text).join('\n')

describe('default banner art', () => {
  it('uses Raygent logo art by default', () => {
    const text = textOf(logo(DEFAULT_THEME.color))

    expect(text).toContain('RAYGENT')
    expect(text).not.toMatch(/HERMES/i)
    expect(LOGO_WIDTH).toBeGreaterThan(0)
  })

  it('uses runtime-oriented Raygent hero art by default', () => {
    const text = textOf(hero(DEFAULT_THEME.color))

    expect(text).toContain('RUNTIME')
    expect(text).toContain('RAYGENT')
    expect(text).not.toMatch(/HERMES|CADUCEUS/i)
    expect(HERO_WIDTH).toBeGreaterThan(0)
  })

  it('preserves custom skin overrides for logo and hero art', () => {
    expect(textOf(logo(DEFAULT_THEME.color, '[#ff0000]CUSTOM LOGO[/]'))).toBe('CUSTOM LOGO')
    expect(textOf(hero(DEFAULT_THEME.color, '[#00ff00]CUSTOM HERO[/]'))).toBe('CUSTOM HERO')
  })
})
