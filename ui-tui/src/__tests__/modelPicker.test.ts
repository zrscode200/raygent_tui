import { describe, expect, it } from 'vitest'

import {
  RAYGENT_PRESET_CHOICES,
  mcpTrustReviewComplete,
  modelPickerSelectionValue,
  presetChoiceFromDescriptor,
  presetChoicesFromDescriptors,
  presetAcknowledgementText,
  presetRequiresAcknowledgement,
  providerNeedsSetup,
  providerSetupSuffix,
  runtimeProfileLabelFromArg
} from '../components/modelPicker.js'
import { TUI_SESSION_MODEL_FLAG } from '../domain/slash.js'

describe('model picker helpers', () => {
  it('emits session-scoped model selections', () => {
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek')).toBe(
      `deepseek-v4-flash --provider deepseek ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek')).not.toContain('--global')
  })

  it('emits Raygent preset selections for new prompt sessions', () => {
    const minimal = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'minimal')
    const durable = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'durable_session')
    const developer = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'developer')
    const fullAgent = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'full_agent')

    expect(minimal).toBeDefined()
    expect(durable).toBeDefined()
    expect(developer).toBeDefined()
    expect(fullAgent).toBeDefined()
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', minimal!.flags)).toBe(
      `deepseek-v4-flash --provider deepseek ${minimal!.flags} ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', durable!.flags)).toBe(
      `deepseek-v4-flash --provider deepseek ${durable!.flags} ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(runtimeProfileLabelFromArg(minimal!.flags)).toBe('preset minimal')
    expect(runtimeProfileLabelFromArg(durable!.flags)).toBe('preset durable session')
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', developer!.flags)).toContain(
      '--ack shell'
    )
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', fullAgent!.flags)).toContain(
      '--ack full_agent'
    )
    expect(runtimeProfileLabelFromArg(fullAgent!.flags)).toBe('preset full agent')
    expect(presetRequiresAcknowledgement(minimal)).toBe(false)
    expect(presetRequiresAcknowledgement(durable)).toBe(false)
    expect(presetRequiresAcknowledgement(developer)).toBe(true)
    expect(presetRequiresAcknowledgement(fullAgent)).toBe(true)
    expect(presetAcknowledgementText).toContain('acknowledge')
  })

  it('builds picker rows from safe Raygent preset descriptors', () => {
    const choices = presetChoicesFromDescriptors([
      {
        capabilities: ['transcripts'],
        context_policy: 'context="none"',
        create_flags: '--preset chat',
        id: 'chat',
        label: 'Chat',
        source: 'raygent',
        supported: true,
        tool_policy: 'tools="none"'
      },
      {
        capabilities: ['project_tools'],
        disabled_reason: 'not enabled in Raygent TUI yet',
        id: 'repo_maintainer',
        label: 'Repo Maintainer',
        source: 'raygent',
        supported: false,
        tool_policy: 'tools="project"'
      },
      {
        create_flags:
          '--preset developer --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree',
        acknowledgement_descriptions: {
          filesystem_mutation: 'Allows SDK-owned file tools to create, update, or delete files subject to Raygent permission policy.',
          shell: 'Allows the preset to include Bash in the configured project tool catalog.'
        },
        acknowledgements: ['filesystem_mutation', 'shell'],
        id: 'developer',
        label: 'Developer',
        requires_acknowledgement: true,
        source: 'raygent',
        supported: true
      },
      {
        create_flags:
          '--preset full_agent --ack full_agent --ack filesystem_mutation --ack shell --ack agents --ack mcp --ack worktree',
        acknowledgement_descriptions: {
          full_agent: 'Confirms the operator understands the full-agent capability ceiling.',
          shell: 'Allows the preset to include Bash in the configured project tool catalog.'
        },
        acknowledgements: ['full_agent', 'shell'],
        full_agent_manifest: {
          requires_wiring: ['memory_dir for memdir prompt/recall'],
          version: '2026-07-07',
          wired: ['project_tools', 'bash']
        },
        id: 'full_agent',
        label: 'Full agent',
        requires_acknowledgement: true,
        resolved_capabilities: ['project_tools', 'bash'],
        source: 'raygent',
        supported: true
      }
    ])

    expect(choices).toHaveLength(4)
    expect(choices[0]?.flags).toBe('--preset chat')
    expect(choices[1]?.disabledReason).toContain('not enabled')
    expect(choices[2]?.flags).toContain('--ack shell')
    expect(choices[2]?.acknowledgementText).toContain('Bash')
    expect(presetRequiresAcknowledgement(choices[2])).toBe(true)
    expect(choices[3]?.flags).toContain('--ack full_agent')
    expect(choices[3]?.detail).toContain('1 required wiring')
    expect(choices[3]?.acknowledgementText).toContain('full-agent capability ceiling')
    expect(presetRequiresAcknowledgement(choices[3])).toBe(true)
  })

  it('names and binds the exact MCP server set in preset confirmation', () => {
    const digest = 'b'.repeat(64)
    const [choice] = presetChoicesFromDescriptors(
      [
        {
          create_flags: '--preset developer --ack mcp',
          id: 'developer',
          label: 'Developer',
          requires_acknowledgement: true,
          source: 'raygent',
          supported: true
        }
      ],
      { config_digest: digest, servers: ['github', 'docs'] }
    )

    expect(choice?.flags).toContain(`--mcp-trust ${digest}`)
    expect(choice?.mcpServers).toEqual(['github', 'docs'])
    expect(choice?.acknowledgementText).toContain('Review every configured MCP server')
    expect(mcpTrustReviewComplete(1, choice?.mcpServers ?? [])).toBe(false)
    expect(mcpTrustReviewComplete(2, choice?.mcpServers ?? [])).toBe(true)
  })

  it('marks descriptor presets without create flags as disabled', () => {
    const choice = presetChoiceFromDescriptor({
      id: 'future_personal',
      label: 'Future Personal',
      source: 'personal',
      supported: true
    })

    expect(choice.disabledReason).toBe('not available')
    expect(choice.flags).toBe('')
  })

  it('disables supported descriptors with failed compatibility', () => {
    const choice = presetChoiceFromDescriptor({
      compatible: false,
      create_flags: '--preset chat',
      id: 'chat',
      label: 'Chat',
      requirement_reason: 'requires service setup',
      source: 'raygent',
      supported: true
    })

    expect(choice.flags).toBe('--preset chat')
    expect(choice.disabledReason).toBe('requires service setup')
  })

  it('labels provider readiness without exposing credential values', () => {
    expect(
      providerSetupSuffix(
        {
          credential_status: 'missing',
          dependency_status: 'available',
          name: 'DeepSeek',
          ready: false,
          slug: 'deepseek'
        },
        1
      )
    ).toBe('(no key)')
    expect(
      providerSetupSuffix(
        {
          credential_status: 'present',
          dependency_status: 'missing',
          name: 'OpenAI',
          ready: false,
          slug: 'openai'
        },
        1
      )
    ).toBe('(needs sdk)')
    expect(providerNeedsSetup({ name: 'DeepSeek', ready: true, slug: 'deepseek' })).toBe(false)
  })
})
