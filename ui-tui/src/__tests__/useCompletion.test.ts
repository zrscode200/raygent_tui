import { describe, expect, it } from 'vitest'

import { completionRequestForInput } from '../hooks/useCompletion.js'

describe('completionRequestForInput', () => {
  it('completes real slash commands from the local TUI registry', () => {
    expect(completionRequestForInput('/help')).toMatchObject({
      kind: 'local.slash',
      items: [{ display: '/help', text: 'help' }],
      replaceFrom: 1
    })
  })

  it('completes aliases to canonical local commands', () => {
    expect(completionRequestForInput('/ex')).toMatchObject({
      kind: 'local.slash',
      items: [{ display: '/quit', text: 'quit' }],
      replaceFrom: 1
    })
  })

  it('keeps /model argument completion owned by the model picker', () => {
    expect(completionRequestForInput('/model ')).toBeNull()
  })

  it('does not route absolute paths through slash completion', () => {
    expect(
      completionRequestForInput('/home/d/Desktop/agenda/CrimsonRed/.raygent/plans/2026-05-04-HANDOFF-NEXT.md')
    ).toMatchObject({
      kind: 'gateway.path',
      method: 'complete.path',
      params: { word: '/home/d/Desktop/agenda/CrimsonRed/.raygent/plans/2026-05-04-HANDOFF-NEXT.md' },
      replaceFrom: 0
    })
  })

  it('keeps path completion for trailing absolute path tokens', () => {
    expect(completionRequestForInput('read /home/d/Desktop/file.md')).toMatchObject({
      kind: 'gateway.path',
      method: 'complete.path',
      params: { word: '/home/d/Desktop/file.md' },
      replaceFrom: 5
    })
  })

  it('routes relative, parent-relative, and home-relative path tokens to path completion', () => {
    expect(completionRequestForInput('./src')).toMatchObject({
      kind: 'gateway.path',
      method: 'complete.path',
      params: { word: './src' },
      replaceFrom: 0
    })
    expect(completionRequestForInput('open ../notes')).toMatchObject({
      kind: 'gateway.path',
      method: 'complete.path',
      params: { word: '../notes' },
      replaceFrom: 5
    })
    expect(completionRequestForInput('attach ~/Desktop')).toMatchObject({
      kind: 'gateway.path',
      method: 'complete.path',
      params: { word: '~/Desktop' },
      replaceFrom: 7
    })
  })

  it('leaves plain text alone', () => {
    expect(completionRequestForInput('hello there')).toBeNull()
  })
})
