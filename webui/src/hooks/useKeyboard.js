import { useLayoutEffect, useRef } from 'react'
import { findNode, findParent } from '../lib/tree'
import { visibleOrder, navStepEntry, moveTarget, applyMove, locate, moveManyDrop } from '../lib/treeNav'

// Global keyboard: arrow navigation, Insert carry-move (optical grab → drop, one
// undoable Move), and Ctrl shortcuts (save/open/export/new-window/undo/redo/delete).
// Ignored while typing in a text field. Re-binds each render to close over
// current state/handlers.
const NAV_KEYS = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End'])
const OWN_KEYS_REGION = '[role="region"], [role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], [role="textbox"], [contenteditable="true"]'

export function useKeyboard({
  enabled, reorderEnabled = true, tree, selected, selectedIds, grab, setGrab, select, dispatch,
  moveMany, setCollapsedFor, saveFile, openFile, exportPdf, newWindow, undo, redo,
  deleteSelection, canUndo, canRedo,
  // filtered/grouped view: `tree` is the DISPLAYED tree (folders always expanded); `skipId`
  // marks synthetic rows (group-by-tag folders) that arrow navigation must not stop on
  viewActive = false, skipId = null,
  // redaction mode: Delete/arrows/Insert never act on the tree (a stray Delete would remove the very
  // entry being redacted, an arrow would switch the entry and drop the draft)
  redactionActive = false, redactionUndo = null, redactionRedo = null,
  // modal/menu flags: shortcuts must be OFF while any overlay is open
  saveAskOpen = false, exportAskOpen = false, helpOpen = false, menuOpen = false, datevFileOpen = false, overwriteAskOpen = false, redactDialogOpen = false,
}) {
  // Row the last arrow step landed on: a leaf listed under several groups has one id but
  // several rows, so the id alone can't say which one we are on (would ping-pong).
  const navRow = useRef(null)
  const dropNow = useRef(null)
  const calls = useRef(0)
  // a clicked row is the one the arrows go on from (grouped by tag an entry has several)
  useLayoutEffect(() => { // the keys always act on what is on the screen
    const onDown = (e) => {
      const row = e.target?.closest?.('[data-path]')
      if (row && e.button === 0) navRow.current = { id: row.dataset.node, key: row.dataset.path }
    }
    window.addEventListener('mousedown', onDown)
    return () => window.removeEventListener('mousedown', onDown)
  }, [])
  // layout effect: bound together with the paint, so a key pressed right then is not lost
  useLayoutEffect(() => {
    dropNow.current = null
    // Disable all shortcuts while any modal dialog or context menu is open so that
    // e.g. pressing Delete or Ctrl+S inside a dialog does not trigger tree actions.
    if (!enabled || saveAskOpen || exportAskOpen || helpOpen || menuOpen || datevFileOpen || overwriteAskOpen || redactDialogOpen) return undefined
    // `next` runs once the window shows the new order.
    const drop = (next = null) => {
      // A multi-selection carries the whole block: the primary moved optically,
      // the rest follow on drop via one MoveMany. A single node → one Move.
      let moved
      if (grab.ids && grab.ids.length > 1 && moveMany) {
        const slot = moveManyDrop(tree, grab.tree, grab.ids, grab.id)
        if (slot) moved = moveMany(grab.ids, slot.parentId, slot.index)
      } else {
        const from = locate(tree, grab.id)
        const to = locate(grab.tree, grab.id)
        if (to && (!from || from.parentId !== to.parentId || from.index !== to.index)) {
          moved = dispatch({ type: 'Move', node_id: grab.id, new_parent_id: to.parentId, index: to.index })
        }
      }
      setGrab(null)
      // Until the answer is here the list shows the old order (and has scrolled there).
      const dropped = `/${grab.id}`
      Promise.resolve(moved).then(() => requestAnimationFrame(() => setTimeout(() => {
        const at = [...document.querySelectorAll('[data-path]')].find((r) => r.dataset.path.endsWith(dropped))
        at?.scrollIntoView?.({ block: 'nearest' })
        next?.()
      })))
    }
    const onKey = (e) => {
      const tag = e.target?.tagName
      // Text fields keep every key but Ctrl+S. A checkbox, slider or select takes no text: it keeps its own keys,
      // but Ctrl+S / Ctrl+Z & co. work there as everywhere else.
      const control = tag === 'SELECT' || (tag === 'INPUT' && /^(checkbox|radio|range|button)$/.test(e.target.type))
      if (tag === 'TEXTAREA' || (tag === 'INPUT' && !control)) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== 's') return
        e.preventDefault()
        if (e.repeat) return
        const field = e.target
        field.blur() // takes over what is being typed, as a click on the save button does
        window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true }))
        setTimeout(() => { if (field.isConnected && document.activeElement === document.body) field.focus() })
        return
      }
      if (control && (!(e.ctrlKey || e.metaKey) || NAV_KEYS.has(e.key) || e.key === 'Delete' || e.key === 'Insert')) return
      // R6-A3: a key already handled by a widget (roving menu focus) is not ours; Delete/arrows
      // typed on a button or inside a menu belong to that control (tree rows/chevrons excepted).
      if (e.defaultPrevented) return
      if (/^(Delete|Arrow(Up|Down|Left|Right))$/.test(e.key)) {
        const el = e.target
        if (el?.closest?.('[role="menu"], [role="menuitem"]')) return
        if (el?.closest?.('button') && !el.closest('[role="tree"]')) return
      }
      const mod = e.ctrlKey || e.metaKey
      const k = e.key.toLowerCase()
      if (redactionActive && (e.key === 'Insert' || e.key === 'Delete' || NAV_KEYS.has(e.key))) return
      // Ctrl+Z / Ctrl+Y in redaction mode belong to the bars: a document undo there would turn or
      // replace the entry under the draft (its bars then vanish)
      if (redactionActive && mod && (k === 'z' || k === 'y')) {
        e.preventDefault()
        if (k === 'y' || e.shiftKey) redactionRedo?.(); else redactionUndo?.()
        return
      }

      // Insert = grab / drop (carry-move). The carry is optical (grab.tree) until
      // dropped; dropping commits a single Move only if the position changed.
      // Disabled while a filtered view is active (positions are virtual there).
      if (e.key === 'Insert') {
        e.preventDefault()
        if (!reorderEnabled) return
        if (grab) {
          drop()
        } else if (selected && tree) {
          setGrab({ id: selected.id, ids: selectedIds, tree })
        }
        return
      }
      // While carrying: arrows move optically; Esc cancels (reverts); swallow the rest.
      if (grab) {
        // Saving and exporting mean what is shown: drop first, then the same key again.
        if (mod && (k === 's' || k === 'e')) {
          e.preventDefault()
          drop(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: e.key, ctrlKey: true })))
          return
        }
        if (e.key === 'Escape') { e.preventDefault(); setGrab(null); return }
        const dir = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }[e.key]
        if (dir) {
          e.preventDefault()
          const t = moveTarget(grab.tree, grab.id, dir)
          if (t) setGrab({ ...grab, tree: applyMove(grab.tree, grab.id, t.new_parent_id, t.index) })
        }
        return
      }
      // Navigation (not carrying)
      // R10-3: scroll/navigation keys belong to a focused scroll region, dialog or menu
      // (e.g. the preview) — never hijack them for tree selection.
      if (NAV_KEYS.has(e.key) && e.target?.closest?.(OWN_KEYS_REGION)) return
      // Grouped by tag an entry has several rows: every step starts at the one we are on and
      // focuses (and scrolls to) the one that is meant.
      const rows = () => visibleOrder(tree, { ignoreCollapsed: viewActive }).filter((en) => !(skipId && skipId(en.id)))
      const fromKey = navRow.current && navRow.current.id === selected?.id ? navRow.current.key : null
      const goTo = (row) => {
        const node = row && findNode(tree, row.id)
        if (!node) return
        navRow.current = { id: row.id, key: row.key }
        ;[...document.querySelectorAll('[data-path]')].find((r) => r.dataset.path === row.key)?.focus()
        select(node, { path: row.key })
      }
      const here = (order) => order.find((r) => r.key === fromKey) ?? order.find((r) => r.id === selected?.id)
      if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && tree) {
        e.preventDefault()
        const order = rows()
        goTo(selected ? navStepEntry(order, selected.id, e.key === 'ArrowUp' ? 'up' : 'down', fromKey) : order[0])
        return
      }
      if (e.key === 'ArrowRight' && selected?.is_folder && tree) {
        e.preventDefault()
        const n = findNode(tree, selected.id)
        if (n?.collapsed && !viewActive) setCollapsedFor(selected.id, false)
        else {
          const order = rows()
          const row = here(order)
          goTo(row && order.find((r) => r.key.startsWith(`${row.key}/`)))
        }
        return
      }
      if (e.key === 'ArrowLeft' && tree) {
        e.preventDefault()
        const n = selected && findNode(tree, selected.id)
        if (n?.is_folder && !n.collapsed && !viewActive) { setCollapsedFor(selected.id, true); return }
        const order = rows()
        const row = here(order)
        if (row) { goTo(order.find((r) => r.key === row.key.slice(0, row.key.lastIndexOf('/')))); return }
        const p = selected && findParent(tree, selected.id) // hidden in a closed folder
        if (p && p.id !== tree.id) select(p)
        return
      }
      if (mod && k === 's') { e.preventDefault(); if (!e.repeat) saveFile() }
      else if (mod && k === 'o') { e.preventDefault(); openFile() }
      // Ctrl+E: mirrors the toolbar button — export the selection when present,
      // otherwise export the whole document (null). Keeps keyboard and mouse consistent.
      else if (mod && k === 'e') { e.preventDefault(); exportPdf(selectedIds.length ? selectedIds : null) }
      else if (mod && k === 'n') { e.preventDefault(); newWindow() }
      else if (mod && k === 'z' && e.shiftKey) { e.preventDefault(); if (canRedo) redo() }
      else if (mod && k === 'y') { e.preventDefault(); if (canRedo) redo() }
      else if (mod && k === 'z') { e.preventDefault(); if (canUndo) undo() }
      else if (k === 'delete' && reorderEnabled && (selectedIds.length || selected)) { e.preventDefault(); deleteSelection() }
    }
    // A button outside the tree works on the document (save, export, DATEV, undo …): the carried
    // entry lands where it is shown, otherwise the file would hold another order than the window.
    // The click is held back and repeated after the drop, so that it works on the new order.
    const onButton = (e) => {
      const button = grab && e.target?.closest?.('button')
      if (!button || button.closest('[role="tree"], .status-bar')) return // closing a message changes no document
      e.preventDefault()
      e.stopPropagation()
      drop(() => button.click())
    }
    dropNow.current = grab ? drop : null
    window.addEventListener('keydown', onKey)
    window.addEventListener('click', onButton, true)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('click', onButton, true)
    }
  })
  /** Runs `next` on the order shown: an entry still carried is dropped first. */
  return (next) => {
    const call = ++calls.current
    const run = () => { if (call === calls.current) next() } // a later click wins over one still waiting
    if (dropNow.current) dropNow.current(run); else run()
  }
}
