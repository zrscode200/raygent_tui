import { useStore } from '@nanostores/react'
import { Box, Text } from '@raygent/ink'

import { useGateway } from '../app/gatewayContext.js'
import type { AppOverlaysProps } from '../app/interfaces.js'
import { $overlayState, activeFloatingOverlayKind, patchOverlayState } from '../app/overlayStore.js'
import { $uiSessionId, $uiTheme } from '../app/uiStore.js'

import { ActiveSessionSwitcher } from './activeSessionSwitcher.js'
import { MaskedPrompt } from './maskedPrompt.js'
import { ModelPicker } from './modelPicker.js'
import { ApprovalPrompt, ClarifyPrompt, ConfirmPrompt } from './prompts.js'
import { ModalFrame, OverflowRail, PopoverFrame } from './surfaces.js'

const COMPLETION_WINDOW = 16

export function PromptZone({
  cols,
  onApprovalChoice,
  onClarifyAnswer,
  onSecretSubmit,
  onSudoSubmit
}: Pick<AppOverlaysProps, 'cols' | 'onApprovalChoice' | 'onClarifyAnswer' | 'onSecretSubmit' | 'onSudoSubmit'>) {
  const overlay = useStore($overlayState)
  const theme = useStore($uiTheme)

  if (overlay.approval) {
    return (
      <Box flexDirection="column" flexShrink={0} paddingX={1} paddingY={1}>
        <ApprovalPrompt cols={cols} onChoice={onApprovalChoice} req={overlay.approval} t={theme} />
      </Box>
    )
  }

  if (overlay.confirm) {
    const req = overlay.confirm

    const onConfirm = () => {
      patchOverlayState({ confirm: null })
      req.onConfirm()
    }

    const onCancel = () => patchOverlayState({ confirm: null })

    return (
      <Box flexDirection="column" flexShrink={0} paddingX={1} paddingY={1}>
        <ConfirmPrompt onCancel={onCancel} onConfirm={onConfirm} req={req} t={theme} />
      </Box>
    )
  }

  if (overlay.clarify) {
    return (
      <Box flexDirection="column" flexShrink={0} paddingX={1} paddingY={1}>
        <ClarifyPrompt
          cols={cols}
          onAnswer={onClarifyAnswer}
          onCancel={() => onClarifyAnswer('')}
          req={overlay.clarify}
          t={theme}
        />
      </Box>
    )
  }

  if (overlay.sudo) {
    return (
      <Box flexDirection="column" flexShrink={0} paddingX={1} paddingY={1}>
        <MaskedPrompt cols={cols} icon="🔐" label="sudo password required" onSubmit={onSudoSubmit} t={theme} />
      </Box>
    )
  }

  if (overlay.secret) {
    return (
      <Box flexDirection="column" flexShrink={0} paddingX={1} paddingY={1}>
        <MaskedPrompt
          cols={cols}
          icon="🔑"
          label={overlay.secret.prompt}
          onSubmit={onSecretSubmit}
          sub={`for ${overlay.secret.envVar}`}
          t={theme}
        />
      </Box>
    )
  }

  return null
}

export function FloatingOverlays({
  cols,
  compIdx,
  completions,
  onActiveSessionSelect,
  onActiveSessionRecover,
  onActiveSessionClose,
  onModelSelect,
  onNewLiveSession,
  onNewPromptSession,
  pagerPageSize
}: Pick<
  AppOverlaysProps,
  | 'cols'
  | 'compIdx'
  | 'completions'
  | 'onActiveSessionSelect'
  | 'onActiveSessionRecover'
  | 'onActiveSessionClose'
  | 'onModelSelect'
  | 'onNewLiveSession'
  | 'onNewPromptSession'
  | 'pagerPageSize'
>) {
  const { gw } = useGateway()
  const overlay = useStore($overlayState)
  const sid = useStore($uiSessionId)
  const theme = useStore($uiTheme)

  const activeFloating = activeFloatingOverlayKind(overlay, completions.length)

  if (!activeFloating) {
    return null
  }

  // Fixed viewport centered on compIdx — previously the slice end was
  // compIdx + 8 so the dropdown grew from 8 rows to 16 as the user scrolled
  // down, bouncing the height on every keystroke.
  const viewportSize = Math.min(COMPLETION_WINDOW, completions.length)

  const start = Math.max(0, Math.min(compIdx - Math.floor(COMPLETION_WINDOW / 2), completions.length - viewportSize))

  return (
    <Box alignItems="flex-start" flexDirection="column" marginBottom={1}>
      {activeFloating === 'sessions' && (
        <ModalFrame context="Live and recoverable sessions" t={theme} title="Sessions">
          <ActiveSessionSwitcher
            currentSessionId={sid}
            embedded
            gw={gw}
            onCancel={() => patchOverlayState({ sessions: false })}
            onClose={onActiveSessionClose}
            onNew={onNewLiveSession}
            onNewPrompt={onNewPromptSession}
            onRecover={onActiveSessionRecover}
            onSelect={onActiveSessionSelect}
            t={theme}
          />
        </ModalFrame>
      )}

      {activeFloating === 'modelPicker' && (
        <ModalFrame context="Session-scoped runtime selection" t={theme} title="Runtime selection">
          <ModelPicker
            gw={gw}
            onCancel={() => patchOverlayState({ modelPicker: false })}
            onSelect={onModelSelect}
            presetOnly={overlay.modelPicker ? overlay.modelPicker.mode === 'presetAgent' : false}
            sessionId={sid}
            t={theme}
          />
        </ModalFrame>
      )}

      {activeFloating === 'pager' && overlay.pager && (
        <ModalFrame
          footer={
            overlay.pager.offset + pagerPageSize < overlay.pager.lines.length
              ? `↑↓/jk line · Enter/Space/PgDn page · b/PgUp back · g/G top/bottom · Esc/q close (${Math.min(overlay.pager.offset + pagerPageSize, overlay.pager.lines.length)}/${overlay.pager.lines.length})`
              : `end · ↑↓/jk · b/PgUp back · g top · Esc/q close (${overlay.pager.lines.length} lines)`
          }
          t={theme}
          title={overlay.pager.title || 'Details'}
        >
          <Box flexDirection="row">
            <Box flexDirection="column" flexGrow={1}>
              {overlay.pager.lines.slice(overlay.pager.offset, overlay.pager.offset + pagerPageSize).map((line, i) => (
                <Text key={i}>{line}</Text>
              ))}
            </Box>
            <OverflowRail
              offset={overlay.pager.offset}
              t={theme}
              total={overlay.pager.lines.length}
              visible={pagerPageSize}
            />
          </Box>
        </ModalFrame>
      )}

      {activeFloating === 'completions' && !!completions.length && (
        <PopoverFrame footer="↑↓ Select · Tab Apply" t={theme} title="Commands">
          <Box flexDirection="row" width={Math.max(28, cols - 6)}>
            <Box flexDirection="column" flexGrow={1}>
              {completions.slice(start, start + viewportSize).map((item, i) => {
                const active = start + i === compIdx

                return (
                  <Box
                    backgroundColor={active ? theme.color.completionCurrentBg : theme.color.completionBg}
                    flexDirection="row"
                    key={`${start + i}:${item.text}:${item.display}:${item.meta ?? ''}`}
                    width="100%"
                  >
                  {/* flexShrink=0 — when meta overflows the row, Ink/Yoga
                      otherwise shaves the last char off the display column
                      (e.g. /goal renders as /goa). */}
                  <Box flexShrink={0}>
                    <Text bold color={theme.color.label}>
                      {active ? `${theme.glyph.focus} ` : '  '}
                      {item.display}
                    </Text>
                  </Box>
                  {item.meta ? (
                    <Text
                      backgroundColor={active ? theme.color.completionMetaCurrentBg : theme.color.completionMetaBg}
                      color={theme.color.muted}
                    >
                      {' '}
                      {item.meta}
                    </Text>
                  ) : null}
                  </Box>
                )
              })}
            </Box>
            <OverflowRail offset={start} t={theme} total={completions.length} visible={viewportSize} />
          </Box>
        </PopoverFrame>
      )}
    </Box>
  )
}
