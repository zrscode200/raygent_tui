import type {
  ArtifactListResponse,
  ArtifactOpenResponse,
  BrowserManageResponse,
  CommandsCatalogResponse,
  DelegationPauseResponse,
  PermissionRuleRevokeResponse,
  PermissionRulesResponse,
  ProcessStopResponse,
  ReloadEnvResponse,
  ReloadMcpResponse,
  RollbackDiffResponse,
  RollbackListResponse,
  RollbackRestoreResponse,
  SpawnTreeListResponse,
  SpawnTreeLoadResponse,
  ToolsConfigureResponse
} from '../../../gatewayTypes.js'
import type { PanelSection } from '../../../types.js'
import { applyDelegationStatus, getDelegationState } from '../../delegationStore.js'
import { patchOverlayState } from '../../overlayStore.js'
import { getSpawnHistory, pushDiskSnapshot, setDiffPair, type SpawnSnapshot } from '../../spawnHistoryStore.js'
import { getUiState } from '../../uiStore.js'
import type { SlashCommand } from '../types.js'

interface SkillInfo {
  category?: string
  description?: string
  name?: string
  path?: string
}

interface SkillsListResponse {
  skills?: Record<string, string[]>
}

interface SkillsInspectResponse {
  info?: SkillInfo
}

interface SkillsSearchResponse {
  results?: { description?: string; name: string }[]
}

interface SkillsInstallResponse {
  installed?: boolean
  name?: string
}

interface SkillsBrowseItem {
  description?: string
  name: string
  source?: string
  trust?: string
}

interface SkillsBrowseResponse {
  items?: SkillsBrowseItem[]
  page?: number
  total?: number
  total_pages?: number
}

interface SkillsReloadResponse {
  output?: string
}

const mcpRowsSummary = (rows: ReloadMcpResponse['active_mcp_servers']): string => {
  if (!rows?.length) {
    return 'none'
  }

  return rows.map(row => `${row.name}: ${row.status || 'unknown'}`).join(', ')
}

const activeToolInventoryText = (): string => {
  const inventory = getUiState().info?.tool_inventory

  if (inventory?.available !== true) {
    return 'Active tool inventory is pending. Raygent has not completed a turn catalog yet.'
  }

  const count = typeof inventory.count === 'number' ? Math.max(0, Math.trunc(inventory.count)) : 0
  const names = [...new Set((inventory.names ?? []).map(name => name.trim()).filter(Boolean))]
  const headline = `${count} active ${count === 1 ? 'tool' : 'tools'} observed by Raygent`
  const details = names.length ? `\n${names.join('\n')}` : ''
  const suffix = inventory.truncated ? `\nShowing ${names.length} bounded names.` : ''
  const warning = inventory.warning ? `\nWarning: ${inventory.warning}` : ''

  return `${headline}${details}${suffix}${warning}`
}

const parseRollbackArgs = (parts: string[]): { deleteCreated: boolean; parts: string[] } => {
  let deleteCreated = false
  const kept: string[] = []

  for (const part of parts) {
    const lowered = part.toLowerCase()

    if (lowered === '--delete-created' || lowered === '--delete-created=true') {
      deleteCreated = true
      continue
    }

    if (lowered === '--keep-created' || lowered === '--delete-created=false') {
      deleteCreated = false
      continue
    }

    kept.push(part)
  }

  return { deleteCreated, parts: kept }
}

const parseArtifactArgs = (raw: string): { artifactId: string; bytes?: number; offset?: number } => {
  const parts = raw.trim().split(/\s+/).filter(Boolean)
  const kept: string[] = []
  let bytes: number | undefined
  let offset: number | undefined

  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i] ?? ''
    const lowered = part.toLowerCase()

    if (lowered === '--bytes' || lowered === '--max-bytes') {
      const parsed = parsePositiveInt(parts[i + 1])

      if (parsed !== undefined) {
        bytes = parsed
        i += 1
      }
      continue
    }

    if (lowered.startsWith('--bytes=') || lowered.startsWith('--max-bytes=')) {
      bytes = parsePositiveInt(part.split('=', 2)[1]) ?? bytes
      continue
    }

    if (lowered === '--offset') {
      const parsed = parseNonNegativeInt(parts[i + 1])

      if (parsed !== undefined) {
        offset = parsed
        i += 1
      }
      continue
    }

    if (lowered.startsWith('--offset=')) {
      offset = parseNonNegativeInt(part.split('=', 2)[1]) ?? offset
      continue
    }

    kept.push(part)
  }

  return { artifactId: kept.join(' ').trim(), bytes, offset }
}

const parsePositiveInt = (value?: string): number | undefined => {
  const parsed = Number(value)

  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
}

const parseNonNegativeInt = (value?: string): number | undefined => {
  const parsed = Number(value)

  return Number.isInteger(parsed) && parsed >= 0 ? parsed : undefined
}

const rollbackChangeLines = (changes: RollbackDiffResponse['changes']): string[] => {
  const total = changes?.length ?? 0
  const rows = (changes ?? [])
    .slice(0, 30)
    .map(change => `${change.status || 'changed'} ${change.path || '(unknown path)'}`)

  if (total > rows.length) {
    rows.push(`… ${total - rows.length} more`)
  }

  return rows
}

const artifactRows = (entries: ArtifactListResponse['entries']): [string, string][] =>
  (entries ?? []).slice(0, 50).map(entry => {
    const detail = [
      entry.kind,
      entry.status,
      entry.task_id ? `task ${entry.task_id}` : '',
      entry.tool_use_id ? `tool ${entry.tool_use_id}` : '',
      typeof entry.bytes_total === 'number' ? `${entry.bytes_total} bytes` : '',
      entry.timestamp
    ]
      .filter(Boolean)
      .join(' · ')

    return [entry.id, [entry.label || entry.message || '(no label)', detail].filter(Boolean).join('\n  ')]
  })

const checkpointArtifactText = (r: ArtifactOpenResponse): string => {
  const changes = rollbackChangeLines(r.changes)
  const body = (r.rendered || r.diff || '').trim()

  return [r.stat || '', changes.join('\n'), body].filter(Boolean).join('\n\n') || 'checkpoint diff is empty'
}

const taskOutputArtifactText = (r: ArtifactOpenResponse): string => {
  const meta = [
    r.task_id ? `Task: ${r.task_id}` : '',
    r.mode ? `Read: ${r.mode}` : '',
    typeof r.start_offset === 'number' ? `Offset: ${r.start_offset}` : '',
    typeof r.next_offset === 'number' ? `Next: ${r.next_offset}` : '',
    typeof r.bytes_total === 'number' ? `Bytes: ${r.bytes_read ?? 0}/${r.bytes_total}` : '',
    r.truncated_before ? 'Earlier output omitted' : '',
    r.truncated_after ? 'Later output available' : ''
  ]
    .filter(Boolean)
    .join(' · ')
  const body = r.text?.trim() || '(empty output)'

  return meta ? `${body}\n\n${meta}` : body
}

export const opsCommands: SlashCommand[] = [
  {
    aliases: ['permission-rules'],
    help: 'list saved Raygent permission rules',
    name: 'permissions',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session — no permission rules to show')
      }

      const [action = 'list', target = ''] = arg.trim().split(/\s+/).filter(Boolean)
      const lower = action.toLowerCase()

      if (lower === 'revoke' || lower === 'rm' || lower === 'delete') {
        return ctx.gateway
          .rpc<PermissionRuleRevokeResponse>('permission.rule.revoke', { policy_id: target, session_id: ctx.sid })
          .then(
            ctx.guarded<PermissionRuleRevokeResponse>(r => {
              ctx.transcript.sys(r.message || 'permission rule revoke is not supported by the current Raygent kernel store')
            })
          )
          .catch(ctx.guardedErr)
      }

      if (lower && lower !== 'list' && lower !== 'ls') {
        return ctx.transcript.sys('usage: /permissions [list|revoke <policy-id>]')
      }

      ctx.gateway
        .rpc<PermissionRulesResponse>('permission.rules', { session_id: ctx.sid })
        .then(
          ctx.guarded<PermissionRulesResponse>(r => {
            if (!r.enabled) {
              return ctx.transcript.sys(r.warning || 'permission rules are not enabled for this session')
            }

            const rules = r.rules ?? []

            if (!rules.length) {
              ctx.transcript.sys('no saved permission rules')
            } else {
              ctx.transcript.panel('Permission rules', [
                {
                  rows: rules.map((rule, idx) => [
                    `${idx + 1}. ${rule.behavior || 'rule'} ${rule.scope || ''}`.trim(),
                    [rule.rule, rule.source, rule.policy_id].filter(Boolean).join(' · ')
                  ])
                }
              ])
            }

            if (r.revoke_supported === false) {
              ctx.transcript.sys(r.revoke_unavailable_reason || 'permission rule revoke is not supported yet')
            }
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    aliases: ['artifact-list'],
    help: 'list bounded Raygent artifacts for the active session',
    name: 'artifacts',
    run: (_arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session — no artifacts to browse')
      }

      return ctx.gateway
        .rpc<ArtifactListResponse>('artifact.list', { limit: 50, session_id: ctx.sid })
        .then(
          ctx.guarded<ArtifactListResponse>(r => {
            if (!r.enabled) {
              return ctx.transcript.sys(r.warning || 'artifact browsing is not available for this session')
            }

            const rows = artifactRows(r.entries)

            if (!rows.length) {
              return ctx.transcript.sys(r.warning || 'no artifacts found for this session yet')
            }

            ctx.transcript.panel('Artifacts', [{ rows }])

            if (r.truncated) {
              ctx.transcript.sys('artifact list truncated')
            }
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    aliases: ['output'],
    help: 'open a bounded Raygent artifact · `/artifact <id> [--offset n] [--bytes n]`',
    name: 'artifact',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session — no artifact to open')
      }

      const parsed = parseArtifactArgs(arg)

      if (!parsed.artifactId) {
        return ctx.transcript.sys('usage: /artifact <id> [--offset n] [--bytes n]')
      }

      return ctx.gateway
        .rpc<ArtifactOpenResponse>('artifact.open', {
          artifact_id: parsed.artifactId,
          ...(parsed.bytes !== undefined ? { bytes: parsed.bytes } : {}),
          ...(parsed.offset !== undefined ? { offset: parsed.offset } : {}),
          session_id: ctx.sid
        })
        .then(
          ctx.guarded<ArtifactOpenResponse>(r => {
            if (!r.enabled) {
              return ctx.transcript.sys(r.warning || 'artifact browsing is not available for this session')
            }

            if (r.found === false) {
              return ctx.transcript.sys(r.message || r.warning || 'artifact not found')
            }

            const artifactId = r.id || parsed.artifactId
            const body =
              r.kind === 'checkpoint_diff'
                ? checkpointArtifactText(r)
                : r.kind === 'task_output'
                  ? taskOutputArtifactText(r)
                  : r.text || r.rendered || r.diff || '(empty artifact)'

            ctx.transcript.page(body, `Artifact ${artifactId}`)
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'stop background processes',
    name: 'stop',
    run: (_arg, ctx) => {
      ctx.gateway
        .rpc<ProcessStopResponse>('process.stop', {})
        .then(
          ctx.guarded<ProcessStopResponse>(r => {
            const killed = Number(r.killed ?? 0)
            const noun = killed === 1 ? 'process' : 'processes'
            ctx.transcript.sys(`stopped ${killed} background ${noun}`)
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    aliases: ['reload_mcp'],
    help: 'refresh workspace MCP configuration for new sessions',
    name: 'reload-mcp',
    run: (_arg, ctx) => {
      ctx.gateway
        .rpc<ReloadMcpResponse>('reload.mcp', { session_id: ctx.sid })
        .then(
          ctx.guarded<ReloadMcpResponse>(r => {
            const text = [
              r.message || 'Workspace MCP configuration refreshed for new sessions; the active session is unchanged.',
              `active session: ${mcpRowsSummary(r.active_mcp_servers)}`,
              `new sessions: ${mcpRowsSummary(r.configured_mcp_servers)}`
            ].join('\n')

            ctx.transcript.page(text, 'MCP Configuration')
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 're-read ~/.raygent/.env into the running gateway (CLI parity)',
    name: 'reload',
    run: (_arg, ctx) => {
      ctx.gateway
        .rpc<ReloadEnvResponse>('reload.env', {})
        .then(
          ctx.guarded<ReloadEnvResponse>(r => {
            const n = Number(r.updated ?? 0)
            const noun = n === 1 ? 'var' : 'vars'

            ctx.transcript.sys(`reloaded .env (${n} ${noun} updated)`)
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'manage browser CDP connection [connect|disconnect|status]',
    name: 'browser',
    run: (arg, ctx) => {
      const [rawAction = 'status', ...rest] = arg.trim().split(/\s+/).filter(Boolean)
      const action = rawAction.toLowerCase()

      if (!['connect', 'disconnect', 'status'].includes(action)) {
        return ctx.transcript.sys(
          'usage: /browser [connect|disconnect|status] [url] · persistent: set browser.cdp_url in config.yaml'
        )
      }

      const sid = ctx.sid ?? null
      const url = action === 'connect' ? rest.join(' ').trim() || 'http://127.0.0.1:9222' : undefined

      if (url) {
        ctx.transcript.sys(`checking Chromium-family browser remote debugging at ${url}...`)
      }

      ctx.gateway
        .rpc<BrowserManageResponse>('browser.manage', { action, session_id: sid, ...(url && { url }) })
        .then(
          ctx.guarded<BrowserManageResponse>(r => {
            // Without a session we can't subscribe to streamed
            // browser.progress events, so flush the bundled list.
            if (!sid) {
              r.messages?.forEach(message => ctx.transcript.sys(message))
            }

            if (action === 'status') {
              return ctx.transcript.sys(
                r.connected
                  ? `browser connected: ${r.url || '(url unavailable)'}`
                  : 'browser not connected (try /browser connect <url> or set browser.cdp_url in config.yaml)'
              )
            }

            if (action === 'disconnect') {
              return ctx.transcript.sys('browser disconnected')
            }

            if (r.connected) {
              ctx.transcript.sys('Browser connected to live Chromium-family browser via CDP')
              ctx.transcript.sys(`Endpoint: ${r.url || '(url unavailable)'}`)
              ctx.transcript.sys('next browser tool call will use this CDP endpoint')
            }
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    help: 'list, diff, or restore checkpoints',
    name: 'rollback',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session — nothing to rollback')
      }

      const trimmed = arg.trim()
      const [first = '', ...rest] = trimmed.split(/\s+/).filter(Boolean)
      const lower = first.toLowerCase()

      if (!trimmed || lower === 'list' || lower === 'ls') {
        return ctx.gateway
          .rpc<RollbackListResponse>('rollback.list', { session_id: ctx.sid })
          .then(
            ctx.guarded<RollbackListResponse>(r => {
              if (!r.enabled) {
                return ctx.transcript.sys('checkpoints are not enabled')
              }

              const checkpoints = r.checkpoints ?? []

              if (!checkpoints.length) {
                return ctx.transcript.sys('no checkpoints found')
              }

              ctx.transcript.panel('Rollback checkpoints', [
                {
                  rows: checkpoints.map((c, idx) => [
                    `${idx + 1}. ${c.hash.slice(0, 10)}`,
                    [c.timestamp, c.message].filter(Boolean).join(' · ') || '(no metadata)'
                  ])
                }
              ])
            })
          )
          .catch(ctx.guardedErr)
      }

      if (lower === 'diff') {
        const parsed = parseRollbackArgs(rest)
        const hash = parsed.parts[0]
        const filePath = parsed.parts.slice(1).join(' ').trim()

        if (!hash) {
          return ctx.transcript.sys('usage: /rollback diff <checkpoint> [path] [--delete-created]')
        }

        return ctx.gateway
          .rpc<RollbackDiffResponse>('rollback.diff', {
            ...(parsed.deleteCreated ? { delete_created: true } : {}),
            ...(filePath ? { file_path: filePath } : {}),
            hash,
            session_id: ctx.sid
          })
          .then(
            ctx.guarded<RollbackDiffResponse>(r => {
              if (!r.enabled) {
                return ctx.transcript.sys(r.warning || 'checkpoints are not enabled')
              }

              if (r.found === false) {
                return ctx.transcript.sys(r.message || 'checkpoint not found')
              }

              const body = (r.rendered || r.diff || '').trim()
              const changes = rollbackChangeLines(r.changes)

              if (!body && !r.stat && !changes.length) {
                return ctx.transcript.sys('no changes since this checkpoint')
              }

              const text = [r.stat || '', changes.join('\n'), body].filter(Boolean).join('\n\n')
              ctx.transcript.page(text, 'Rollback diff')
            })
          )
          .catch(ctx.guardedErr)
      }

      const restoreParts = lower === 'restore' || lower === 'apply' ? rest : [first, ...rest]
      const parsed = parseRollbackArgs(restoreParts)
      const hash = parsed.parts[0]
      const filePath = parsed.parts.slice(1).join(' ').trim()

      if (!hash) {
        return ctx.transcript.sys('usage: /rollback restore <checkpoint> [path] [--delete-created]')
      }

      return ctx.gateway
        .rpc<RollbackRestoreResponse>('rollback.restore', {
          ...(parsed.deleteCreated ? { delete_created: true } : {}),
          ...(filePath ? { file_path: filePath } : {}),
          hash,
          session_id: ctx.sid
        })
        .then(
          ctx.guarded<RollbackRestoreResponse>(r => {
            if (!r.enabled) {
              return ctx.transcript.sys(r.warning || 'checkpoints are not enabled')
            }

            if (!r.success) {
              return ctx.transcript.sys(
                `rollback failed: ${r.error || r.message || r.warning || 'unknown error'}`
              )
            }

            const target = filePath || 'workspace'
            const detail = r.reason || r.message || r.restored_to || r.hash || 'restored'
            ctx.transcript.sys(`rollback restored ${target}: ${detail}`)

            if ((r.history_removed ?? 0) > 0) {
              ctx.transcript.setHistoryItems(prev => ctx.transcript.trimLastExchange(prev))
            }
          })
        )
        .catch(ctx.guardedErr)
    }
  },

  {
    aliases: ['tasks'],
    help: 'open the spawn-tree dashboard (live audit + kill/pause controls)',
    name: 'agents',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session')
      }

      const sub = arg.trim().toLowerCase()

      // Stay compatible with the gateway `/agents [pause|resume|status]` CLI —
      // explicit subcommands skip the overlay and act directly so scripts and
      // multi-step flows can drive it without entering interactive mode.
      if (sub === 'pause' || sub === 'resume' || sub === 'unpause') {
        const paused = sub === 'pause'
        ctx.gateway.gw
          .request<DelegationPauseResponse>('delegation.pause', {
            paused,
            session_id: ctx.sid
          })
          .then(ctx.guarded<DelegationPauseResponse>(r => {
            if (!applyDelegationStatus(r, ctx.sid)) {
              return
            }

            if (r?.pause_supported === false) {
              ctx.transcript.sys('delegation · pause unsupported by runtime')
              return
            }
            ctx.transcript.sys(`delegation · ${r?.paused ? 'paused' : 'resumed'}`)
          }))
          .catch(ctx.guardedErr)

        return
      }

      if (sub === 'status') {
        const d = getDelegationState()

        if (!ctx.sid || d.sessionId !== ctx.sid) {
          return ctx.transcript.sys('no delegation status for the active session')
        }

        const pause = d.pauseSupported ? (d.paused ? 'paused' : 'active') : 'pause unsupported'
        ctx.transcript.sys(
          `delegation · ${pause} · caps d${d.maxSpawnDepth ?? '?'}/${d.maxConcurrentChildren ?? '?'}`
        )

        return
      }

      patchOverlayState({ agents: true, agentsInitialHistoryIndex: 0 })
    }
  },

  {
    help: 'replay a completed spawn tree · `/replay [N|last|list|load <token>]`',
    name: 'replay',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session')
      }

      const history = getSpawnHistory(ctx.sid)
      const raw = arg.trim()
      const lower = raw.toLowerCase()

      // ── Disk-backed listing ─────────────────────────────────────
      if (lower === 'list' || lower === 'ls') {
        ctx.gateway
          .rpc<SpawnTreeListResponse>('spawn_tree.list', {
            limit: 30,
            session_id: ctx.sid
          })
          .then(
            ctx.guarded<SpawnTreeListResponse>(r => {
              if (r.session_id !== ctx.sid) {
                return ctx.transcript.sys('archived spawn-tree response belongs to a different session')
              }

              const entries = r.entries ?? []

              if (!entries.length) {
                return ctx.transcript.sys('no archived spawn trees on disk for this session')
              }

              const rows: [string, string][] = entries.map(e => {
                const ts = e.finished_at ? new Date(e.finished_at * 1000).toLocaleString() : '?'
                const label = e.label || `${e.count} subagents`

                return [`${ts} · ${e.count}×`, `${label}\n  ${e.token}`]
              })

              ctx.transcript.panel('Archived spawn trees', [{ rows }])
            })
          )
          .catch(ctx.guardedErr)

        return
      }

      // ── Disk-backed load by opaque token ─────────────────────────
      if (lower.startsWith('load ')) {
        const token = raw.slice(5).trim()

        if (!token) {
          return ctx.transcript.sys('usage: /replay load <token>')
        }

        ctx.gateway
          .rpc<SpawnTreeLoadResponse>('spawn_tree.load', {
            session_id: ctx.sid,
            token
          })
          .then(
            ctx.guarded<SpawnTreeLoadResponse>(r => {
              if (r.session_id !== ctx.sid) {
                return ctx.transcript.sys('snapshot belongs to a different session')
              }

              if (!r.subagents?.length) {
                return ctx.transcript.sys('snapshot empty or unreadable')
              }

              // Push onto the in-memory history so the overlay picks it up
              // by index 1 just like any other snapshot.
              if (!pushDiskSnapshot(r, token, ctx.sid)) {
                return ctx.transcript.sys('snapshot belongs to a different session')
              }

              patchOverlayState({ agents: true, agentsInitialHistoryIndex: 1 })
            })
          )
          .catch(ctx.guardedErr)

        return
      }

      // ── In-memory nav (same-session) ─────────────────────────────
      if (!history.length) {
        return ctx.transcript.sys('no completed spawn trees this session · try /replay list')
      }

      let index = 1

      if (raw && lower !== 'last') {
        const parsed = parseInt(raw, 10)

        if (Number.isNaN(parsed) || parsed < 1 || parsed > history.length) {
          return ctx.transcript.sys(`replay: index out of range 1..${history.length} · use /replay list for disk`)
        }

        index = parsed
      }

      patchOverlayState({ agents: true, agentsInitialHistoryIndex: index })
    }
  },

  {
    help: 'diff two completed spawn trees · `/replay-diff <baseline> <candidate>` (indexes from /replay list or history N)',
    name: 'replay-diff',
    run: (arg, ctx) => {
      if (!ctx.sid) {
        return ctx.transcript.sys('no active session')
      }

      const parts = arg.trim().split(/\s+/).filter(Boolean)

      if (parts.length !== 2) {
        return ctx.transcript.sys('usage: /replay-diff <a> <b>  (e.g. /replay-diff 1 2 for last two)')
      }

      const [a, b] = parts
      const history = getSpawnHistory(ctx.sid)

      const resolve = (token: string): null | SpawnSnapshot => {
        const n = parseInt(token!, 10)

        if (Number.isFinite(n) && n >= 1 && n <= history.length) {
          return history[n - 1] ?? null
        }

        return null
      }

      const baseline = resolve(a!)
      const candidate = resolve(b!)

      if (!baseline || !candidate) {
        return ctx.transcript.sys(`replay-diff: could not resolve indices · history has ${history.length} entries`)
      }

      if (!setDiffPair({ baseline, candidate }, ctx.sid)) {
        return ctx.transcript.sys('replay-diff: snapshots belong to a different session')
      }

      patchOverlayState({ agents: true, agentsInitialHistoryIndex: 0 })
    }
  },

  {
    help: 'show observed active tools (live mutation is unsupported)',
    name: 'tools',
    run: (arg, ctx) => {
      const [subcommand, ...names] = arg.trim().split(/\s+/).filter(Boolean)

      if (subcommand !== 'disable' && subcommand !== 'enable') {
        ctx.transcript.page(activeToolInventoryText(), 'Active Tools')

        return
      }

      if (!names.length) {
        ctx.transcript.sys('Active tool mutation is not supported. Change workspace configuration or preset and start a new session.')

        return
      }

      ctx.gateway
        .rpc<ToolsConfigureResponse>('tools.configure', { action: subcommand, names, session_id: ctx.sid })
        .then(
          ctx.guarded<ToolsConfigureResponse>(r => {
            ctx.transcript.sys(r.message || 'Active tool mutation is not supported.')
          })
        )
        .catch(ctx.guardedErr)
    }
  }
]
