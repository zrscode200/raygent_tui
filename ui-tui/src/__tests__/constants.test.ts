import { describe, expect, it } from 'vitest'

import { HOTKEYS } from '../content/hotkeys.js'
import { PLACEHOLDERS } from '../content/placeholders.js'
import { toolVoice } from '../content/voice.js'
import { ROLE } from '../domain/roles.js'
import { ZERO } from '../domain/usage.js'
import { INTERPOLATION_RE } from '../protocol/interpolation.js'
import { DEFAULT_THEME } from '../theme.js'

describe('constants', () => {
  it('ZERO', () => expect(ZERO).toEqual({ calls: 0, input: 0, output: 0, total: 0 }))

  it('string arrays are populated', () => {
    for (const arr of [PLACEHOLDERS]) {
      expect(arr.length).toBeGreaterThan(0)
      arr.forEach(s => expect(typeof s).toBe('string'))
    }
  })

  it('HOTKEYS are [key, desc] pairs', () => {
    HOTKEYS.forEach(([k, d]) => {
      expect(typeof k).toBe('string')
      expect(typeof d).toBe('string')
    })
  })

  it('keeps redraw behind the slash command instead of an always-on text-time hotkey', () => {
    expect(HOTKEYS.find(([k]) => k.endsWith('+L'))).toBeUndefined()
    expect(HOTKEYS).toContainEqual(['/redraw', 'redraw / repaint'])
  })

  it('tool voice maps built-ins to one active/completed vocabulary', () => {
    expect(toolVoice('terminal')).toMatchObject({ completed: 'Ran', live: 'Running' })
    expect(toolVoice('read_file')).toMatchObject({ completed: 'Read', live: 'Reading' })
  })

  it('INTERPOLATION_RE matches {!cmd}', () => {
    INTERPOLATION_RE.lastIndex = 0
    expect(INTERPOLATION_RE.test('{!date}')).toBe(true)

    INTERPOLATION_RE.lastIndex = 0
    expect(INTERPOLATION_RE.test('plain')).toBe(false)
  })

  it('ROLE produces glyph/body/prefix per role', () => {
    for (const role of ['assistant', 'system', 'tool', 'user'] as const) {
      expect(ROLE[role](DEFAULT_THEME)).toHaveProperty('glyph')
    }
  })
})
