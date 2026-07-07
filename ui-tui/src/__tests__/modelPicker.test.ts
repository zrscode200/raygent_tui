import { describe, expect, it } from 'vitest'

import {
  RAYGENT_PRESET_CHOICES,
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
    const durable = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'durable-session')
    const developer = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'developer')

    expect(durable).toBeDefined()
    expect(developer).toBeDefined()
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', durable!.flags)).toBe(
      `deepseek-v4-flash --provider deepseek ${durable!.flags} ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(runtimeProfileLabelFromArg(durable!.flags)).toBe('preset durable session')
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', developer!.flags)).toContain(
      '--ack shell'
    )
    expect(presetRequiresAcknowledgement(durable)).toBe(false)
    expect(presetRequiresAcknowledgement(developer)).toBe(true)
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
      }
    ])

    expect(choices).toHaveLength(3)
    expect(choices[0]?.flags).toBe('--preset chat')
    expect(choices[1]?.disabledReason).toContain('not enabled')
    expect(choices[2]?.flags).toContain('--ack shell')
    expect(choices[2]?.acknowledgementText).toContain('Bash')
    expect(presetRequiresAcknowledgement(choices[2])).toBe(true)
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
