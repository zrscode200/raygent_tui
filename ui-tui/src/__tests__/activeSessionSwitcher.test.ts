import { describe, expect, it } from 'vitest'

import {
  activeSessionCountLabel,
  canTypeOrchestratorPrompt,
  catalogHistory,
  catalogReadOnlyHintSegments,
  catalogRecoveryUnavailableMessage,
  catalogRowContextHintSegments,
  catalogRowContextHintSegmentsFor,
  catalogRowIsReadOnly,
  catalogRuntimeLabel,
  catalogStatusLabel,
  catalogStatusText,
  catalogTitleText,
  catalogUnavailableHintSegments,
  clampOrchestratorSelection,
  closeFallbackAfterClose,
  currentSessionSelectionIndex,
  draftModelArgFromPickerValue,
  draftModelDisplayLabel,
  draftRuntimeProfileDisplayLabel,
  draftTitleFromPrompt,
  fixedSessionColumnStyle,
  isNewSessionRow,
  newSessionMarkerColor,
  newSessionRowIndex,
  orchestratorContextHint,
  orchestratorContextHintSegments,
  orchestratorGlobalHotkeyHint,
  orchestratorGlobalHotkeyHintSegments,
  orchestratorHintSegmentColor,
  orchestratorRowClickAction,
  orchestratorVisibleRowIndexes,
  relativeSessionAge,
  selectedSessionRowStyle,
  sessionIndexBranchLabel,
  sessionRuntimeFactLabel,
  sessionRowKindAt,
  sessionsCountLabel
} from '../components/activeSessionSwitcher.js'
import type { SessionActiveItem } from '../gatewayTypes.js'
import type { SessionListItem } from '../gatewayTypes.js'
import { DEFAULT_THEME } from '../theme.js'

describe('session orchestrator helpers', () => {
  it('labels live sessions compactly for tight overlays', () => {
    expect(activeSessionCountLabel(0)).toBe('0 live sessions')
    expect(activeSessionCountLabel(1)).toBe('1 live session')
    expect(activeSessionCountLabel(3)).toBe('3 live sessions')
    expect(activeSessionCountLabel(1)).not.toContain('in this TUI')
  })

  it('keeps session orchestrator hotkey hints short and contextual', () => {
    expect(orchestratorContextHint(false)).toBe('Session row: Enter switch · Ctrl+D close')
    expect(orchestratorContextHint(true)).toBe('New row: Tab model · type prompt optional · Enter start')
    expect(orchestratorGlobalHotkeyHint).toBe('↑↓ move · Ctrl+N new · Ctrl+F search · Ctrl+R refresh · Esc close')
    expect(orchestratorGlobalHotkeyHint.length).toBeLessThanOrEqual(72)
  })

  it('assigns themed colors consistently to orchestrator labels and hotkeys', () => {
    expect(orchestratorContextHintSegments(false)).toEqual([
      { role: 'label', text: 'Session row:' },
      { role: 'text', text: ' ' },
      { role: 'hotkey', text: 'Enter' },
      { role: 'text', text: ' switch · ' },
      { role: 'hotkey', text: 'Ctrl+D' },
      { role: 'text', text: ' close' }
    ])
    expect(orchestratorContextHintSegments(true)).toEqual([
      { role: 'label', text: 'New row:' },
      { role: 'text', text: ' ' },
      { role: 'hotkey', text: 'Tab' },
      { role: 'text', text: ' model · type prompt optional · ' },
      { role: 'hotkey', text: 'Enter' },
      { role: 'text', text: ' start' }
    ])
    expect(orchestratorGlobalHotkeyHintSegments.filter(s => s.role === 'hotkey').map(s => s.text)).toEqual([
      '↑↓',
      'Ctrl+N',
      'Ctrl+F',
      'Ctrl+R',
      'Esc'
    ])
    expect(orchestratorHintSegmentColor(DEFAULT_THEME, 'hotkey')).toBe(DEFAULT_THEME.color.accent)
    expect(orchestratorHintSegmentColor(DEFAULT_THEME, 'label')).toBe(DEFAULT_THEME.color.label)
    expect(orchestratorHintSegmentColor(DEFAULT_THEME, 'text')).toBe(DEFAULT_THEME.color.muted)
    expect(newSessionMarkerColor(DEFAULT_THEME, false)).toBe(DEFAULT_THEME.color.label)
    expect(newSessionMarkerColor(DEFAULT_THEME, true)).toBe(DEFAULT_THEME.color.text)
  })

  it('uses a readable selected row style instead of accent-on-accent inverse text', () => {
    const style = selectedSessionRowStyle(DEFAULT_THEME)

    expect(style.backgroundColor).toBe(DEFAULT_THEME.color.selectionBg)
    expect(style.color).toBe(DEFAULT_THEME.color.text)
    expect(style.backgroundColor).not.toBe(DEFAULT_THEME.color.accent)
    expect(style.color).not.toBe(DEFAULT_THEME.color.accent)
  })

  it('turns model picker values into session-scoped draft model args', () => {
    expect(draftModelArgFromPickerValue('kimi-k2.6 --provider ollama-cloud --tui-session')).toBe(
      'kimi-k2.6 --provider ollama-cloud'
    )
    expect(draftModelArgFromPickerValue('openai/gpt-5.5 --provider openai-codex --global')).toBe(
      'openai/gpt-5.5 --provider openai-codex'
    )
    expect(
      draftModelArgFromPickerValue(
        'deepseek-v4-flash --provider deepseek --preset durable_session --overlay task_output --tui-session'
      )
    ).toBe('deepseek-v4-flash --provider deepseek --preset durable_session --overlay task_output')
  })

  it('highlights the current live session when the picker opens', () => {
    const sessions = [
      { id: 'first', status: 'idle' },
      { id: 'second', status: 'working', current: true },
      { id: 'third', status: 'idle' }
    ] satisfies SessionActiveItem[]

    expect(currentSessionSelectionIndex(sessions, 'second')).toBe(1)
    expect(
      currentSessionSelectionIndex([{ id: 'first', status: 'idle' }, { id: 'third', status: 'idle' }], 'third')
    ).toBe(1)
    expect(currentSessionSelectionIndex(sessions, 'missing')).toBe(1)
    expect(currentSessionSelectionIndex([], 'missing')).toBe(0)
  })

  it('adds a selectable New row after the live sessions and gates prompt typing to it', () => {
    expect(newSessionRowIndex(0)).toBe(0)
    expect(newSessionRowIndex(3)).toBe(3)
    expect(clampOrchestratorSelection(-5, 2)).toBe(0)
    expect(clampOrchestratorSelection(99, 2)).toBe(2)
    expect(isNewSessionRow(0, 0)).toBe(true)
    expect(isNewSessionRow(1, 2)).toBe(false)
    expect(isNewSessionRow(2, 2)).toBe(true)
    expect(canTypeOrchestratorPrompt(1, 2)).toBe(false)
    expect(canTypeOrchestratorPrompt(2, 2)).toBe(true)
    expect(orchestratorVisibleRowIndexes(3, 3, 12)).toEqual([0, 1, 2, 3])
    expect(orchestratorVisibleRowIndexes(13, 13, 12)).toContain(13)
  })

  it('selects a safe fallback after closing the current live session', () => {
    const remaining = [
      { id: 'next', status: 'idle' },
      { id: 'other', status: 'working' }
    ] satisfies SessionActiveItem[]

    expect(closeFallbackAfterClose('other', 'current', remaining)).toEqual({ action: 'stay' })
    expect(closeFallbackAfterClose('current', 'current', remaining)).toEqual({ action: 'activate', sessionId: 'next' })
    expect(closeFallbackAfterClose('current', 'current', [])).toEqual({ action: 'new' })
  })

  it('shows clean draft model labels without picker flags or provider params', () => {
    expect(draftModelDisplayLabel('kimi-k2.6 --provider ollama-cloud --tui-session')).toBe('kimi-k2.6')
    expect(draftModelDisplayLabel('openai/gpt-5.5 --provider openai-codex --global')).toBe('gpt-5.5')
    expect(draftModelDisplayLabel('deepseek-v4-flash --provider deepseek --preset durable_session')).toBe(
      'deepseek-v4-flash'
    )
    expect(
      draftModelDisplayLabel(
        [
          'deepseek-v4-flash',
          '--provider deepseek',
          '--preset full_agent',
          '--ack full_agent,filesystem_mutation,shell,agents,mcp,worktree',
          '--memory-dir .raygent/memory'
        ].join(' ')
      )
    ).toBe('deepseek-v4-flash')
    expect(draftModelDisplayLabel('')).toBe('current/default')
    expect(draftRuntimeProfileDisplayLabel('--preset durable_session --overlay task_output')).toBe(
      'preset durable session'
    )
    expect(
      draftRuntimeProfileDisplayLabel('--tools project --context project --permission-mode plan --enable-bash')
    ).toBe('tools project · ctx project · perm plan · bash')
  })

  it('maps row clicks to existing-session activation or New-row focus', () => {
    const sessions = [
      { id: 'a', status: 'idle' },
      { id: 'b', status: 'idle' }
    ] satisfies SessionActiveItem[]

    expect(orchestratorRowClickAction(1, sessions)).toEqual({ action: 'activate', sessionId: 'b' })
    expect(orchestratorRowClickAction(2, sessions)).toEqual({ action: 'select-new' })
    expect(orchestratorRowClickAction(99, sessions)).toEqual({ action: 'select-new' })
  })

  it('keeps fixed table columns from shrinking into adjacent columns', () => {
    expect(fixedSessionColumnStyle().flexShrink).toBe(0)
  })

  it('builds a compact title from the orchestrator prompt', () => {
    expect(draftTitleFromPrompt('  Build the websocket orchestrator panel and make it robust.  ', 24)).toBe(
      'Build the websocket orc…'
    )
  })
})

describe('unified Sessions overlay helpers', () => {
  it('orders rows as [new][live…][history…]', () => {
    // 2 live sessions, any number of history rows after them.
    expect(sessionRowKindAt(0, 2)).toBe('new')
    expect(sessionRowKindAt(1, 2)).toBe('live')
    expect(sessionRowKindAt(2, 2)).toBe('live')
    expect(sessionRowKindAt(3, 2)).toBe('history')
    expect(sessionRowKindAt(9, 2)).toBe('history')
    // No live sessions: row 0 is new, everything after is history.
    expect(sessionRowKindAt(0, 0)).toBe('new')
    expect(sessionRowKindAt(1, 0)).toBe('history')
  })

  it('drops already-live sessions from the catalog history (dedupe by id and session key)', () => {
    const history = [
      { id: 'a', message_count: 1, preview: '', started_at: 0, title: 'A' },
      { id: 'stored-b', message_count: 2, preview: '', session_key: 'b', started_at: 0, title: 'B' },
      {
        id: 'b:sidechain:agent-one',
        index: { agent_id: 'agent-one', branch_kind: 'sidechain' },
        message_count: 1,
        preview: '',
        recoverable: false,
        session_key: 'b',
        started_at: 0,
        title: 'Sidechain'
      },
      { id: 'c', message_count: 3, preview: '', started_at: 0, title: 'C' }
    ] satisfies SessionListItem[]

    const live = [{ id: 'b', status: 'idle' }] satisfies SessionActiveItem[]

    expect(catalogHistory(history, live).map(h => h.id)).toEqual(['a', 'b:sidechain:agent-one', 'c'])
    expect(catalogHistory(history, []).map(h => h.id)).toEqual(['a', 'stored-b', 'b:sidechain:agent-one', 'c'])
  })

  it('labels live + catalog counts compactly', () => {
    expect(sessionsCountLabel(0, 0)).toBe('0 live · 0 cataloged')
    expect(sessionsCountLabel(2, 7)).toBe('2 live · 7 cataloged')
  })

  it('renders relative session age, blank when unknown', () => {
    const nowSec = Math.floor(Date.now() / 1000)

    expect(relativeSessionAge(nowSec)).toBe('today')
    expect(relativeSessionAge(nowSec - 36 * 3600)).toBe('yesterday')
    expect(relativeSessionAge(nowSec - 3 * 86400)).toBe('3d ago')
    expect(relativeSessionAge(undefined)).toBe('')
    expect(relativeSessionAge(0)).toBe('')
  })

  it('formats catalog rows as recoverable product records, not fake live sessions', () => {
    const nowSec = Math.floor(Date.now() / 1000)
    const row = {
      catalog_backed: true,
      deletable: true,
      id: 'catalog-session',
      last_active: nowSec,
      message_count: 4,
      model: 'deepseek/deepseek-v4-flash',
      preview: 'latest assistant preview',
      provider_profile: 'deepseek',
      recoverable: true,
      runtime_profile: { preset: 'durable_session' },
      source: 'catalog',
      started_at: nowSec - 3600,
      status: 'recovery_staged',
      title: 'Catalog session'
    } satisfies SessionListItem

    expect(catalogStatusLabel(row)).toBe('recovery candidate')
    expect(catalogStatusText(row)).toBe('recovery candidate today')
    expect(catalogRuntimeLabel(row)).toBe('deepseek-v4-flash')
    expect(catalogRowContextHintSegments.map(s => s.text).join('')).toBe('Catalog: Enter recover · d delete')
  })

  it('separates an unavailable catalog row from read-only index lineage', () => {
    const row = {
      catalog_backed: true,
      deletable: true,
      id: 'unavailable-session',
      message_count: 1,
      preview: 'old row',
      recoverable: false,
      recovery_status: 'unsupported_catalog',
      source: 'catalog',
      started_at: 1,
      status: 'recovery_staged',
      title: 'Unavailable session'
    } satisfies SessionListItem

    expect(catalogStatusLabel(row)).toBe('unavailable')
    expect(catalogRowIsReadOnly(row)).toBe(false)
    expect(catalogRecoveryUnavailableMessage(row)).toContain('delete it')
    expect(catalogRowContextHintSegmentsFor(row)).toBe(catalogUnavailableHintSegments)
    expect(catalogUnavailableHintSegments.map(s => s.text).join('')).toBe(
      'Catalog: unavailable · d delete'
    )
  })

  it('falls back to preset, provider, or catalog labels for catalog runtime cells', () => {
    expect(
      catalogRuntimeLabel({
        id: 'preset',
        message_count: 0,
        preview: '',
        runtime_profile: { preset: 'developer' },
        started_at: 1,
        title: 'Preset'
      })
    ).toBe('preset developer')
    expect(
      catalogRuntimeLabel({
        id: 'provider',
        message_count: 0,
        preview: '',
        provider_profile: 'openai',
        started_at: 1,
        title: 'Provider'
      })
    ).toBe('openai')
    expect(
      catalogRuntimeLabel({
        id: 'catalog',
        message_count: 0,
        preview: '',
        source: 'catalog',
        started_at: 1,
        title: 'Catalog'
      })
    ).toBe('catalog')
  })

  it('labels indexed sidechain rows as read-only lineage rows', () => {
    const row = {
      catalog_backed: false,
      deletable: false,
      id: 'parent:sidechain:agent-one',
      index: {
        agent_id: 'agent-one',
        branch_key: 'parent:sidechain:agent-one',
        branch_kind: 'sidechain',
        parent_session_id: 'parent'
      },
      message_count: 1,
      preview: '',
      recoverable: false,
      recovery_status: 'index_only',
      runtime_events: { last_terminal_reason: 'completed' },
      search_match_count: 2,
      session_key: 'parent',
      source: 'index',
      started_at: 1,
      status: 'indexed_sidechain',
      title: 'Sidechain agent-one',
      usage: { total: 1200 }
    } satisfies SessionListItem

    expect(catalogStatusLabel(row)).toBe('sidechain')
    expect(catalogRowIsReadOnly(row)).toBe(true)
    expect(catalogRecoveryUnavailableMessage(row)).toBe('index row is read-only')
    expect(catalogRuntimeLabel(row)).toBe('sidechain agent-one')
    expect(sessionIndexBranchLabel(row)).toBe('sidechain agent-one')
    expect(sessionRuntimeFactLabel(row)).toBe('sidechain agent-one · completed · 1.2k tok · 2 matches')
    expect(catalogTitleText(row)).toBe('Sidechain agent-one · completed · 1.2k tok · 2 matches')
    expect(catalogRowContextHintSegmentsFor(row)).toBe(catalogReadOnlyHintSegments)
  })
})
