import { Box, Text } from '@raygent/ink'

import { HOTKEYS } from '../content/hotkeys.js'
import type { Theme } from '../theme.js'

import { PopoverFrame } from './surfaces.js'

const COMMON_COMMANDS: [string, string][] = [
  ['/help', 'full list of commands + hotkeys'],
  ['/clear', 'start a new session'],
  ['/resume', 'switch live or resume past sessions'],
  ['/details', 'control transcript detail level'],
  ['/copy', 'copy selection or last assistant message'],
  ['/quit', 'exit raygent']
]

export function HelpHint({ cols, t }: { cols: number; t: Theme }) {
  const narrow = cols < 60
  const commands = COMMON_COMMANDS.slice(0, narrow ? 4 : COMMON_COMMANDS.length)
  const hotkeys = HOTKEYS.slice(0, narrow ? 4 : 8)

  const labelW = Math.max(
    ...commands.map(([key]) => key.length),
    ...hotkeys.map(([key]) => key.length)
  )

  const contentWidth = Math.min(76, Math.max(28, cols - 4))

  return (
    <Box alignItems="flex-start" bottom="100%" flexDirection="column" left={0} marginBottom={1} position="absolute" right={0}>
      <PopoverFrame
        footer={narrow ? '/help Full list · Backspace Close' : '/help Full panel · Backspace Close'}
        t={t}
        title="? Quick help"
      >
        <Box flexDirection="column" width={contentWidth}>
          <Text bold color={t.color.accent} wrap="truncate-end">
            Common commands
          </Text>
          {commands.map(([key, description]) => (
            <Box key={key}>
              <Box flexShrink={0} width={labelW + 2}>
                <Text color={t.color.label}>{key}</Text>
              </Box>
              <Box flexGrow={1} flexShrink={1} minWidth={0}>
                <Text color={t.color.muted} wrap="truncate-end">
                  {description}
                </Text>
              </Box>
            </Box>
          ))}

          <Box marginTop={1}>
            <Text bold color={t.color.accent} wrap="truncate-end">
              Hotkeys
            </Text>
          </Box>
          {hotkeys.map(([key, description]) => (
            <Box key={key}>
              <Box flexShrink={0} width={labelW + 2}>
                <Text color={t.color.label}>{key}</Text>
              </Box>
              <Box flexGrow={1} flexShrink={1} minWidth={0}>
                <Text color={t.color.muted} wrap="truncate-end">
                  {description}
                </Text>
              </Box>
            </Box>
          ))}
        </Box>
      </PopoverFrame>
    </Box>
  )
}
