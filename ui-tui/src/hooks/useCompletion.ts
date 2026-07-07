import { useEffect, useRef, useState } from 'react'

import { localSlashCompletions } from '../app/slash/completion.js'
import type { CompletionItem } from '../app/interfaces.js'
import { looksLikeSlashCommand } from '../domain/slash.js'
import type { GatewayClient } from '../gatewayClient.js'
import type { CompletionResponse } from '../gatewayTypes.js'
import { asRpcResult } from '../lib/rpc.js'

const TAB_PATH_RE = /((?:["']?(?:[A-Za-z]:[\\/]|\.{1,2}\/|~\/|\/|@|[^"'`\s]+\/))[^\s]*)$/
type CompletionRequest =
  | { kind: 'gateway.path'; method: 'complete.path'; params: { word: string }; replaceFrom: number }
  | {
      kind: 'gateway.slash'
      localItems: CompletionItem[]
      method: 'complete.slash'
      params: { word: string }
      replaceFrom: number
    }

export function mergeCompletionItems(localItems: CompletionItem[], gatewayItems: CompletionItem[]): CompletionItem[] {
  const out: CompletionItem[] = []
  const seen = new Set<string>()

  for (const item of [...localItems, ...gatewayItems]) {
    const key = `${item.display.toLowerCase()}\0${item.text.toLowerCase()}`

    if (seen.has(key)) {
      continue
    }

    seen.add(key)
    out.push(item)
  }

  return out
}

export function completionRequestForInput(
  input: string
): CompletionRequest | null {
  const isSlashCommand = looksLikeSlashCommand(input)
  const pathWord = isSlashCommand ? null : (input.match(TAB_PATH_RE)?.[1] ?? null)

  if (!isSlashCommand && !pathWord) {
    return null
  }

  // `/model` uses the two-step ModelPicker (real curated IDs).
  // Slash completion here only showed short aliases + vendor/family meta.
  if (isSlashCommand && /^\/model(?:\s|$)/.test(input)) {
    return null
  }

  if (isSlashCommand) {
    const local = localSlashCompletions(input)

    return {
      kind: 'gateway.slash',
      localItems: local?.items ?? [],
      method: 'complete.slash',
      params: { word: input.slice(1) },
      replaceFrom: 1
    }
  }

  return {
    kind: 'gateway.path',
    method: 'complete.path',
    params: { word: pathWord! },
    replaceFrom: input.length - pathWord!.length
  }
}

export function useCompletion(input: string, blocked: boolean, gw: GatewayClient) {
  const [completions, setCompletions] = useState<CompletionItem[]>([])
  const [compIdx, setCompIdx] = useState(0)
  const [compReplace, setCompReplace] = useState(0)
  const ref = useRef('')

  useEffect(() => {
    const clear = () => {
      setCompletions(prev => (prev.length ? [] : prev))
      setCompIdx(prev => (prev ? 0 : prev))
      setCompReplace(prev => (prev ? 0 : prev))
    }

    if (blocked) {
      ref.current = ''
      clear()

      return
    }

    if (input === ref.current) {
      return
    }

    ref.current = input

    const request = completionRequestForInput(input)
    if (!request) {
      clear()

      return
    }

    if (request.kind === 'gateway.slash') {
      setCompletions(request.localItems)
      setCompIdx(0)
      setCompReplace(request.replaceFrom)
    }

    const t = setTimeout(() => {
      if (ref.current !== input) {
        return
      }

      gw.request<CompletionResponse>(request.method, request.params)
        .then(raw => {
          if (ref.current !== input) {
            return
          }

          const r = asRpcResult<CompletionResponse>(raw)
          const items =
            request.kind === 'gateway.slash'
              ? mergeCompletionItems(request.localItems, r?.items ?? [])
              : (r?.items ?? [])

          setCompletions(items)
          setCompIdx(0)
          setCompReplace(request.replaceFrom)
        })
        .catch((e: unknown) => {
          if (ref.current !== input) {
            return
          }

          setCompletions(
            request.kind === 'gateway.slash' && request.localItems.length
              ? request.localItems
              : [
                  {
                    text: '',
                    display: 'completion unavailable',
                    meta: e instanceof Error && e.message ? e.message : 'unavailable'
                  }
                ]
          )
          setCompIdx(0)
          setCompReplace(request.replaceFrom)
        })
    }, 60)

    return () => clearTimeout(t)
  }, [blocked, gw, input])

  return { completions, compIdx, setCompIdx, compReplace }
}
