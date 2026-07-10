import { Box, Text, useInput, wrapAnsi } from '@raygent/ink'
import { useEffect, useState } from 'react'

import { isMac } from '../lib/platform.js'
import type { Theme } from '../theme.js'
import type { ApprovalReq, ClarifyReq, ConfirmReq } from '../types.js'

import { TextInput } from './textInput.js'

const APPROVAL_OPTS = ['once', 'session', 'always', 'deny'] as const
// tirith warning present → backend downgrades "always" to session scope, so drop it.
const APPROVAL_OPTS_NO_ALWAYS = APPROVAL_OPTS.filter(o => o !== 'always')
const APPROVAL_OPTS_CURRENT_REQUEST = APPROVAL_OPTS.filter(o => o === 'once' || o === 'deny')
const LABELS: Record<string, string> = {
  always: 'Always allow',
  deny: 'Deny',
  deny_always: 'Always deny',
  deny_with_feedback: 'Deny with feedback',
  once: 'Allow once',
  session: 'Allow this session'
}
const CMD_PREVIEW_LINES = 10

type ApprovalChoiceId = 'always' | 'deny' | 'once' | 'session' | string
type ApprovalOption = {
  id: ApprovalChoiceId
  label: string
  requiresFeedback?: boolean
  ruleCount?: number
  rules?: string[]
  scope?: string
}

type ApprovalKey = {
  downArrow?: boolean
  escape?: boolean
  return?: boolean
  upArrow?: boolean
}

type ApprovalAction = { kind: 'choose'; choice: ApprovalChoiceId } | { kind: 'move'; delta: -1 | 1 } | { kind: 'noop' }

export const approvalChoiceIsAvailable = (choice: string, reviewedLines: number, totalLines: number) =>
  choice.startsWith('deny') || reviewedLines >= totalLines

/**
 * Pure key-dispatch for the approval prompt — exported so the regression
 * matrix (Esc, Ctrl+C-equivalent, number keys, Enter, ↑↓) is testable
 * without mounting React + Ink + a fake stdin.  The component just maps the
 * action onto its own state setters.
 *
 * Esc and number keys both terminate the prompt; Esc maps to deny (parity
 * with the global Ctrl+C handler that already calls cancelOverlayFromCtrlC
 * for approvals).  Numbers 1..opts.length pick the labelled choice.  Enter
 * confirms the current selection.  ↑/↓ moves the selection within bounds.
 */
export function approvalAction(
  ch: string,
  key: ApprovalKey,
  sel: number,
  opts: readonly ApprovalChoiceId[] = APPROVAL_OPTS
): ApprovalAction {
  if (key.escape) {
    return { kind: 'choose', choice: 'deny' }
  }

  const n = parseInt(ch, 10)

  if (n >= 1 && n <= opts.length) {
    return { kind: 'choose', choice: opts[n - 1]! }
  }

  if (key.return) {
    const choice = opts[sel]
    return choice ? { kind: 'choose', choice } : { kind: 'noop' }
  }

  if (key.upArrow && sel > 0) {
    return { kind: 'move', delta: -1 }
  }

  if (key.downArrow && sel < opts.length - 1) {
    return { kind: 'move', delta: 1 }
  }

  return { kind: 'noop' }
}

function approvalOptions(req: ApprovalReq): ApprovalOption[] {
  if (req.choices?.length) {
    return req.choices.map(choice => ({
      id: choice.id,
      label: choice.label || LABELS[choice.id] || choice.id,
      requiresFeedback: choice.requiresFeedback,
      ruleCount: choice.ruleCount,
      rules: choice.rules,
      scope: choice.scope
    }))
  }

  const ids =
    req.allowSession === false
      ? APPROVAL_OPTS_CURRENT_REQUEST
      : req.allowPermanent === false
        ? APPROVAL_OPTS_NO_ALWAYS
        : APPROVAL_OPTS

  return ids.map(id => ({ id, label: LABELS[id] }))
}

export function ApprovalPrompt({ cols = 80, onChoice, req, t }: ApprovalPromptProps) {
  const [sel, setSel] = useState(0)
  const [feedbackChoice, setFeedbackChoice] = useState<null | ApprovalOption>(null)
  const [feedback, setFeedback] = useState('')
  const [commandOffset, setCommandOffset] = useState(0)
  const [reviewedCommandLines, setReviewedCommandLines] = useState(0)
  const options = approvalOptions(req)
  const opts = options.map(o => o.id)
  const requestKey = req.requestId ?? `${req.description}\n${req.command}`
  // Border + paddingX + inner padding is approximately eight columns.
  const innerWidth = Math.max(20, cols - 8)
  const rawLines = req.command
    .split('\n')
    .flatMap(line => wrapAnsi(line, innerWidth, { hard: true, trim: false }).split('\n'))
  const maxCommandOffset = Math.max(0, rawLines.length - CMD_PREVIEW_LINES)
  const shown = rawLines.slice(commandOffset, commandOffset + CMD_PREVIEW_LINES)

  useEffect(() => {
    setSel(0)
    setFeedbackChoice(null)
    setFeedback('')
    setCommandOffset(0)
    setReviewedCommandLines(Math.min(CMD_PREVIEW_LINES, rawLines.length))
  }, [innerWidth, rawLines.length, requestKey])

  useEffect(() => {
    if (sel >= opts.length) {
      setSel(Math.max(0, opts.length - 1))
    }
  }, [opts.length, sel])

  useInput((ch, key) => {
    if (feedbackChoice) {
      if (key.escape) {
        setFeedbackChoice(null)
        setFeedback('')
      }
      return
    }

    if (key.pageUp) {
      setCommandOffset(offset => Math.max(0, offset - CMD_PREVIEW_LINES))
      return
    }

    if (key.pageDown) {
      setCommandOffset(offset => {
        const next = Math.min(maxCommandOffset, offset + CMD_PREVIEW_LINES)
        setReviewedCommandLines(reviewed =>
          Math.max(reviewed, Math.min(rawLines.length, next + CMD_PREVIEW_LINES))
        )
        return next
      })
      return
    }

    const action = approvalAction(ch, key, sel, opts)

    if (action.kind === 'choose') {
      if (!approvalChoiceIsAvailable(action.choice, reviewedCommandLines, rawLines.length)) {
        return
      }
      const selected = options.find(option => option.id === action.choice)
      if (selected?.requiresFeedback) {
        setFeedbackChoice(selected)
        return
      }
      onChoice(action.choice)
    } else if (action.kind === 'move') {
      setSel(s => s + action.delta)
    }
  })

  const submitFeedback = (value: string) => {
    const text = value.trim()
    if (!feedbackChoice || !text) {
      return
    }
    onChoice(feedbackChoice.id, text)
  }

  if (feedbackChoice) {
    return (
      <Box borderColor={t.color.warn} borderStyle="double" flexDirection="column" paddingX={1}>
        <Text bold color={t.color.warn}>
          approval feedback · {req.description}
        </Text>

        <Box>
          <Text color={t.color.label}>{'> '}</Text>
          <TextInput columns={Math.max(20, cols - 6)} onChange={setFeedback} onSubmit={submitFeedback} value={feedback} />
        </Box>

        <Text color={t.color.muted}>Enter send · Esc back · Ctrl+C deny without feedback</Text>
      </Box>
    )
  }

  return (
    <Box borderColor={t.color.warn} borderStyle="double" flexDirection="column" paddingX={1}>
      <Text bold color={t.color.warn}>
        ⚠ approval required · {req.description}
      </Text>
      {req.queueDepth ? <Text color={t.color.muted}>{req.queueDepth} more approval request{req.queueDepth === 1 ? '' : 's'} queued</Text> : null}

      <Box flexDirection="column" paddingLeft={1}>
        {shown.map((line, i) => (
          <Text color={t.color.text} key={i} wrap="truncate-end">
            {line || ' '}
          </Text>
        ))}

        {rawLines.length > CMD_PREVIEW_LINES ? (
          <Text color={t.color.muted}>
            command lines {commandOffset + 1}-{Math.min(rawLines.length, commandOffset + shown.length)} of {rawLines.length}
            {' · '}PgUp/PgDn review
          </Text>
        ) : null}
      </Box>

      {reviewedCommandLines < rawLines.length ? (
        <Text color={t.color.warn}>Review every command page before an allow choice is accepted.</Text>
      ) : null}

      <Text />

      {options.map((o, i) => (
        <Text key={o.id}>
          <Text bold={sel === i} color={sel === i ? t.color.warn : t.color.muted} inverse={sel === i}>
            {sel === i ? '▸ ' : '  '}
            {i + 1}. {o.label}
          </Text>
          {o.ruleCount ? <Text color={t.color.muted}> · {o.ruleCount} rule{o.ruleCount === 1 ? '' : 's'}</Text> : null}
        </Text>
      ))}

      <Text color={t.color.muted}>
        ↑/↓ select · Enter confirm · 1-{opts.length} quick pick · Esc/Ctrl+C deny
      </Text>
    </Box>
  )
}

export function ClarifyPrompt({ cols = 80, onAnswer, onCancel, req, t }: ClarifyPromptProps) {
  const [sel, setSel] = useState(0)
  const [custom, setCustom] = useState('')
  const [typing, setTyping] = useState(false)
  const choices = req.choices ?? []

  const heading = (
    <Text bold>
      <Text color={t.color.accent}>ask</Text>
      <Text color={t.color.text}> {req.question}</Text>
    </Text>
  )

  useInput((ch, key) => {
    if (key.escape) {
      typing && choices.length ? setTyping(false) : onCancel()

      return
    }

    if (typing || !choices.length) {
      return
    }

    if (key.upArrow && sel > 0) {
      setSel(s => s - 1)
    }

    if (key.downArrow && sel < choices.length) {
      setSel(s => s + 1)
    }

    if (key.return) {
      sel === choices.length ? setTyping(true) : choices[sel] && onAnswer(choices[sel]!)
    }

    const n = parseInt(ch)

    if (n >= 1 && n <= choices.length) {
      onAnswer(choices[n - 1]!)
    }
  })

  if (typing || !choices.length) {
    return (
      <Box flexDirection="column">
        {heading}

        <Box>
          <Text color={t.color.label}>{'> '}</Text>
          <TextInput columns={Math.max(20, cols - 6)} onChange={setCustom} onSubmit={onAnswer} value={custom} />
        </Box>

        <Text color={t.color.muted}>
          Enter send · Esc {choices.length ? 'back' : 'cancel'} ·{' '}
          {isMac ? 'Cmd+C copy · Cmd+V paste · Ctrl+C cancel' : 'Ctrl+C cancel'}
        </Text>
      </Box>
    )
  }

  return (
    <Box flexDirection="column">
      {heading}

      {[...choices, 'Other (type your answer)'].map((c, i) => (
        <Text key={i}>
          <Text bold={sel === i} color={sel === i ? t.color.label : t.color.muted} inverse={sel === i}>
            {sel === i ? '▸ ' : '  '}
            {i + 1}. {c}
          </Text>
        </Text>
      ))}

      <Text color={t.color.muted}>↑/↓ select · Enter confirm · 1-{choices.length} quick pick · Esc/Ctrl+C cancel</Text>
    </Box>
  )
}

export function ConfirmPrompt({ onCancel, onConfirm, req, t }: ConfirmPromptProps) {
  const [sel, setSel] = useState(0)

  useInput((ch, key) => {
    const lower = ch.toLowerCase()

    if (key.escape || (key.ctrl && lower === 'c') || lower === 'n') {
      return onCancel()
    }

    if (lower === 'y') {
      return onConfirm()
    }

    if (key.upArrow) {
      setSel(0)
    }

    if (key.downArrow) {
      setSel(1)
    }

    if (key.return) {
      sel === 0 ? onCancel() : onConfirm()
    }
  })

  const accent = req.danger ? t.color.error : t.color.warn

  const rows = [
    { color: t.color.text, label: req.cancelLabel ?? 'No' },
    { color: req.danger ? t.color.error : t.color.text, label: req.confirmLabel ?? 'Yes' }
  ]

  return (
    <Box borderColor={accent} borderStyle="double" flexDirection="column" paddingX={1}>
      <Text bold color={accent}>
        {req.danger ? '⚠' : '?'} {req.title}
      </Text>

      {req.detail ? (
        <Box paddingLeft={1}>
          <Text color={t.color.text} wrap="truncate-end">
            {req.detail}
          </Text>
        </Box>
      ) : null}

      <Text />

      {rows.map((row, i) => (
        <Text key={row.label}>
          <Text color={sel === i ? accent : t.color.muted}>{sel === i ? '▸ ' : '  '}</Text>
          <Text color={sel === i ? row.color : t.color.muted}>{row.label}</Text>
        </Text>
      ))}

      <Text color={t.color.muted}>↑/↓ select · Enter confirm · Y/N quick · Esc cancel</Text>
    </Box>
  )
}

interface ApprovalPromptProps {
  cols?: number
  onChoice: (s: string, feedback?: string) => void
  req: ApprovalReq
  t: Theme
}

interface ClarifyPromptProps {
  cols?: number
  onAnswer: (s: string) => void
  onCancel: () => void
  req: ClarifyReq
  t: Theme
}

interface ConfirmPromptProps {
  onCancel: () => void
  onConfirm: () => void
  req: ConfirmReq
  t: Theme
}
