import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'
import { PassThrough } from 'stream'

import { Box, renderSync, Text } from '@raygent/ink'
import { afterEach, describe, expect, it } from 'vitest'

import { HelpHint } from '../components/helpHint.js'
import { IdentityRail, IdleWorkspace, MinimumWidthNotice } from '../components/shellChrome.js'
import { focusAppearance, FocusText, ModalFrame, overflowRailCells } from '../components/surfaces.js'
import { ToolTrail } from '../components/thinking.js'
import type { GatewaySkin } from '../gatewayTypes.js'
import { DEFAULT_THEME, type Theme, themeFromSkin } from '../theme.js'

const REPO_ROOT = resolve(import.meta.dirname, '../../..')
const PYTHON = resolve(REPO_ROOT, '.venv/bin/python')

interface GatewayPaletteMatrixRow {
  background: 'dark' | 'light'
  color_mode: 'ansi256' | 'truecolor'
  skins: GatewaySkin[]
}

const gatewayPaletteMatrix = (): GatewayPaletteMatrixRow[] => {
  const script = `
import json
import tempfile
from pathlib import Path

from tui_gateway.skins import SKIN_SELECTIONS, SkinService

matrix = []
for light in (False, True):
    for truecolor in (False, True):
        env = {
            "RAYGENT_TUI_LIGHT": "1" if light else "0",
            "COLORTERM": "truecolor" if truecolor else "",
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = SkinService(root / "workspace", env=env, state_dir=root / "state")
            service.set_preset("developer")
            matrix.append({
                "background": "light" if light else "dark",
                "color_mode": "truecolor" if truecolor else "ansi256",
                "skins": [service.set_selection(selection)["skin"] for selection in SKIN_SELECTIONS],
            })

print(json.dumps(matrix))
`

  const result = spawnSync(PYTHON, ['-c', script], {
    cwd: REPO_ROOT,
    encoding: 'utf8'
  })

  if (result.status !== 0) {
    throw new Error(`gateway skin fixture failed: ${result.stderr || `exit ${result.status}`}`)
  }

  return JSON.parse(result.stdout) as GatewayPaletteMatrixRow[]
}

const activeRenders: Array<{ cleanup: () => void; unmount: () => void }> = []

afterEach(() => {
  while (activeRenders.length) {
    const instance = activeRenders.pop()!
    instance.unmount()
    instance.cleanup()
  }
})

const renderFixture = async (node: React.ReactNode, columns: number, rows: number) => {
  const stdout = new PassThrough()
  const stdin = new PassThrough()
  const stderr = new PassThrough()
  let captured = ''

  Object.assign(stdout, { columns, isTTY: false, rows })
  Object.assign(stdin, { isTTY: false })
  Object.assign(stderr, { isTTY: false })
  stdout.on('data', chunk => {
    captured += chunk.toString()
  })

  const instance = renderSync(<Box height={rows} width={columns}>{node}</Box>, {
    patchConsole: false,
    stderr: stderr as NodeJS.WriteStream,
    stdin: stdin as NodeJS.ReadStream,
    stdout: stdout as NodeJS.WriteStream
  })

  activeRenders.push(instance)
  await new Promise(resolve => setTimeout(resolve, 5))

  // eslint-disable-next-line no-control-regex
  return captured.replace(/\u001b\[[0-?]*[ -/]*[@-~]/g, '')
}

function SkinSemanticFixture({ label, t }: { label: string; t: Theme }) {
  return (
    <ModalFrame context={`${t.skin.variant} · ${t.skin.color_mode}`} footer="Esc Close" t={t} title={label}>
      <FocusText disabledReason="requires acknowledgement" focused t={t}>
        Developer
      </FocusText>
      <Text color={t.color.muted}>Low contrast detail</Text>
      <Text color={t.color.ok}>Success</Text>
      <Text color={t.color.warn}>Warning</Text>
      <Text color={t.color.error}>Error</Text>
      <Text color={t.color.diffAdded}>Added</Text>
      <Text color={t.color.diffRemoved}>Removed</Text>
    </ModalFrame>
  )
}

describe('deterministic shell fixtures', () => {
  it('renders fixed wordmark and armillary only in the wide-and-tall idle fixture', async () => {
    const wide = await renderFixture(<IdleWorkspace cols={120} rows={40} t={DEFAULT_THEME} />, 120, 40)
    const compact = await renderFixture(<IdleWorkspace cols={80} rows={24} t={DEFAULT_THEME} />, 80, 24)

    expect(wide).toContain('██████╗')
    expect(wide).toContain('⣿')
    expect(compact).toContain('██████╗')
    expect(compact).not.toContain('⣿')
  })

  it('renders one-row identity truth and a stable below-minimum notice', async () => {
    const identity = await renderFixture(
      <IdentityRail
        cols={100}
        cwdLabel="~/repo (main)"
        info={{ model: 'deepseek-v4-pro', runtime_profile: { preset: 'developer' }, skills: {}, tools: {} }}
        onInspect={() => {}}
        sessionTitle="Design pass"
        sid="session-1"
        t={DEFAULT_THEME}
      />,
      100,
      24
    )

    const notice = await renderFixture(<MinimumWidthNotice cols={39} t={DEFAULT_THEME} />, 39, 10)

    expect(identity).toContain('Raygent · Design pass · Developer')
    expect(identity).toContain('~/repo (main) · deepseek v4 pro')
    expect(notice).toContain('terminal too narrow')
    expect(notice).toContain('40 columns required · 39 available')
  })
})

describe('shared surface fixtures', () => {
  it('uses one rounded title-context-body-footer anatomy and explicit disabled reason', async () => {
    const frame = await renderFixture(
      <ModalFrame context="Workspace mutation" footer="Enter Select · Esc Close" t={DEFAULT_THEME} title="Approval" tone="warning">
        <FocusText disabledReason="review every command page first" focused t={DEFAULT_THEME}>
          Allow once
        </FocusText>
      </ModalFrame>,
      72,
      12
    )

    expect(frame).toContain('╭')
    expect(frame).toContain('Approval')
    expect(frame).toContain('Workspace mutation')
    expect(frame).toContain('▌ Allow once · disabled: review every command page first')
    expect(frame).toContain('Enter Select · Esc Close')
    expect(frame).not.toContain('╔')
  })

  it('keeps focus and overflow state legible without inverse or color-only meaning', () => {
    const focused = focusAppearance(DEFAULT_THEME, true)

    expect(focused.marker).toBe('▌')
    expect(focused.backgroundColor).toBe(DEFAULT_THEME.color.selectionBg)
    expect(overflowRailCells(100, 10, 0)).toHaveLength(10)
    expect(overflowRailCells(100, 10, 90)).not.toEqual(overflowRailCells(100, 10, 0))
    expect(overflowRailCells(5, 10, 0)).toEqual([])
  })

  it('keeps the quick-help popover bounded and useful at narrow width', async () => {
    const help = await renderFixture(
      <Box flexDirection="column" height={16} justifyContent="flex-end" position="relative" width={48}>
        <Box height={1} position="relative">
          <HelpHint cols={48} t={DEFAULT_THEME} />
        </Box>
      </Box>,
      48,
      16
    )

    expect(help).toContain('? Quick help')
    expect(help).toContain('Common commands')
    expect(help).toContain('/help Full list · Backspace Close')
    expect(help).not.toContain('/copy')
    expect(help.split('\n').every(line => line.length <= 48)).toBe(true)
  })

  it('renders typed pre-tool activity in the tool group instead of generic Activity', async () => {
    const trail = await renderFixture(
      <ToolTrail busy detailsMode="expanded" t={DEFAULT_THEME} trail={['Reading']} />,
      72,
      10
    )

    expect(trail).toContain('● Reading')
    expect(trail).not.toContain('Activity')
  })
})

describe('gateway palette render matrix', () => {
  it('renders every gateway-owned selector across terminal background and color modes', async () => {
    const matrix = gatewayPaletteMatrix()

    expect(matrix).toHaveLength(4)

    for (const row of matrix) {
      expect(row.skins).toHaveLength(6)

      for (const skin of row.skins) {
        const theme = themeFromSkin(skin)

        const frame = await renderFixture(
          <SkinSemanticFixture label={`${skin.selection} · ${row.background}`} t={theme} />,
          72,
          14
        )

        expect(skin.color_mode).toBe(row.color_mode)
        expect(skin.variant).toBe(
          skin.selection === 'raygent_dark'
            ? 'dark'
            : skin.selection === 'raygent_light'
              ? 'light'
              : row.background
        )
        expect(theme.skin.selection).toBe(skin.selection)
        expect(theme.color.text).not.toBe(theme.color.completionBg)
        expect(theme.color.selectionBg).not.toBe(theme.color.completionBg)
        expect(theme.color.ok).not.toBe(theme.color.error)
        expect(theme.color.diffAdded).not.toBe(theme.color.diffRemoved)
        expect(frame).toContain(`${skin.selection} · ${row.background}`)
        expect(frame).toContain('▌ Developer · disabled: requires acknowledgement')
        expect(frame).toContain('Low contrast detail')
        expect(frame).toContain('Success')
        expect(frame).toContain('Warning')
        expect(frame).toContain('Error')
        expect(frame).toContain('Added')
        expect(frame).toContain('Removed')
      }
    }
  })
})
