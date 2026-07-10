import { describe, expect, it } from 'vitest'

import { approvalAction, approvalChoiceIsAvailable } from '../components/prompts.js'

describe('approvalAction — pure key dispatch for ApprovalPrompt', () => {
  it('maps Esc to deny — parity with global Ctrl+C cancellation', () => {
    expect(approvalAction('', { escape: true }, 0)).toEqual({ kind: 'choose', choice: 'deny' })
    expect(approvalAction('', { escape: true }, 2)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('maps number keys 1..4 to once/session/always/deny in registration order', () => {
    expect(approvalAction('1', {}, 0)).toEqual({ kind: 'choose', choice: 'once' })
    expect(approvalAction('2', {}, 0)).toEqual({ kind: 'choose', choice: 'session' })
    expect(approvalAction('3', {}, 0)).toEqual({ kind: 'choose', choice: 'always' })
    expect(approvalAction('4', {}, 0)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('ignores out-of-range numbers', () => {
    expect(approvalAction('0', {}, 1)).toEqual({ kind: 'noop' })
    expect(approvalAction('5', {}, 1)).toEqual({ kind: 'noop' })
    expect(approvalAction('9', {}, 1)).toEqual({ kind: 'noop' })
  })

  it('confirms the current selection on Enter', () => {
    expect(approvalAction('', { return: true }, 0)).toEqual({ kind: 'choose', choice: 'once' })
    expect(approvalAction('', { return: true }, 3)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('ignores Enter when a stale selection points beyond current choices', () => {
    expect(approvalAction('', { return: true }, 5, ['once', 'deny'])).toEqual({ kind: 'noop' })
  })

  it('moves selection up/down within bounds', () => {
    expect(approvalAction('', { upArrow: true }, 2)).toEqual({ kind: 'move', delta: -1 })
    expect(approvalAction('', { downArrow: true }, 1)).toEqual({ kind: 'move', delta: 1 })
  })

  it('clamps selection movement at the edges', () => {
    expect(approvalAction('', { upArrow: true }, 0)).toEqual({ kind: 'noop' })
    expect(approvalAction('', { downArrow: true }, 3)).toEqual({ kind: 'noop' })
  })

  it('Esc beats numeric/return — denying is always the first interpretation', () => {
    // If a terminal somehow delivers Esc + a digit in the same event, deny
    // wins.  Documents the precedence so a future refactor doesn't flip it.
    expect(approvalAction('1', { escape: true }, 0)).toEqual({ kind: 'choose', choice: 'deny' })
    expect(approvalAction('', { escape: true, return: true }, 1)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('returns noop for unrelated keystrokes (printable letters etc.)', () => {
    expect(approvalAction('a', {}, 0)).toEqual({ kind: 'noop' })
    expect(approvalAction(' ', {}, 0)).toEqual({ kind: 'noop' })
  })

  it('respects a reduced option set when permanent allow is disabled', () => {
    // tirith content-security warning present → no "always"; the 3-item set is
    // once/session/deny, so 3 maps to deny and 4 is out of range.
    const opts = ['once', 'session', 'deny'] as const

    expect(approvalAction('3', {}, 0, opts)).toEqual({ kind: 'choose', choice: 'deny' })
    expect(approvalAction('4', {}, 0, opts)).toEqual({ kind: 'noop' })
    expect(approvalAction('', { downArrow: true }, 2, opts)).toEqual({ kind: 'noop' })
    expect(approvalAction('', { return: true }, 2, opts)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('respects current-request-only approval options', () => {
    const opts = ['once', 'deny'] as const

    expect(approvalAction('1', {}, 0, opts)).toEqual({ kind: 'choose', choice: 'once' })
    expect(approvalAction('2', {}, 0, opts)).toEqual({ kind: 'choose', choice: 'deny' })
    expect(approvalAction('3', {}, 0, opts)).toEqual({ kind: 'noop' })
    expect(approvalAction('', { return: true }, 1, opts)).toEqual({ kind: 'choose', choice: 'deny' })
  })

  it('respects backend-provided durable and feedback choices', () => {
    const opts = ['once', 'session', 'always', 'deny', 'deny_always', 'deny_with_feedback'] as const

    expect(approvalAction('5', {}, 0, opts)).toEqual({ kind: 'choose', choice: 'deny_always' })
    expect(approvalAction('6', {}, 0, opts)).toEqual({ kind: 'choose', choice: 'deny_with_feedback' })
    expect(approvalAction('', { return: true }, 5, opts)).toEqual({ kind: 'choose', choice: 'deny_with_feedback' })
  })

  it('blocks allow choices until every command page was reviewed', () => {
    expect(approvalChoiceIsAvailable('once', 10, 11)).toBe(false)
    expect(approvalChoiceIsAvailable('session', 10, 11)).toBe(false)
    expect(approvalChoiceIsAvailable('always', 11, 11)).toBe(true)
    expect(approvalChoiceIsAvailable('deny', 0, 11)).toBe(true)
    expect(approvalChoiceIsAvailable('deny_with_feedback', 0, 11)).toBe(true)
  })
})
