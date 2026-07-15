import { Box, Text } from '@raygent/ink'
import { useState } from 'react'

import type { Theme } from '../theme.js'

import { ModalFrame } from './surfaces.js'
import { TextInput } from './textInput.js'

export function MaskedPrompt({ cols = 80, icon, label, onSubmit, sub, t }: MaskedPromptProps) {
  const [value, setValue] = useState('')

  return (
    <ModalFrame context={sub} footer="Enter Submit · Esc/Ctrl+C Cancel" t={t} title={`${icon} ${label}`} tone="warning">
      <Box>
        <Text color={t.color.label}>{'> '}</Text>
        <TextInput columns={Math.max(20, cols - 6)} mask="*" onChange={setValue} onSubmit={onSubmit} value={value} />
      </Box>
    </ModalFrame>
  )
}

interface MaskedPromptProps {
  cols?: number
  icon: string
  label: string
  onSubmit: (v: string) => void
  sub?: string
  t: Theme
}
