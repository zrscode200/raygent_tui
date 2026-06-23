import { describe, expect, it } from 'vitest'

import { modelPickerSelectionValue, providerNeedsSetup, providerSetupSuffix } from '../components/modelPicker.js'
import { TUI_SESSION_MODEL_FLAG } from '../domain/slash.js'

describe('model picker helpers', () => {
  it('emits session-scoped model selections', () => {
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek')).toBe(
      `deepseek-v4-flash --provider deepseek ${TUI_SESSION_MODEL_FLAG}`
    )
    expect(modelPickerSelectionValue('deepseek-v4-flash', 'deepseek')).not.toContain('--global')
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
