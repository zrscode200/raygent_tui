import { describe, expect, it } from 'vitest'

import {
  identityRailContent,
  idleArtworkMode,
  minimumWidthNoticeLines,
  shellTier
} from '../components/shellChrome.js'
import { DEFAULT_THEME } from '../theme.js'

describe('shell responsive tiers', () => {
  it.each([
    [39, 'minimum'],
    [40, 'narrow'],
    [59, 'narrow'],
    [60, 'compact'],
    [99, 'compact'],
    [100, 'wide']
  ] as const)('maps %i columns to %s', (cols, expected) => {
    expect(shellTier(cols)).toBe(expected)
  })

  it('uses stable below-minimum copy at both narrow and tiny widths', () => {
    expect(minimumWidthNoticeLines(39)).toEqual(['Raygent · terminal too narrow', '40 columns required · 39 available'])
    expect(minimumWidthNoticeLines(12)).toEqual(['Raygent', 'Need 40 cols · 12'])
  })
})

describe('shell identity and idle art', () => {
  const info = {
    model: 'deepseek/deepseek-v4-pro',
    runtime_profile: { preset: 'developer' },
    skills: {},
    tools: {}
  }

  it('keeps narrow identity compact and discloses richer facts as width grows', () => {
    const narrow = identityRailContent({
      cols: 48,
      cwdLabel: '~/repo (main)',
      info,
      sessionTitle: 'Design pass',
      sid: 'session-1234567890',
      theme: DEFAULT_THEME
    })
    const wide = identityRailContent({
      cols: 120,
      cwdLabel: '~/repo (main)',
      info,
      sessionTitle: 'Design pass',
      sid: 'session-1234567890',
      theme: DEFAULT_THEME
    })

    expect(narrow.left).toBe(`${DEFAULT_THEME.glyph.product} Raygent`)
    expect(narrow.right).toBe('deepseek v4 pro')
    expect(wide.left).toContain('Design pass · Developer')
    expect(wide.right).toBe('~/repo (main) · deepseek v4 pro')
  })

  it('shows both fixed artworks only with signed wide-and-tall space', () => {
    expect(idleArtworkMode(99, 40)).toBe('wordmark')
    expect(idleArtworkMode(100, 27)).toBe('wordmark')
    expect(idleArtworkMode(100, 28)).toBe('full')
    expect(idleArtworkMode(67, 40)).toBe('none')
  })
})
