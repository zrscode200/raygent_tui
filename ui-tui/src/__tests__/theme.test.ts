import { afterEach, describe, expect, it, vi } from 'vitest'

// `theme.js` reads `process.env` at module-load to compute DEFAULT_THEME,
// and `themeFromSkin` closes over terminal normalization. A developer shell with
// RAYGENT_TUI_THEME=light (or RAYGENT_TUI_BACKGROUND set to something
// bright) would flip the base and turn these assertions into a local-
// only failure.  We sterilize the relevant env vars + dynamically
// import the module fresh so EVERY symbol that closes over the env
// (DEFAULT_THEME, DARK_THEME, LIGHT_THEME, themeFromSkin) is loaded against
// a known-empty environment.
//
// `detectLightMode` takes env as an explicit arg, so it's safe to import
// statically — but we stay consistent and dynamic-import it too.
const RELEVANT_ENV = [
  'RAYGENT_TUI_LIGHT',
  'RAYGENT_TUI_THEME',
  'RAYGENT_TUI_BACKGROUND',
  'COLORFGBG',
  'COLORTERM',
  'TERM_PROGRAM'
] as const

async function importThemeWithEnv(env: Partial<Record<(typeof RELEVANT_ENV)[number], string>> = {}) {
  for (const key of RELEVANT_ENV) {
    vi.stubEnv(key, env[key] ?? '')
  }

  vi.resetModules()

  return import('../theme.js')
}

async function importThemeWithCleanEnv() {
  return importThemeWithEnv()
}

afterEach(() => {
  vi.unstubAllEnvs()
  vi.resetModules()
})

describe('DEFAULT_THEME', () => {
  it('has brand defaults', async () => {
    const { DEFAULT_THEME } = await importThemeWithCleanEnv()

    expect(DEFAULT_THEME.brand.name).toBe('Raygent')
    expect(DEFAULT_THEME.brand.prompt).toBe('❯')
    expect(DEFAULT_THEME.brand.tool).toBe('┊')
    expect(DEFAULT_THEME.brand.welcome).toBe('Ask Raygent or use /help for commands.')
    expect(DEFAULT_THEME.brand.goodbye).toBe('Raygent session closed.')
    expect(DEFAULT_THEME.brand.helpHeader).toBe('Raygent Commands')
  })

  it('has color palette', async () => {
    const { DEFAULT_THEME } = await importThemeWithCleanEnv()

    expect(DEFAULT_THEME.color.primary).toBe('#8CE7D1')
    expect(DEFAULT_THEME.color.accent).toBe('#7AA2F7')
    expect(DEFAULT_THEME.color.error).toBe('#FB7185')
  })

  it('does not use the old gold-dominant seed palette by default', async () => {
    const { DEFAULT_THEME } = await importThemeWithCleanEnv()

    expect(Object.values(DEFAULT_THEME.color)).not.toContain('#FFD700')
    expect(Object.values(DEFAULT_THEME.color)).not.toContain('#FFBF00')
    expect(Object.values(DEFAULT_THEME.color)).not.toContain('#CD7F32')
  })
})

describe('LIGHT_THEME', () => {
  it('avoids bright-yellow accents unreadable on white backgrounds (#11300)', async () => {
    const { LIGHT_THEME } = await importThemeWithCleanEnv()

    expect(LIGHT_THEME.color.primary).not.toBe('#FFD700')
    expect(LIGHT_THEME.color.accent).not.toBe('#FFBF00')
    expect(LIGHT_THEME.color.muted).not.toBe('#B8860B')
    expect(LIGHT_THEME.color.statusWarn).not.toBe('#FFD700')
  })

  it('keeps the same shape as DARK_THEME', async () => {
    const { DARK_THEME, LIGHT_THEME } = await importThemeWithCleanEnv()

    expect(Object.keys(LIGHT_THEME.color).sort()).toEqual(Object.keys(DARK_THEME.color).sort())
    expect(LIGHT_THEME.brand).toEqual(DARK_THEME.brand)
  })
})

describe('DEFAULT_THEME aliasing', () => {
  it('defaults to DARK_THEME when nothing signals light', async () => {
    const { DEFAULT_THEME, DARK_THEME: DARK } = await importThemeWithCleanEnv()

    expect(DEFAULT_THEME).toBe(DARK)
  })
})

describe('detectLightMode', () => {
  it('returns false on empty env', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({})).toBe(false)
  })

  it('defaults Apple Terminal to light when no stronger signal is present', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ TERM_PROGRAM: 'Apple_Terminal' })).toBe(true)
  })

  it('honors RAYGENT_TUI_LIGHT on/off', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ RAYGENT_TUI_LIGHT: '1' })).toBe(true)
    expect(detectLightMode({ RAYGENT_TUI_LIGHT: 'true' })).toBe(true)
    expect(detectLightMode({ RAYGENT_TUI_LIGHT: 'on' })).toBe(true)
    expect(detectLightMode({ RAYGENT_TUI_LIGHT: '0' })).toBe(false)
    expect(detectLightMode({ RAYGENT_TUI_LIGHT: 'off' })).toBe(false)
  })

  it('sniffs COLORFGBG bg slots 7 and 15 as light (#11300)', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ COLORFGBG: '0;15' })).toBe(true)
    expect(detectLightMode({ COLORFGBG: '0;default;15' })).toBe(true)
    expect(detectLightMode({ COLORFGBG: '0;7' })).toBe(true)
    expect(detectLightMode({ COLORFGBG: '15;0' })).toBe(false)
    expect(detectLightMode({ COLORFGBG: '7;default;0' })).toBe(false)
  })

  it('falls through on malformed COLORFGBG with empty/non-numeric trailing field', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()
    // `Number('')` is 0, so `'15;'` would have been read as bg=0
    // (authoritative dark) and incorrectly blocked TERM_PROGRAM.
    // The strict /^\d+$/ guard makes these fall through instead.
    const allowList = new Set(['Apple_Terminal'])

    expect(detectLightMode({ COLORFGBG: '15;', TERM_PROGRAM: 'Apple_Terminal' }, allowList)).toBe(true)
    expect(detectLightMode({ COLORFGBG: 'default;default', TERM_PROGRAM: 'Apple_Terminal' }, allowList)).toBe(true)
    // Without an allow-list match, fall-through still defaults to dark.
    expect(detectLightMode({ COLORFGBG: '15;' })).toBe(false)
  })

  it('lets RAYGENT_TUI_LIGHT=0 override a light COLORFGBG', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ COLORFGBG: '0;15', RAYGENT_TUI_LIGHT: '0' })).toBe(false)
  })

  it('honors RAYGENT_TUI_THEME=light/dark as a symmetric explicit override', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ RAYGENT_TUI_THEME: 'light' })).toBe(true)
    expect(detectLightMode({ RAYGENT_TUI_THEME: 'dark' })).toBe(false)
    expect(detectLightMode({ COLORFGBG: '0;15', RAYGENT_TUI_THEME: 'dark' })).toBe(false)
    expect(detectLightMode({ COLORFGBG: '15;0', RAYGENT_TUI_THEME: 'light' })).toBe(true)
  })

  it('uses RAYGENT_TUI_BACKGROUND luminance when COLORFGBG is missing', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()

    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#ffffff' })).toBe(true)
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#000000' })).toBe(false)
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#1e1e1e' })).toBe(false)
    // Three-char hex normalises like CSS.
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#fff' })).toBe(true)
    // Garbage falls through to the default-dark path.
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: 'not-a-colour' })).toBe(false)
  })

  it('rejects partially-invalid hex instead of silently truncating', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()
    // `parseInt('fffgff'.slice(2,4), 16)` would return 15 — the strict
    // regex must reject these inputs so they fall through to default-
    // dark instead of producing a false-positive light reading.
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#fffgff' })).toBe(false)
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: 'ffggff' })).toBe(false)
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#xyz' })).toBe(false)
    // Wrong length also rejected (no implicit padding/truncation).
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#fffff' })).toBe(false)
    expect(detectLightMode({ RAYGENT_TUI_BACKGROUND: '#fffffff' })).toBe(false)
  })

  it('treats COLORFGBG as authoritative when present so it dominates the TERM_PROGRAM allow-list', async () => {
    const { detectLightMode } = await importThemeWithCleanEnv()
    // Injecting the allow-list keeps this precedence rule explicit even if
    // production defaults change.
    const allowList = new Set(['Apple_Terminal'])

    // Sanity: the allow-list alone WOULD turn this terminal light.
    expect(detectLightMode({ TERM_PROGRAM: 'Apple_Terminal' }, allowList)).toBe(true)

    // Dark COLORFGBG must beat the allow-list.
    expect(detectLightMode({ COLORFGBG: '15;0', TERM_PROGRAM: 'Apple_Terminal' }, allowList)).toBe(false)
  })
})

describe('themeFromSkin', () => {
  it('preserves semantic and non-color cues across the complete skin matrix', async () => {
    const { DARK_THEME, LIGHT_THEME, themeFromSkin } = await importThemeWithCleanEnv()
    const selections = [
      'auto',
      'raygent_dark',
      'raygent_light',
      'high_contrast',
      'profile',
      'iris'
    ] as const
    const labels = {
      auto: 'Auto',
      high_contrast: 'High Contrast',
      iris: 'Iris',
      profile: 'Profile',
      raygent_dark: 'Raygent Dark',
      raygent_light: 'Raygent Light'
    } as const

    for (const background of ['dark', 'light'] as const) {
      for (const colorMode of ['truecolor', 'ansi256'] as const) {
        for (const selection of selections) {
          const variant = selection === 'raygent_dark'
            ? 'dark'
            : selection === 'raygent_light'
              ? 'light'
              : background
          const id = selection === 'auto'
            ? variant === 'light' ? 'raygent_light' : 'raygent_dark'
            : selection
          const base = variant === 'light' ? LIGHT_THEME : DARK_THEME
          const theme = themeFromSkin({
            color_mode: colorMode,
            colors: base.color,
            glyphs: base.glyph,
            id,
            label: labels[selection],
            ...(selection === 'profile' ? { profile_preset: 'developer' } : {}),
            schema_version: 1,
            selection,
            variant
          })

          expect(theme.skin).toMatchObject({ color_mode: colorMode, id, selection, variant })
          expect(theme.glyph.focus).toBe('▌')
          expect(theme.glyph.disclosureClosed).not.toBe(theme.glyph.disclosureOpen)
          expect(theme.color.text).not.toBe(theme.color.completionBg)
          expect(theme.color.muted).not.toBe(theme.color.completionBg)
          expect(theme.color.selectionBg).not.toBe(theme.color.completionBg)
          expect(theme.color.ok).not.toBe(theme.color.error)
          expect(theme.color.warn).not.toBe(theme.color.error)
          expect(theme.color.diffAdded).not.toBe(theme.color.diffRemoved)
          expect(theme.color.diffAddedWord).not.toBe(theme.color.diffRemovedWord)
        }
      }
    }
  })

  it('consumes a complete typed palette while keeping Raygent identity fixed', async () => {
    const { DARK_THEME, themeFromSkin } = await importThemeWithCleanEnv()
    const theme = themeFromSkin({
      color_mode: 'truecolor',
      colors: { ...DARK_THEME.color, primary: '#FF0000', selectionBg: '#123456' },
      glyphs: { disclosureClosed: '▸', disclosureOpen: '▾', focus: '▌', product: '◆' },
      id: 'iris',
      label: 'Iris',
      schema_version: 1,
      selection: 'iris',
      variant: 'dark'
    })

    expect(theme.color.primary).toBe('#FF0000')
    expect(theme.color.selectionBg).toBe('#123456')
    expect(theme.brand).toEqual(DARK_THEME.brand)
    expect(theme).not.toHaveProperty('bannerLogo')
    expect(theme).not.toHaveProperty('bannerHero')
    expect(theme.skin).toMatchObject({ id: 'iris', label: 'Iris', selection: 'iris', variant: 'dark' })
    expect(theme.glyph.focus).toBe('▌')
  })

  it('keeps the bootstrap theme when the descriptor is missing or incomplete', async () => {
    const { DEFAULT_THEME, themeFromSkin } = await importThemeWithCleanEnv()

    expect(themeFromSkin(undefined)).toBe(DEFAULT_THEME)
    expect(themeFromSkin({ schema_version: 1, colors: {} } as any)).toBe(DEFAULT_THEME)
  })

  it('normalizes descriptor foregrounds on light Apple Terminal', async () => {
    const { LIGHT_THEME, themeFromSkin } = await importThemeWithEnv({ TERM_PROGRAM: 'Apple_Terminal' })
    const theme = themeFromSkin({
      color_mode: 'ansi256',
      colors: { ...LIGHT_THEME.color, text: '#FFF8DC', prompt: '#FFF8DC', muted: '#B8860B' },
      glyphs: LIGHT_THEME.glyph,
      id: 'raygent_light',
      label: 'Raygent Light',
      schema_version: 1,
      selection: 'raygent_light',
      variant: 'light'
    })

    expect(theme.color.primary).toBe(LIGHT_THEME.color.primary)
    expect(theme.color.muted).toBe('ansi256(245)')
    expect(theme.color.text).toBe('ansi256(136)')
    expect(theme.color.prompt).toBe('ansi256(136)')
  })

  it('does not normalize Apple Terminal when truecolor is advertised', async () => {
    const { LIGHT_THEME, themeFromSkin } = await importThemeWithEnv({ COLORTERM: 'truecolor', TERM_PROGRAM: 'Apple_Terminal' })
    const theme = themeFromSkin({
      color_mode: 'truecolor',
      colors: { ...LIGHT_THEME.color, text: '#FFF8DC' },
      glyphs: LIGHT_THEME.glyph,
      id: 'raygent_light',
      label: 'Raygent Light',
      schema_version: 1,
      selection: 'raygent_light',
      variant: 'light'
    })

    expect(theme.color.text).toBe('#FFF8DC')
  })

  it('retains the resolved Profile preset as display metadata', async () => {
    const { DARK_THEME, themeFromSkin } = await importThemeWithCleanEnv()
    const theme = themeFromSkin({
      color_mode: 'truecolor',
      colors: DARK_THEME.color,
      glyphs: DARK_THEME.glyph,
      id: 'profile',
      label: 'Profile',
      profile_preset: 'developer',
      schema_version: 1,
      selection: 'profile',
      variant: 'dark'
    })

    expect(theme.skin.profile_preset).toBe('developer')
  })
})
