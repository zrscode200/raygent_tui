import { describe, expect, it } from 'vitest'

import { resolveWorkspaceCwd, withDefaultSessionCwd } from '../domain/workspace.js'

describe('workspace cwd defaults', () => {
  it('prefers the launcher workspace cwd over legacy RAYGENT_CWD', () => {
    expect(
      resolveWorkspaceCwd(
        {
          RAYGENT_CWD: '/stale',
          RAYGENT_TUI_WORKSPACE_CWD: '/repo'
        } as NodeJS.ProcessEnv,
        '/app'
      )
    ).toBe('/repo')
  })

  it('keeps legacy RAYGENT_CWD as fallback for attached or older launches', () => {
    expect(resolveWorkspaceCwd({ RAYGENT_CWD: '/legacy' } as NodeJS.ProcessEnv, '/app')).toBe('/legacy')
  })

  it('uses fallback when no workspace env is set', () => {
    expect(resolveWorkspaceCwd({} as NodeJS.ProcessEnv, '/app')).toBe('/app')
  })

  it('injects the default workspace into session.create params', () => {
    expect(withDefaultSessionCwd({ model: 'deepseek-v4-flash' }, { RAYGENT_TUI_WORKSPACE_CWD: '/repo' } as NodeJS.ProcessEnv)).toEqual({
      cwd: '/repo',
      model: 'deepseek-v4-flash'
    })
  })

  it('does not inject fallback cwd into session.create params', () => {
    expect(withDefaultSessionCwd({ model: 'deepseek-v4-flash' }, {} as NodeJS.ProcessEnv)).toEqual({
      model: 'deepseek-v4-flash'
    })
  })

  it('preserves explicit session.create cwd', () => {
    expect(
      withDefaultSessionCwd(
        { cwd: '/explicit', model: 'deepseek-v4-flash' },
        { RAYGENT_TUI_WORKSPACE_CWD: '/repo' } as NodeJS.ProcessEnv
      )
    ).toEqual({
      cwd: '/explicit',
      model: 'deepseek-v4-flash'
    })
  })
})
