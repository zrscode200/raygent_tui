import { beforeEach, describe, expect, it } from 'vitest'

import {
  boundedProviderSetupText,
  promptSessionCreateParamsFromModelArg,
  presetActivityLine,
  providerSessionCreateErrorMessage,
  runtimeProfileActivityLine,
  startPromptLiveSession
} from '../app/useMainApp.js'
import { startFirstPromptSession } from '../app/useSubmission.js'
import { getTurnState, resetTurnState } from '../app/turnStore.js'

describe('startPromptLiveSession', () => {
  beforeEach(() => {
    resetTurnState()
  })

  it('starts a kept-live session with selected model/profile, then dispatches the prompt', async () => {
    const calls: Array<[string, unknown]> = []

    const sid = await startPromptLiveSession({
      dispatchSubmission: prompt => calls.push(['dispatch', prompt]),
      maybeWarn: value => calls.push(['warn', value]),
      modelArg: 'kimi-k2.6 --provider ollama-cloud',
      newLiveSession: async (message, title, createParams) => {
        calls.push(['new', { createParams, message, title }])

        return 'abc123'
      },
      onModelSwitched: (value, result) => calls.push(['model-switched', { result, value }]),
      prompt: '  Build the thing  ',
      rpc: async (method, params) => {
        calls.push(['rpc', { method, params }])

        return { value: 'kimi-k2.6', warning: '' }
      },
      sys: text => calls.push(['sys', text])
    })

    expect(sid).toBe('abc123')
    expect(calls).toEqual([
      [
        'new',
        {
          createParams: { model: 'kimi-k2.6', provider_profile: 'ollama-cloud' },
          message: 'new live session started',
          title: undefined
        }
      ],
      ['sys', 'model → kimi-k2.6'],
      ['warn', { value: 'kimi-k2.6' }],
      ['model-switched', { result: { value: 'kimi-k2.6' }, value: 'kimi-k2.6' }],
      ['dispatch', 'Build the thing']
    ])
    expect(getTurnState().activity).toMatchObject([{ text: 'provider profile: ollama-cloud', tone: 'info' }])
  })

  it('creates a draft-backed first prompt session before sending', async () => {
    const calls: Array<[string, unknown]> = []

    const sid = await startFirstPromptSession({
      createParams: {
        model: 'deepseek-v4-pro',
        preset: 'chat',
        provider_profile: 'deepseek',
        runtime_profile: { context: 'project', tools: 'file' }
      },
      full: 'hello raygent',
      newLiveSession: async (message, title, createParams) => {
        calls.push(['new', { createParams, message, title }])

        return 'sid-draft'
      },
      onStarted: () => calls.push(['clear-draft', true]),
      send: text => calls.push(['send', text]),
      sys: text => calls.push(['sys', text])
    })

    expect(sid).toBe('sid-draft')
    expect(calls).toEqual([
      [
        'new',
        {
          createParams: {
            model: 'deepseek-v4-pro',
            preset: 'chat',
            provider_profile: 'deepseek',
            runtime_profile: { context: 'project', tools: 'file' }
          },
          message: 'new live session started',
          title: undefined
        }
      ],
      ['clear-draft', true],
      ['send', 'hello raygent']
    ])
  })

  it('parses prompt-session model args without session-scope flags', () => {
    expect(promptSessionCreateParamsFromModelArg('deepseek-v4-flash --provider deepseek --tui-session')).toEqual({
      model: 'deepseek-v4-flash',
      provider_profile: 'deepseek'
    })
    expect(promptSessionCreateParamsFromModelArg('gpt-5.5 --provider=openai --global')).toEqual({
      model: 'gpt-5.5',
      provider_profile: 'openai'
    })
    expect(promptSessionCreateParamsFromModelArg()).toEqual({})
  })

  it('parses renewed runtime profile flags for prompt-session create', () => {
    expect(
      promptSessionCreateParamsFromModelArg(
        [
          'deepseek-v4-flash',
          '--provider',
          'deepseek',
          '--tools',
          'project',
          '--context=project',
          '--permission-mode',
          'plan',
          '--enable-bash',
          '--enable-goal-runtime',
          '--goal-runtime-install-on-create'
        ].join(' ')
      )
    ).toEqual({
      model: 'deepseek-v4-flash',
      provider_profile: 'deepseek',
      runtime_profile: {
        context: 'project',
        enable_bash: true,
        enable_goal_runtime: true,
        goal_runtime_install_on_create: true,
        permission_mode: 'plan',
        tools: 'project'
      }
    })
  })

  it('parses Raygent preset flags for prompt-session create', () => {
    const params = promptSessionCreateParamsFromModelArg(
      [
        'deepseek-v4-flash',
        '--provider',
        'deepseek',
        '--preset',
        'developer',
        '--ack',
        'filesystem_mutation,shell,agents,mcp,worktree',
        '--overlay',
        'task_output,session_index'
      ].join(' ')
    )

    expect(params).toEqual({
      model: 'deepseek-v4-flash',
      overlays: ['task_output', 'session_index'],
      preset: 'developer',
      preset_options: {
        acknowledgements: {
          agents: true,
          filesystem_mutation: true,
          mcp: true,
          shell: true,
          worktree: true
        }
      },
      provider_profile: 'deepseek'
    })
    expect(presetActivityLine({ preset: 'developer' })).toBe('developer · read-only floor')
    expect(presetActivityLine(params)).toBe('developer · explicit authority acknowledgements')
  })

  it('carries an exact current-session MCP trust digest', () => {
    const digest = 'a'.repeat(64)

    expect(
      promptSessionCreateParamsFromModelArg(
        `deepseek-v4-flash --preset developer --ack mcp --mcp-trust ${digest}`
      )
    ).toMatchObject({
      mcp_trust_digest: digest,
      preset: 'developer',
      preset_options: { acknowledgements: { mcp: true } }
    })
    expect(
      promptSessionCreateParamsFromModelArg(
        'deepseek-v4-flash --preset developer --ack mcp --mcp-trust stale'
      )
    ).not.toHaveProperty('mcp_trust_digest')
  })

  it('parses full-agent preset acknowledgements and memory dir', () => {
    const params = promptSessionCreateParamsFromModelArg(
      [
        'deepseek-v4-flash',
        '--provider',
        'deepseek',
        '--preset',
        'full_agent',
        '--ack',
        'full_agent,filesystem_mutation,shell,agents,mcp,worktree',
        '--memory-dir',
        '.raygent/memory'
      ].join(' ')
    )

    expect(params).toEqual({
      model: 'deepseek-v4-flash',
      preset: 'full_agent',
      preset_options: {
        acknowledgements: {
          agents: true,
          filesystem_mutation: true,
          full_agent: true,
          mcp: true,
          shell: true,
          worktree: true
        },
        memory_dir: '.raygent/memory'
      },
      provider_profile: 'deepseek'
    })
    expect(presetActivityLine(params)).toBe('full agent · explicit authority acknowledgements')
    expect(presetActivityLine({ preset: 'minimal' })).toBe('minimal · no tools · no persistence')
  })

  it('maps legacy allow flags into nested Raygent acknowledgements', () => {
    expect(
      promptSessionCreateParamsFromModelArg(
        [
          'deepseek-v4-flash',
          '--preset',
          'developer',
          '--allow-filesystem-mutation',
          '--allow-shell',
          '--allow-agents',
          '--allow-mcp',
          '--allow-worktree'
        ].join(' ')
      ).preset_options
    ).toEqual({
      acknowledgements: {
        agents: true,
        filesystem_mutation: true,
        mcp: true,
        shell: true,
        worktree: true
      }
    })
  })

  it('preserves unknown typed preset ids for gateway validation', () => {
    expect(promptSessionCreateParamsFromModelArg('demo-model --provider deepseek --preset repo_maintainer')).toEqual({
      model: 'demo-model',
      preset: 'repo_maintainer',
      provider_profile: 'deepseek'
    })
  })

  it('surfaces selected Raygent presets as launch activity', async () => {
    const calls: Array<[string, unknown]> = []

    const sid = await startPromptLiveSession({
      dispatchSubmission: prompt => calls.push(['dispatch', prompt]),
      maybeWarn: value => calls.push(['warn', value]),
      modelArg: [
        'deepseek-v4-flash',
        '--provider',
        'deepseek',
        '--preset',
        'durable_session',
        '--overlay',
        'task_output'
      ].join(' '),
      newLiveSession: async (_message, _title, createParams) => {
        calls.push(['new', createParams])

        return 'profiled-session'
      },
      prompt: '  Build the thing  ',
      rpc: async () => ({ value: 'unused' }),
      sys: text => calls.push(['sys', text])
    })

    expect(sid).toBe('profiled-session')
    expect(calls[0]).toEqual([
      'new',
      {
        model: 'deepseek-v4-flash',
        overlays: ['task_output'],
        preset: 'durable_session',
        provider_profile: 'deepseek',
      }
    ])
    expect(runtimeProfileActivityLine(promptSessionCreateParamsFromModelArg('x --tools file').runtime_profile)).toBe(
      'tools file · context none'
    )
    expect(getTurnState().activity).toMatchObject([
      { text: 'provider profile: deepseek', tone: 'info' },
      { text: 'Raygent preset: durable session · transcripts · task artifacts', tone: 'info' }
    ])
  })

  it('surfaces provider setup errors without submitting the prompt', async () => {
    const calls: Array<[string, unknown]> = []

    const sid = await startPromptLiveSession({
      dispatchSubmission: prompt => calls.push(['dispatch', prompt]),
      maybeWarn: value => calls.push(['warn', value]),
      modelArg: 'deepseek-v4-flash --provider deepseek',
      newLiveSession: async () => {
        throw new Error('DeepSeek provider requires api_key, DEEPSEEK_API_KEY, or .env DEEPSEEK_API_KEY.')
      },
      prompt: '  Build the thing  ',
      rpc: async () => ({ value: 'unused' }),
      sys: text => calls.push(['sys', text])
    })

    expect(sid).toBeNull()
    expect(calls).toEqual([
      [
        'sys',
        'error: provider setup failed: DeepSeek provider requires api_key, DEEPSEEK_API_KEY, or .env DEEPSEEK_API_KEY.'
      ]
    ])
    expect(getTurnState().activity).toMatchObject([
      {
        text: 'provider setup failed: DeepSeek provider requires api_key, DEEPSEEK_API_KEY, or .env DEEPSEEK_API_KEY.',
        tone: 'error'
      }
    ])
  })

  it('bounds provider setup error text', () => {
    const long = `provider ${'x'.repeat(400)}`

    expect(boundedProviderSetupText(long)).toHaveLength(240)
    expect(providerSessionCreateErrorMessage(new Error('Install optional dependency "openai" to use this provider.'))).toBe(
      'provider setup failed: Install optional dependency "openai" to use this provider.'
    )
  })

  it('does not start a session for an empty prompt', async () => {
    const calls: string[] = []

    const sid = await startPromptLiveSession({
      dispatchSubmission: () => calls.push('dispatch'),
      maybeWarn: () => calls.push('warn'),
      newLiveSession: async () => {
        calls.push('new')

        return 'abc123'
      },
      prompt: '   ',
      rpc: async () => ({ value: 'unused' }),
      sys: () => calls.push('sys')
    })

    expect(sid).toBeNull()
    expect(calls).toEqual([])
  })
})
