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
    const longRunning = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'long-running-task')
    const fullDeveloper = RAYGENT_PRESET_CHOICES.find(choice => choice.id === 'full-developer')

    expect(longRunning).toBeDefined()
    expect(fullDeveloper).toBeDefined()
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', longRunning!.flags)).toBe(
      `deepseek-v4-flash --provider deepseek ${longRunning!.flags} ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(runtimeProfileLabelFromArg(longRunning!.flags)).toBe('preset long-running task')
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek', fullDeveloper!.flags)).toContain(
      '--allow-full-developer'
    )
    expect(presetRequiresAcknowledgement(longRunning)).toBe(false)
    expect(presetRequiresAcknowledgement(fullDeveloper)).toBe(true)
    expect(presetAcknowledgementText).toContain('shell')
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
          '--preset full_developer --allow-full-developer --allow-filesystem-mutation --allow-shell --allow-agents --allow-mcp --allow-worktree',
        id: 'full_developer',
        label: 'Full Developer',
        requires_acknowledgement: true,
        source: 'raygent',
        supported: true
      }
    ])

    expect(choices).toHaveLength(3)
    expect(choices[0]?.flags).toBe('--preset chat')
    expect(choices[1]?.disabledReason).toContain('not enabled')
    expect(choices[2]?.flags).toContain('--allow-full-developer')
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
