import { describe, expect, it } from 'vitest'

import {
  RAYGENT_PRESET_CHOICES,
  modelPickerSelectionValue,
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
