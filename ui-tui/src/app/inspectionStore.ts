import { atom } from 'nanostores'
import { useSyncExternalStore } from 'react'

import type { InspectionRow } from '../domain/inspection.js'

export interface InspectionState {
  active: boolean
  open: Record<string, boolean>
  rows: InspectionRow[]
  selectedId: null | string
}

const initialState = (): InspectionState => ({
  active: false,
  open: {},
  rows: [],
  selectedId: null
})

export const $inspectionState = atom<InspectionState>(initialState())

export const getInspectionState = () => $inspectionState.get()

const subscribeInspectionOpen = (callback: () => void) => {
  let previous = $inspectionState.get().open

  return $inspectionState.listen(state => {
    if (state.open === previous) {
      return
    }

    previous = state.open
    callback()
  })
}

export const useInspectionOpen = () =>
  useSyncExternalStore(
    subscribeInspectionOpen,
    () => $inspectionState.get().open,
    () => $inspectionState.get().open
  )

const sameRows = (left: readonly InspectionRow[], right: readonly InspectionRow[]) =>
  left.length === right.length &&
  left.every(
    (row, index) =>
      row.id === right[index]?.id &&
      row.kind === right[index]?.kind &&
      row.messageIndex === right[index]?.messageIndex &&
      row.parentId === right[index]?.parentId
  )

export const syncInspectionRows = (rows: InspectionRow[]) => {
  const current = $inspectionState.get()

  if (sameRows(current.rows, rows)) {
    return
  }

  const oldIndex = current.rows.findIndex(row => row.id === current.selectedId)

  const selectedId =
    current.selectedId === null
      ? null
      : rows.some(row => row.id === current.selectedId)
        ? current.selectedId
        : rows.length
          ? rows[Math.min(Math.max(0, oldIndex), rows.length - 1)]!.id
          : null

  $inspectionState.set({
    ...current,
    active: current.active && rows.length > 0,
    rows,
    selectedId
  })
}

const revealParent = (state: InspectionState, row: InspectionRow) =>
  row.parentId ? { ...state.open, [row.parentId]: true } : state.open

export const activateInspection = (): InspectionRow | null => {
  const current = $inspectionState.get()

  if (!current.rows.length) {
    return null
  }

  const selected = current.rows.find(row => row.id === current.selectedId) ?? current.rows.at(-1)!

  $inspectionState.set({
    ...current,
    active: true,
    open: revealParent(current, selected),
    selectedId: selected.id
  })

  return selected
}

export const exitInspection = () => {
  const current = $inspectionState.get()

  if (current.active) {
    $inspectionState.set({ ...current, active: false })
  }
}

export const moveInspectionSelection = (delta: -1 | 1): InspectionRow | null => {
  const current = $inspectionState.get()

  if (!current.active || !current.rows.length) {
    return null
  }

  const currentIndex = current.rows.findIndex(row => row.id === current.selectedId)
  const index = Math.max(0, Math.min((currentIndex < 0 ? current.rows.length - 1 : currentIndex) + delta, current.rows.length - 1))
  const selected = current.rows[index]!

  $inspectionState.set({
    ...current,
    open: revealParent(current, selected),
    selectedId: selected.id
  })

  return selected
}

export const setInspectionRowOpen = (id: string, open: boolean) => {
  const current = $inspectionState.get()

  if (current.open[id] === open) {
    return
  }

  $inspectionState.set({ ...current, open: { ...current.open, [id]: open } })
}

export const toggleInspectionRow = (id: string) => {
  const current = $inspectionState.get()

  $inspectionState.set({
    ...current,
    open: { ...current.open, [id]: !(current.open[id] ?? false) }
  })
}

export const toggleSelectedInspectionRow = () => {
  const current = $inspectionState.get()

  if (current.active && current.selectedId) {
    toggleInspectionRow(current.selectedId)
  }
}

export const resetInspectionState = () => $inspectionState.set(initialState())
