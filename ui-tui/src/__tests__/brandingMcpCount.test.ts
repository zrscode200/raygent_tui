import { PassThrough } from 'stream'

import { renderSync } from '@raygent/ink'
import React from 'react'
import { describe, expect, it } from 'vitest'

import {
  presetCapabilityLines,
  presetDisplayName,
  presetToolFallbackLines,
  SessionPanel,
  workspaceCapabilityLines,
  workspaceProfileLines
} from '../components/branding.js'
import { DEFAULT_THEME } from '../theme.js'
import type { McpServerStatus, SessionInfo } from '../types.js'

// Invariant under test: the TUI banner's MCP headline counts *connected*
// servers, never configured-but-disabled ones. This mirrors the classic CLI
// banner (`mcp_connected = sum(1 for s in mcp_status if s["connected"])` in
// raygent_cli/banner.py) and the "connected" label on the MCP collapse toggle.
//
// Regression: branding.tsx used the raw `info.mcp_servers.length`, so a
// disabled `linear` server alongside a connected `nous-support` server made
// the TUI report "2 MCP" while the classic CLI correctly reported "1 MCP".

const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

const makeStreams = (columns = 100) => {
  const stdout = new PassThrough()
  const stdin = new PassThrough()
  const stderr = new PassThrough()

  Object.assign(stdout, { columns, isTTY: false, rows: 40 })
  Object.assign(stdin, { isTTY: false })
  Object.assign(stderr, { isTTY: false })

  let captured = ''
  stdout.on('data', chunk => {
    captured += chunk.toString()
  })

  return { capture: () => captured, stderr, stdin, stdout }
}

const mcp = (over: Partial<McpServerStatus> & Pick<McpServerStatus, 'name'>): McpServerStatus => ({
  connected: false,
  tools: 0,
  transport: 'http',
  ...over
})

const baseInfo = (mcp_servers: McpServerStatus[]): SessionInfo => ({
  mcp_servers,
  model: 'test-model',
  skills: { core: ['a', 'b'] },
  tools: { file: ['read_file', 'write_file'] }
})

async function renderFooter(info: SessionInfo): Promise<string> {
  const streams = makeStreams()

  const instance = renderSync(React.createElement(SessionPanel, { info, sid: 'test', t: DEFAULT_THEME }), {
    patchConsole: false,
    stderr: streams.stderr as NodeJS.WriteStream,
    stdin: streams.stdin as NodeJS.ReadStream,
    stdout: streams.stdout as NodeJS.WriteStream
  })

  try {
    await delay(20)

    // Strip ANSI so we can assert on the rendered text content.
    // eslint-disable-next-line no-control-regex
    return streams.capture().replace(/\u001b\[[0-9;]*m/g, '')
  } finally {
    instance.unmount()
    instance.cleanup()
  }
}

describe('branding MCP headline count', () => {
  it('counts only connected servers, not configured-but-disabled ones', async () => {
    const frame = await renderFooter(
      baseInfo([
        mcp({ connected: true, name: 'nous-support', status: 'connected', tools: 6 }),
        mcp({ connected: false, disabled: true, name: 'linear', status: 'disabled' })
      ])
    )

    // One connected server → "1 MCP", never "2 MCP".
    expect(frame).toContain('1 MCP')
    expect(frame).not.toContain('2 MCP')
  })

  it('drops the MCP segment entirely when no server is connected', async () => {
    const frame = await renderFooter(
      baseInfo([mcp({ connected: false, disabled: true, name: 'linear', status: 'disabled' })])
    )

    // Matches the classic CLI, which only appends "· N MCP" when N > 0.
    expect(frame).not.toContain('MCP servers')
    expect(frame).not.toMatch(/\d MCP\b/)
  })

  it('counts every connected server when several are connected', async () => {
    const frame = await renderFooter(
      baseInfo([
        mcp({ connected: true, name: 'alpha', status: 'connected' }),
        mcp({ connected: true, name: 'beta', status: 'connected' }),
        mcp({ connected: false, disabled: true, name: 'gamma', status: 'disabled' })
      ])
    )

    expect(frame).toContain('2 MCP')
    expect(frame).not.toContain('3 MCP')
  })
})

describe('branding Raygent preset summary', () => {
  it('summarizes durable session capability truth in the intro panel', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'none',
        preset: 'durable_session',
        preset_capabilities: ['transcripts', 'artifacts', 'compaction', 'session_index'],
        preset_overlays: ['task_output'],
        tools: 'none'
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetDisplayName(info.runtime_profile.preset)).toBe('Durable session')
    expect(presetCapabilityLines(info)).toContain('active: no tools · no project context')
    expect(presetCapabilityLines(info)).toContain('capabilities: transcripts · artifacts · compaction · session index')
    expect(frame).toContain('Raygent Preset')
    expect(frame).toContain('Durable session')
    expect(frame).toContain('capabilities: transcripts')
    expect(frame).toContain('file: read_file')
    expect(frame).not.toContain('concrete tool inventory is not exposed yet')
  })

  it('summarizes developer read-only floor distinctly from no tools', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'developer',
        preset_capabilities: ['readonly_tools', 'project_context', 'transcripts'],
        tools: 'readonly'
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetCapabilityLines(info)).toContain('active: read-only tools · project context')
    expect(frame).toContain('Developer')
    expect(frame).toContain('active: read-only tools')
  })

  it('does not expose raw developer acknowledgement field names', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        preset: 'developer',
        preset_options: {
          acknowledgements: {
            agents: true,
            filesystem_mutation: true,
            mcp: true,
            shell: true,
            worktree: true
          }
        }
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetCapabilityLines(info)).toContain(
      'safety: explicit acknowledgements supplied'
    )
    expect(frame).toContain('Developer')
    expect(frame).toContain('safety: explicit acknowledgements supplied')
    expect(frame).not.toContain('filesystem_mutation')
    expect(frame).not.toContain('allow_full_developer')
  })

  it('shows no-tool preset truth when concrete tool inventory is empty', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'none',
        preset: 'chat',
        preset_capabilities: ['transcripts'],
        tools: 'none'
      },
      tools: {}
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetToolFallbackLines(info)).toContain('preset: no tools enabled')
    expect(frame).toContain('Chat')
    expect(frame).toContain('preset: no tools enabled')
    expect(frame).toContain('context: no project context')
    expect(frame).toContain('0 tools')
    expect(frame).not.toContain('concrete tool inventory is not exposed yet')
  })

  it('shows preset tool profile when concrete tool inventory is pending', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'developer',
        preset_capabilities: ['project_tools', 'transcripts', 'artifacts'],
        preset_options: {
          acknowledgements: {
            agents: true,
            filesystem_mutation: true,
            mcp: true,
            shell: true,
            worktree: true
          }
        },
        tools: 'project'
      },
      tools: {}
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetToolFallbackLines(info)).toContain('preset tool profile: project tools')
    expect(frame).toContain('Developer')
    expect(frame).toContain('preset tool profile: project tools')
    expect(frame).toContain('effective tool inventory pending')
    expect(frame).toContain('tools pending')
    expect(frame).toContain('capabilities: project tools')
    expect(frame).not.toContain('allow_shell')
    expect(frame).not.toContain('0 tools')
  })

  it('shows the authoritative runtime count when displayed names are bounded', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'developer',
        preset_capabilities: ['project_tools', 'transcripts', 'artifacts'],
        tools: 'project'
      },
      tool_inventory: {
        available: true,
        count: 85,
        names: ['Read', 'Glob', 'Grep', 'ToolSearch'],
        source: 'raygent_event',
        truncated: true
      },
      tools: {
        runtime: ['Read', 'Glob', 'Grep', 'ToolSearch']
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(frame).toContain('runtime:')
    expect(frame).toContain('Read')
    expect(frame).toContain('85 tools')
    expect(frame).not.toContain('4 tools')
    expect(frame).not.toContain('effective tool inventory pending')
  })

  it('shows fallback-catalog warnings in active tool chrome', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'developer',
        preset_capabilities: ['project_tools'],
        tools: 'project'
      },
      tool_inventory: {
        available: true,
        count: 1,
        names: ['Read'],
        source: 'raygent_event',
        warning: "Raygent's tool catalog provider failed; showing the fallback catalog used for this turn."
      },
      tools: { runtime: ['Read'] }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(frame).toContain('warning:')
    expect(frame).toContain('fallback catalog used for this turn')

    const noRowsFrame = await renderFooter({ ...info, tools: {} })

    expect(noRowsFrame).toContain('warning:')
    expect(noRowsFrame).toContain('fallback catalog used for this turn')
  })

  it('renders a readable fallback for future preset ids', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'personal_writer',
        preset_capabilities: ['project_tools', 'drafting'],
        tools: 'project'
      },
      tools: {}
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(presetDisplayName(info.runtime_profile.preset)).toBe('Personal Writer')
    expect(frame).toContain('Personal Writer')
    expect(frame).toContain('preset tool profile: project tools')
    expect(frame).toContain('capabilities: project tools · drafting')
  })
})

describe('branding workspace profile summary', () => {
  it('renders safe workspace profile facts in the intro panel', async () => {
    const info = {
      ...baseInfo([]),
      workspace_profile: {
        config_present: true,
        instruction_files: ['AGENTS.md', '.claude/rules'],
        name: 'Clean Space',
        session_defaults: {
          model: 'deepseek-v4-pro',
          preset: 'chat',
          provider_profile: 'deepseek'
        },
        valid: true
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(workspaceProfileLines(info)).toContain('config: detected')
    expect(workspaceProfileLines(info)).toContain('profile: Clean Space')
    expect(workspaceProfileLines(info)).toContain('instructions: AGENTS.md · .claude/rules')
    expect(workspaceProfileLines(info)).toContain('defaults: provider deepseek · model deepseek-v4-pro · preset Chat')
    expect(workspaceProfileLines(info).join('\n')).not.toContain('/Users/')
    expect(frame).toContain('Workspace Profile')
    expect(frame).toContain('Clean Space')
    expect(frame).toContain('provider deepseek')
  })

  it('keeps the no-profile intro clean when nothing was detected', async () => {
    const info = {
      ...baseInfo([]),
      workspace_profile: {
        config_present: false,
        instruction_files: [],
        valid: true
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(workspaceProfileLines(info)).toEqual([])
    expect(frame).not.toContain('Workspace Profile')
  })

  it('renders invalid profile diagnostics without secret text', async () => {
    const info = {
      ...baseInfo([]),
      workspace_profile: {
        config_present: true,
        errors: ['session.api_key looks like a secret value'],
        instruction_files: [],
        session_defaults: {
          model: 'demo-model'
        },
        valid: false
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)

    expect(workspaceProfileLines(info)).toContain('status: invalid')
    expect(workspaceProfileLines(info)).toContain('error: session.api_key looks like a secret value')
    expect(frame).toContain('Workspace Profile')
    expect(frame).toContain('status: invalid')
    expect(frame).not.toContain('sk-')
  })
})

describe('branding workspace capability summary', () => {
  it('renders workspace skill and no-tool agent facts without raw paths', async () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'none',
        tools: 'none'
      },
      workspace_capabilities: {
        agents: {
          directories: ['.raygent/agents'],
          enabled: true,
          items: [
            {
              agent_type: 'reviewer',
              context_policy: 'minimal',
              description: 'Review changes',
              relpath: '.raygent/agents/reviewer.toml',
              system_prompt_present: true,
              tools: ['Read']
            }
          ]
        },
        skills: {
          directories: ['.raygent/skills'],
          enabled: true,
          items: [
            {
              description: 'Brief notes',
              name: 'brief',
              relpath: '.raygent/skills/brief/SKILL.md',
              user_invocable: true,
              model_invocable: true
            },
            {
              description: 'Deploy',
              disabled_reason: 'content looks like a secret value',
              name: 'deploy',
              relpath: '.raygent/skills/deploy/SKILL.md'
            }
          ]
        },
        valid: true,
        warnings: ['duplicate skill command alias: review']
      }
    } satisfies SessionInfo

    const frame = await renderFooter(info)
    const lines = workspaceCapabilityLines(info)

    expect(lines).toContain('skills: 1 skill command · 1 disabled')
    expect(lines).toContain('runtime: slash commands only in this session')
    expect(lines).toContain('agents: 1 agent · runtime unavailable in this session')
    expect(lines).toContain('agent runtime: no tools in this session')
    expect(lines.join('\n')).not.toContain('/Users/')
    expect(frame).toContain('Workspace Capabilities')
    expect(frame).toContain('skills: 1 skill command')
    expect(frame).toContain('agents: 1 agent')
    expect(frame).not.toContain('Private agent prompt')
  })

  it('marks workspace Agent runtime eligibility only for tool-capable sessions', () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        tools: 'project'
      },
      workspace_capabilities: {
        agents: {
          enabled: true,
          items: [
            {
              agent_type: 'reviewer',
              context_policy: 'minimal',
              description: 'Review changes',
              relpath: '.raygent/agents/reviewer.toml',
              system_prompt_present: true,
              tools: ['Read']
            }
          ]
        },
        valid: true
      }
    } satisfies SessionInfo

    expect(workspaceCapabilityLines(info)).toContain('agents: 1 agent · runtime capable')
    expect(workspaceCapabilityLines(info)).toContain('agent runtime: Agent tool eligible for this session')
  })

  it('marks workspace Skill tool eligibility only for tool-capable sessions', () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        tools: 'project'
      },
      workspace_capabilities: {
        skills: {
          enabled: true,
          items: [
            {
              context: 'project',
              description: 'Brief notes',
              name: 'brief',
              relpath: '.raygent/skills/brief/SKILL.md',
              user_invocable: true,
              model_invocable: true
            }
          ]
        },
        valid: true
      }
    } satisfies SessionInfo

    expect(workspaceCapabilityLines(info)).toContain('runtime: Skill tool eligible for this session')
  })

  it('uses full-agent capability facts for workspace Skill tool eligibility', () => {
    const info = {
      ...baseInfo([]),
      runtime_profile: {
        context: 'project',
        preset: 'full_agent',
        preset_capabilities: ['project_tools', 'file_mutation_policy'],
        tools: 'none'
      },
      workspace_capabilities: {
        skills: {
          enabled: true,
          items: [
            {
              context: 'project',
              description: 'Brief notes',
              name: 'brief',
              relpath: '.raygent/skills/brief/SKILL.md',
              user_invocable: true,
              model_invocable: true
            }
          ]
        },
        valid: true
      }
    } satisfies SessionInfo

    expect(workspaceCapabilityLines(info)).toContain('runtime: Skill tool eligible for this session')
  })

  it('keeps disabled capability diagnostics bounded and visible', () => {
    const info = {
      ...baseInfo([]),
      workspace_capabilities: {
        agents: {
          enabled: true,
          items: [
            {
              agent_type: 'writer',
              description: 'Write files',
              disabled_reason: 'unsupported tool requested: Edit',
              relpath: '.raygent/agents/writer.toml',
              tools: ['Edit']
            }
          ]
        },
        errors: ['skills.directories[0] must stay inside the workspace'],
        skills: {
          enabled: true,
          items: []
        },
        valid: false
      }
    } satisfies SessionInfo

    expect(workspaceCapabilityLines(info)).toEqual([
      'status: invalid',
      'skills: enabled · none loaded',
      'agents: enabled · none loaded · 1 disabled',
      'error: skills.directories[0] must stay inside the workspace'
    ])
  })
})
