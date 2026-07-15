import { describe, expect, it } from 'vitest'

import type { Line } from '../banner.js'
import { hero, HERO_WIDTH, logo, LOGO_WIDTH } from '../banner.js'
import { DEFAULT_THEME } from '../theme.js'

const textOf = (lines: Line[]) => lines.map(line => line.map(([, text]) => text).join('')).join('\n')
const maxWidthOf = (lines: Line[]) => Math.max(...lines.map(line => line.reduce((sum, [, text]) => sum + text.length, 0)))

describe('default banner art', () => {
  it('uses Raygent logo art by default', () => {
    const lines = logo(DEFAULT_THEME.color)
    const text = textOf(lines)

    expect(text).toContain('██████╗')
    expect(text).not.toContain('                         RAYGENT')
    expect(text).not.toMatch(/HERMES/i)
    expect(LOGO_WIDTH).toBeGreaterThan(0)
    expect(lines.map(line => line[0]?.[0])).toEqual([
      DEFAULT_THEME.color.primary,
      DEFAULT_THEME.color.primary,
      DEFAULT_THEME.color.accent,
      DEFAULT_THEME.color.accent,
      DEFAULT_THEME.color.border,
      DEFAULT_THEME.color.border
    ])
  })

  it('uses Raygent armillary hero art by default', () => {
    const lines = hero(DEFAULT_THEME.color)
    const text = textOf(lines)
    const colors = lines.flat().map(([color]) => color)

    expect(text).toContain('⣿')
    expect(colors).toContain(DEFAULT_THEME.color.warn)
    expect(colors).toContain(DEFAULT_THEME.color.primary)
    expect(text).not.toMatch(/HERMES|CADUCEUS/i)
    expect(HERO_WIDTH).toBeGreaterThan(0)
  })

  it('uses smaller armillary art when the available hero width is constrained', () => {
    const expanded = hero(DEFAULT_THEME.color, 64)
    const wide = hero(DEFAULT_THEME.color, 48)
    const compact = hero(DEFAULT_THEME.color, 36)

    expect(HERO_WIDTH).toBeGreaterThan(48)
    expect(maxWidthOf(expanded)).toBeGreaterThan(48)
    expect(maxWidthOf(wide)).toBeLessThanOrEqual(48)
    expect(textOf(wide)).toContain('⣿')
    expect(textOf(compact)).toContain('⣿')
    expect(maxWidthOf(compact)).toBeLessThanOrEqual(36)
  })

  it('keeps product identity fixed rather than accepting skin-authored art', () => {
    expect(textOf(logo(DEFAULT_THEME.color))).toContain('██████╗')
    expect(textOf(hero(DEFAULT_THEME.color))).toContain('⣿')
  })
})
