import { beforeEach, describe, expect, it } from 'vitest'

import { clearSpawnHistory, getSpawnHistory, pushDiskSnapshot, pushSnapshot } from '../app/spawnHistoryStore.js'
import type { SubagentProgress } from '../types.js'

const subagent = (id: string): SubagentProgress => ({
  depth: 1,
  goal: id,
  id,
  index: 0,
  notes: [],
  parentId: null,
  status: 'completed',
  taskCount: 1,
  thinking: [],
  toolCount: 0,
  tools: []
})

describe('spawnHistoryStore status normalization', () => {
  beforeEach(() => {
    clearSpawnHistory()
  })

  it('keeps timeout/error statuses from disk snapshots', () => {
    pushDiskSnapshot(
      {
        finished_at: 1_700_000_001,
        label: 'status test',
        session_id: 'sess-1',
        started_at: 1_700_000_000,
        subagents: [
          { goal: 'timeout child', id: 'sa-timeout', index: 0, status: 'timeout' },
          { goal: 'error child', id: 'sa-error', index: 1, status: 'error' }
        ]
      },
      'st1_1700000001000_0123456789abcdef',
      'sess-1'
    )

    const statuses = getSpawnHistory()[0]?.subagents.map(s => s.status)

    expect(statuses).toEqual(['timeout', 'error'])
  })

  it('falls back unknown disk statuses to completed', () => {
    pushDiskSnapshot(
      {
        finished_at: 1_700_000_011,
        label: 'unknown status test',
        session_id: 'sess-2',
        started_at: 1_700_000_010,
        subagents: [{ goal: 'mystery child', id: 'sa-unknown', index: 0, status: 'mystery_status' }]
      },
      'st1_1700000011000_fedcba9876543210',
      'sess-2'
    )

    const status = getSpawnHistory()[0]?.subagents[0]?.status

    expect(status).toBe('completed')
  })

  it('partitions history and keeps ten snapshots per session', () => {
    for (let index = 0; index < 12; index++) {
      pushSnapshot([subagent(`a-${index}`)], { sessionId: 'session-a' })
    }
    for (let index = 0; index < 3; index++) {
      pushSnapshot([subagent(`b-${index}`)], { sessionId: 'session-b' })
    }

    expect(getSpawnHistory('session-a')).toHaveLength(10)
    expect(getSpawnHistory('session-b')).toHaveLength(3)
    expect(getSpawnHistory('session-a').every(item => item.sessionId === 'session-a')).toBe(true)
  })

  it('rejects disk snapshots from another session and preserves agent type', () => {
    const response = {
      session_id: 'session-a',
      subagents: [
        {
          agent_type: 'reviewer',
          goal: 'Review',
          id: 'reviewer-1',
          index: 0,
          status: 'completed'
        }
      ]
    }

    const token = 'st1_1700000021000_0011223344556677'
    expect(pushDiskSnapshot(response, token, 'session-b')).toBe(false)
    expect(getSpawnHistory('session-b')).toEqual([])
    expect(pushDiskSnapshot(response, token, 'session-a')).toBe(true)
    expect(getSpawnHistory('session-a')[0]?.subagents[0]?.agentType).toBe('reviewer')
    expect(getSpawnHistory('session-a')[0]?.token).toBe(token)
  })
})
