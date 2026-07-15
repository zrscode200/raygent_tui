import { Box, Text } from '@raygent/ink'

import type { Line } from '../banner.js'
import { artWidth } from '../banner.js'
import type { Theme } from '../theme.js'
import type { PanelSection } from '../types.js'

export function ArtLines({ lines }: { lines: Line[] }) {
  return (
    <Box flexDirection="column" height={lines.length} opaque width={artWidth(lines)}>
      {lines.map((line, i) => (
        <Text key={i} wrap="truncate-end">
          {line.map(([color, value], j) => (
            <Text color={color || undefined} key={j}>
              {value}
            </Text>
          ))}
        </Text>
      ))}
    </Box>
  )
}

export function Panel({ sections, t, title }: PanelProps) {
  return (
    <Box borderColor={t.color.border} borderStyle="round" flexDirection="column" paddingX={2} paddingY={1}>
      <Box justifyContent="center" marginBottom={1}>
        <Text bold color={t.color.primary}>
          {title}
        </Text>
      </Box>

      {sections.map((section, sectionIndex) => (
        <Box flexDirection="column" key={sectionIndex} marginTop={sectionIndex > 0 ? 1 : 0}>
          {section.title && (
            <Text bold color={t.color.accent}>
              {section.title}
            </Text>
          )}

          {section.rows?.map(([key, value], rowIndex) => (
            <Text key={rowIndex} wrap="wrap">
              <Text color={t.color.muted}>{key}: </Text>
              <Text color={t.color.text}>{value}</Text>
            </Text>
          ))}

          {section.items?.map((item, itemIndex) => (
            <Text color={t.color.text} key={itemIndex} wrap="wrap">
              {item}
            </Text>
          ))}

          {section.text && <Text color={t.color.muted} wrap="wrap">{section.text}</Text>}
        </Box>
      ))}
    </Box>
  )
}

interface PanelProps {
  sections: PanelSection[]
  t: Theme
  title: string
}
