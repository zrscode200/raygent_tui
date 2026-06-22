import type { CompletionItem } from '../interfaces.js'

import { SLASH_COMMANDS } from './registry.js'

const MAX_SLASH_COMPLETIONS = 30

const commandRows = SLASH_COMMANDS.map(cmd => ({
  aliases: cmd.aliases ?? [],
  help: cmd.help ?? '',
  name: cmd.name
}))

const slashRank = (query: string, name: string, aliases: string[]) => {
  const q = query.toLowerCase()
  const n = name.toLowerCase()
  const lowerAliases = aliases.map(alias => alias.toLowerCase())

  if (!q) {
    return 0
  }

  if (n.startsWith(q)) {
    return 1
  }

  if (lowerAliases.some(alias => alias.startsWith(q))) {
    return 2
  }

  if (n.includes(q) || lowerAliases.some(alias => alias.includes(q))) {
    return 3
  }

  return null
}

export function localSlashCompletions(input: string): { items: CompletionItem[]; replaceFrom: number } | null {
  if (!input.startsWith('/') || input.includes(' ')) {
    return null
  }

  const query = input.slice(1)
  const ranked = commandRows
    .map(row => ({ rank: slashRank(query, row.name, row.aliases), row }))
    .filter((hit): hit is { rank: number; row: (typeof commandRows)[number] } => hit.rank !== null)
    .sort((a, b) => a.rank - b.rank || a.row.name.localeCompare(b.row.name))

  return {
    items: ranked.slice(0, MAX_SLASH_COMPLETIONS).map(({ row }) => ({
      display: `/${row.name}`,
      meta: row.help,
      text: row.name
    })),
    replaceFrom: 1
  }
}
