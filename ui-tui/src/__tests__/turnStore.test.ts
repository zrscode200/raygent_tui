import { beforeEach, describe, expect, it } from 'vitest'

import {
  getTurnState,
  mergeDelegationActiveRows,
  patchTurnState,
  resetTurnState
} from '../app/turnStore.js'

describe('turnStore live progress helpers', () => {
  beforeEach(() => resetTurnState())

  it('hydrates live delegation status rows into subagent state', () => {
    mergeDelegationActiveRows({
      active: [
        {
          agent_type: 'reviewer',
          depth: 2,
          goal: 'Review changes',
          model: 'demo-model',
          parent_id: 'parent',
          started_at: 12.5,
          status: 'queued',
          subagent_id: 'agent-one',
          tool_count: 3,
          toolsets: ['Read', 'Grep']
        }
      ]
    })

    expect(getTurnState().subagents).toMatchObject([
      {
        agentType: 'reviewer',
        depth: 2,
        goal: 'Review changes',
        id: 'agent-one',
        index: 0,
        model: 'demo-model',
        parentId: 'parent',
        startedAt: 12_500,
        status: 'queued',
        taskCount: 1,
        toolCount: 3,
        toolsets: ['Read', 'Grep']
      }
    ])
  })

  it('does not resurrect terminal subagents when status refreshes', () => {
    patchTurnState({
      subagents: [
        {
          depth: 1,
          goal: 'Done',
          id: 'agent-one',
          index: 0,
          notes: [],
          parentId: null,
          status: 'completed',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        }
      ]
    })

    mergeDelegationActiveRows({
      active: [
        {
          goal: 'Still running',
          status: 'running',
          subagent_id: 'agent-one'
        }
      ]
    })

    expect(getTurnState().subagents[0]).toMatchObject({
      goal: 'Still running',
      id: 'agent-one',
      status: 'completed'
    })
  })

  it('clears nonterminal delegation rows when durable status returns empty', () => {
    patchTurnState({
      subagents: [
        {
          depth: 1,
          goal: 'Running',
          id: 'agent-running',
          index: 0,
          notes: [],
          parentId: null,
          status: 'running',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        },
        {
          depth: 1,
          goal: 'Interrupted',
          id: 'agent-interrupted',
          index: 1,
          notes: [],
          parentId: null,
          status: 'interrupted',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        }
      ]
    })

    mergeDelegationActiveRows({ active: [], durable: true })

    expect(getTurnState().subagents).toHaveLength(1)
    expect(getTurnState().subagents[0]).toMatchObject({
      id: 'agent-interrupted',
      status: 'interrupted'
    })
  })

  it('removes absent nonterminal rows from a non-empty authoritative response', () => {
    patchTurnState({
      subagents: [
        {
          depth: 1,
          goal: 'Stale running row',
          id: 'agent-stale',
          index: 0,
          notes: [],
          parentId: null,
          status: 'running',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        },
        {
          depth: 1,
          goal: 'Current running row',
          id: 'agent-current',
          index: 1,
          notes: [],
          parentId: null,
          status: 'running',
          taskCount: 1,
          thinking: [],
          toolCount: 0,
          tools: []
        }
      ]
    })

    mergeDelegationActiveRows({
      active: [
        {
          agent_type: 'writer',
          goal: 'Current running row',
          status: 'running',
          subagent_id: 'agent-current'
        }
      ]
    })

    expect(getTurnState().subagents).toMatchObject([
      {
        agentType: 'writer',
        id: 'agent-current',
        status: 'running'
      }
    ])
  })
})
