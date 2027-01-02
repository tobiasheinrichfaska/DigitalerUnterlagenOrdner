// Recursive document-tree view. Click a node to select it (preview); right-click
// for operations via the context menu. Drag a row onto another to move it: top
// quarter = before, bottom = after, middle of a folder = inside. When dropping in
// the "after" gap of a row that is the last child of its folder (i.e. at the
// bottom of a level), a ghost copy of the dragged item is shown at the drop spot;
// slide the cursor left/right to choose the nesting LEVEL (child of the deepest
// folder → … → root). The drop only dispatches a Move/MoveMany — the tree
// re-renders from the core's returned state (no optimistic local mutation).
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useT } from './i18n/LanguageProvider'
import { findNode, isAncestorOf } from './lib/tree'
import { displayName } from './lib/displayName'
import { aggregateStatus, DOT_LABEL } from './lib/status'

const INDENT = 18 // px per nesting level (matches ul padding-left)

const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files')

// optimistic placeholder shown while a dropped file is being imported (a sliding
// progress shimmer on the node itself, replaced by the real node when done). It is
// NOT a valid drop target — dragging over it shows the no-drop cursor (dropEffect 'none'), so
// nothing can be inserted relative to an in-flight import; stopPropagation keeps the parent list
// from accepting it instead. preventDefault is needed: otherwise the browser opens a dropped file
// itself (the drop guard on the window never sees the stopped event).
function PendingRow({ name, depth }) {
  return (
    <li role="none">
      <div className="row pending" style={{ paddingLeft: `${depth * INDENT + 6}px` }}
        onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'none' }}
        onDrop={(e) => { e.preventDefault(); e.stopPropagation() }}>
        <span className="tw-chevron" />
        <span className="name leaf">📄 {name}</span>
      </div>
    </li>
  )
}

function dropZone(e, isFolder) {
  const r = e.currentTarget.getBoundingClientRect()
  const y = e.clientY - r.top
  if (isFolder) {
    if (y < r.height * 0.25) return 'before'
    if (y > r.height * 0.75) return 'after'
    return 'into'
  }
  return y < r.height / 2 ? 'before' : 'after'
}

// R6-A4: a shape per status colour so the dots are distinguishable without colour vision.
const DOT_SHAPE = { red: 'square', yellow: 'triangle', green: 'circle', black: 'diamond' }

function TreeNode({ path, tabStopId, node, parentId, index, depth, isLast, selectedIds, primaryId, primaryIdRef, grabbedId, forceExpand, reorderDisabled, editing, setEditing, onRename, renameTimerRef, onToggleCollapse, onSelect, onContext, onMove, onMoveMany, levelsFor, drag, setDrag, dragLabel, dragIcon, onDropFiles, pending, statusMap, forbidden }) {
  const closed = !forceExpand && node.collapsed
  const [over, setOver] = useState(null) // { zone, target, depth, ghost } | null
  const rowId = useId()
  const rowRef = useRef(null)
  const { t } = useT()

  // Clear the rename timer on unmount so a stale callback never fires for a node
  // that is no longer mounted (e.g. navigated away with ↓ before the 350 ms elapsed).
  useEffect(() => () => clearTimeout(renameTimerRef.current), [renameTimerRef])

  // Move DOM focus to the primary row so the OS context-menu key (▤ Menu / Shift+F10)
  // targets it. A mouse click focuses the tabIndex=-1 row implicitly; keyboard navigation
  // only updated React state, so the context-menu key fired off-target and nothing opened
  // (documented bug). Don't steal focus from an input (rename / search) or an open
  // dialog/menu.
  useEffect(() => {
    if (node.id !== primaryId) return
    const ae = document.activeElement
    if (ae) {
      // grouped by tag an entry has several rows: the one in use keeps the focus
      if (ae.dataset?.node === node.id && ae.dataset.row) return
      const tag = ae.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || ae.isContentEditable) return
      if (ae.closest && ae.closest('[role="dialog"], [role="alertdialog"], [role="menu"]')) return
    }
    const el = rowRef.current
    if (el && ae !== el && !el.contains(ae)) el.focus()
  }, [primaryId, node.id])
  // Carried with the keyboard the entry keeps its id, so nothing above runs: keep it in view here.
  const grabbed = node.id === grabbedId
  useLayoutEffect(() => {
    if (grabbed) rowRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [grabbed, parentId, index])
  // After renaming the edited row takes the focus back, unless the user clicked elsewhere.
  const refocus = useRef(false)
  useLayoutEffect(() => {
    if (editing === rowId || !refocus.current) return
    refocus.current = false
    rowRef.current?.focus({ preventScroll: true })
  }, [editing, rowId])

  const carried = (id) => id === drag || (selectedIds.includes(drag) && selectedIds.includes(id)) // moves itself
  const handleDragOver = (e) => {
    if (reorderDisabled) return // filtered view: positions are virtual, no drops
    const files = hasFiles(e)
    if (!files && (!drag || forbidden(node.id))) {
      // The row itself / a descendant of the dragged node is no drop target. Swallow the
      // event WITHOUT preventDefault: left to bubble, the list-level handler would accept
      // the drop and move the node to the root (R3-UI-1/UI-5).
      if (drag) { e.stopPropagation(); setOver(null) }
      return
    }
    e.preventDefault()
    e.stopPropagation()
    const zone = dropZone(e, node.is_folder && !carried(node.id)) // beside a folder that moves too, never into it
    if (zone !== 'after') { setOver({ zone, files }); return }
    if (node.is_folder && !closed && node.children?.length && !carried(node.id)) {
      // the line below the header of an open folder is above its first entry: that is where it goes
      setOver({ zone: 'after', target: { parentId: node.id, index: 0 }, depth: depth + 1, ghost: false, files })
    } else if (isLast) {
      // bottom of a level → choose the nesting level from the cursor's X, show ghost
      const levels = levelsFor(node.id) // deepest → shallowest
      const treeLeft = e.currentTarget.closest('ul.tree').getBoundingClientRect().left
      const maxD = levels[0]?.depth ?? depth
      const minD = levels[levels.length - 1]?.depth ?? depth
      let d = Math.floor((e.clientX - treeLeft) / INDENT)
      d = Math.max(minD, Math.min(maxD, d))
      const target = levels.find((l) => l.depth === d) || levels[0]
      setOver({ zone: 'after', target, depth: d, ghost: true, files })
    } else {
      setOver({ zone: 'after', target: { parentId, index: index + 1 }, depth, ghost: false, files })
    }
  }

  const handleDrop = (e) => {
    // A forbidden row (itself / inside the dragged node) must swallow the drop, else it
    // bubbles to the list and moves the node to the root (R3-UI-1/UI-5).
    if (drag && forbidden(node.id) && !hasFiles(e)) { e.stopPropagation(); setOver(null); return }
    if (!over) { setOver(null); return }
    const isFile = over.files
    if (!isFile && !drag) { setOver(null); return }
    e.preventDefault()
    e.stopPropagation()
    const files = isFile ? Array.from(e.dataTransfer.files) : null
    const many = !isFile && selectedIds.includes(drag) && selectedIds.length > 1
    const place = (parent, idx) => {
      if (isFile) onDropFiles(files, parent, idx)
      else if (many) onMoveMany(selectedIds, parent, idx)
      else onMove(drag, parent, idx)
    }
    if (over.zone === 'into') place(node.id, null)
    else if (over.zone === 'before') place(parentId, index)
    else if (over.zone === 'after') place(over.target.parentId, over.target.index)
    setOver(null)
    setDrag(null)
  }

  const cls = ['row']
  if (selectedIds.includes(node.id)) cls.push('selected')
  if (node.id === primaryId) cls.push('primary')
  if (grabbed) cls.push('grabbed')
  if (over && (over.zone === 'before' || over.zone === 'into')) cls.push(`drop-${over.zone}`)
  if (over?.zone === 'after' && !over.ghost) cls.push('drop-after')

  // trailing status dots (leaf: own; folder: aggregate) + front "undecided" dot —
  // from the ONE bottom-up pass in Tree (I-5), not a per-row descendant walk.
  const { dots, undecided } = statusMap.get(node.id) || { dots: [], undecided: false }

  return (
    <li role="none">
      <div
        ref={rowRef}
        data-row={rowId}
        data-path={path}
        data-node={node.id}
        className={cls.join(' ')}
        role="treeitem"
        aria-selected={selectedIds.includes(node.id)}
        aria-expanded={node.is_folder ? !closed : undefined}
        aria-level={depth + 1}
        tabIndex={node.id === tabStopId ? 0 : -1}
        style={{ paddingLeft: `${depth * INDENT + 6}px` }}
        draggable={editing !== rowId && !reorderDisabled}
        onDragStart={(e) => { e.stopPropagation(); setDrag(node.id); e.dataTransfer.effectAllowed = 'move' }}
        onDragEnd={() => { setDrag(null); setOver(null) }}
        onDragOver={handleDragOver}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(null) }}
        onDrop={handleDrop}
        onClick={(e) => {
          const mods = { ctrl: e.ctrlKey || e.metaKey, shift: e.shiftKey, path }
          clearTimeout(renameTimerRef.current)
          // click an already-selected single node again → inline rename (Explorer-style);
          // a double-click cancels the pending rename.
          // Only schedule rename when this is a single-node selection (not a multi-select).
          if (!mods.ctrl && !mods.shift && node.id === primaryId && selectedIds.length <= 1) {
            // Store the expected primary id alongside the timer so the callback can
            // verify it is still the primary when it fires (navigation may have moved it).
            onSelect(node, { ...mods, again: true })
            const expected = node.id
            renameTimerRef.current = setTimeout(() => {
              // Re-read the CURRENT primaryId via the ref — arrow-key navigation
              // updates it synchronously (state → re-render → primaryIdRef.current)
              // before this 350ms timer fires.
              if (expected === primaryIdRef.current) setEditing(rowId)
            }, 350)
          } else onSelect(node, mods)
        }}
        onDoubleClick={() => clearTimeout(renameTimerRef.current)}
        onContextMenu={(e) => {
          e.preventDefault()
          // The OS context-menu key (▤ Menu / Shift+F10) fires contextmenu with no real
          // pointer position (0/negative coords). Anchor the menu at the row instead.
          let x = e.clientX, y = e.clientY
          if (x <= 0 && y <= 0) { const r = e.currentTarget.getBoundingClientRect(); x = r.left + 24; y = r.bottom }
          onContext(x, y, node)
        }}
      >
        <span className="alt-slot">
          {undecided && (
            <span
              className="alt-dot"
              title={t('Komprimierung noch nicht entschieden')}
              role="img"
              aria-label={t('Komprimierung noch nicht entschieden')}
            />
          )}
        </span>
        {node.is_folder ? (
          <button className="tw-chevron" tabIndex={-1} disabled={forceExpand /* a view or a carried entry: all open */} title={closed ? t('Aufklappen') : t('Zuklappen')}
            aria-label={closed ? t('Aufklappen') : t('Zuklappen')}
            onClick={(e) => { e.stopPropagation(); onToggleCollapse(node.id) }}>
            {closed ? '▸' : '▾'}
          </button>
        ) : <span className="tw-chevron" />}
        {editing === rowId ? (
          <input className="rename-input" defaultValue={node.name} autoFocus aria-label={t('Umbenennen')}
            onFocus={(e) => e.target.select()}
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => {
              if (!((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's')) e.stopPropagation() // saving: useKeyboard
              if (e.key !== 'Enter' && e.key !== 'Escape') return
              refocus.current = true
              if (e.key === 'Enter') onRename(node.id, e.target.value)
              setEditing(null)
            }}
            onBlur={(e) => { refocus.current ||= !e.relatedTarget; onRename(node.id, e.target.value); setEditing(null) }}
          />
        ) : (
          <span className={node.is_folder ? 'name folder' : 'name leaf'} dir="auto">
            <span aria-hidden="true">{node.is_folder ? '📁' : '📄'}</span> {displayName(t, node.name)}
          </span>
        )}
        {node.tags?.length > 0 && (
          <span className="tw-tags">
            {node.tags.map((tg) => <span key={tg} className="tw-tag">{tg}</span>)}
          </span>
        )}
        {dots.length > 0 && (
          <span className="status-dots">
            {dots.map((c, i) => (
              <span
                key={i}
                className={`sdot ${c}`}
                data-shape={DOT_SHAPE[c]}
                title={t(DOT_LABEL[c])}
                role="img"
                aria-label={t(DOT_LABEL[c])}
              />
            ))}
          </span>
        )}
        {/* ghost preview of where the dragged item will land (bottom drop), at the
            chosen indent level, with the destination named. Absolute → no layout shift. */}
        {over?.zone === 'after' && over.ghost && (
          <div className="drop-ghost" style={{ left: `${over.depth * INDENT + 6}px` }}>
            <span className="drop-ghost-row">{over.files ? t('📥 importieren') : `${dragIcon} ${dragLabel}`}</span>
            <span className="drop-ghost-where">{over.target.parentName ? t('in {target}', { target: over.target.parentName }) : t('oberste Ebene')}</span>
          </div>
        )}
      </div>
      {!closed && (node.children?.length > 0 || pending.some((p) => p.parentId === node.id)) && (
        <ul role="group">
          {node.children?.map((c, i, arr) => (
            <TreeNode tabStopId={tabStopId} key={c.id} path={`${path}/${c.id}`} node={c} parentId={node.id} index={i} depth={depth + 1} isLast={i === arr.length - 1}
              selectedIds={selectedIds} primaryId={primaryId} primaryIdRef={primaryIdRef} grabbedId={grabbedId} forceExpand={forceExpand} reorderDisabled={reorderDisabled}
              editing={editing} setEditing={setEditing} onRename={onRename} renameTimerRef={renameTimerRef} onToggleCollapse={onToggleCollapse}
              onSelect={onSelect} onContext={onContext}
              onMove={onMove} onMoveMany={onMoveMany} levelsFor={levelsFor} drag={drag} setDrag={setDrag}
              dragLabel={dragLabel} dragIcon={dragIcon} onDropFiles={onDropFiles} pending={pending} statusMap={statusMap} forbidden={forbidden} />
          ))}
          {pending.filter((p) => p.parentId === node.id).map((p) => (
            <PendingRow key={p.key} name={p.name} depth={depth + 1} />
          ))}
        </ul>
      )}
    </li>
  )
}

// Deepest ROW on the path to `id` that is actually rendered (a collapsed folder hides its
// subtree), else the first row — so the tree always has exactly one Tab stop.
function visibleTabStop(root, id, forceExpand) {
  const first = root.children?.[0]?.id
  if (!id) return first
  const path = (n) => { // ancestors-first list of nodes from n down to id, or null
    if (n.id === id) return [n]
    for (const c of n.children || []) { const r = path(c); if (r) return [n, ...r] }
    return null
  }
  const p = path(root)
  if (!p) return first
  // outermost collapsed folder above the target hides it; that row is the visible stop
  const hider = !forceExpand && p.slice(1, -1).find((n) => n.collapsed)
  return hider ? hider.id : id
}

export function Tree({ node, selectedIds, primaryId, grabbedId, forceExpand, reorderDisabled = false, renameDisabled = false, onToggleCollapse, onSelect, onContext, onMove, onMoveMany, levelsFor, onRename, onDropFiles, pending = [] }) {
  // `node` is the implicit root container — don't render it; show its children.
  const { t } = useT()
  const [drag, setDrag] = useState(null)
  const [editing, setEditing] = useState(null) // row being inline-renamed (a row, not a node: an entry can be listed twice)
  const renameTimerRef = useRef(0) // shared: click-marked-again schedules a rename
  // whatever the user does next wins over a rename still waiting
  useEffect(() => {
    const cancel = () => clearTimeout(renameTimerRef.current)
    const events = ['keydown', 'mousedown', 'contextmenu']
    events.forEach((name) => window.addEventListener(name, cancel, true))
    return () => events.forEach((name) => window.removeEventListener(name, cancel, true))
  }, [])
  // A ref that always holds the CURRENT primaryId so the rename-timer callback can
  // re-read it at fire-time instead of relying on a stale click-time closure.
  const primaryIdRef = useRef(primaryId)
  // eslint-disable-next-line react-hooks/refs -- intentional: keep ref in sync with the latest prop
  primaryIdRef.current = primaryId
  const many = drag && selectedIds.includes(drag) && selectedIds.length > 1
  const dragNode = drag ? findNode(node, drag) : null
  // I-5: status dots for ALL rows in one bottom-up pass, recomputed only when the
  // (immutable) tree object changes — not per row, not per unrelated re-render.
  const statusMap = useMemo(() => aggregateStatus(node), [node])
  // ids that can't be dropped on: the dragged row itself and anything inside a dragged node
  const dragIds = drag ? (many ? selectedIds : [drag]) : []
  const forbidden = (id) => id === drag || dragIds.some((d) => isAncestorOf(node, d, id))
  // AX-12 / R6-A6: roving tabindex — the primary row (else the first row) is the tree's single Tab stop.
  const tabStopId = visibleTabStop(node, primaryId, forceExpand)
  const dragLabel = many ? t('{n} Einträge', { n: selectedIds.length }) : displayName(t, dragNode?.name ?? '')
  const dragIcon = many ? '🗂' : (dragNode?.is_folder ? '📁' : '📄')

  // F2 renames the primary-selected node inline (a content edit — allowed in views too), never behind a
  // dialog or menu and not while an entry is carried.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'F2' || !primaryId || renameDisabled) return
      const tag = e.target?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.closest?.('[role="menu"]')) return
      e.preventDefault()
      const rows = [...document.querySelectorAll('.tree [data-row]')].filter((el) => el.dataset.node === primaryId)
      const row = rows.find((el) => el.contains(document.activeElement)) ?? rows[0]
      if (row) setEditing(row.dataset.row)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [primaryId, renameDisabled])

  const dropOnRoot = (e) => {
    if (reorderDisabled) return // filtered view: no drops
    if (hasFiles(e)) { e.preventDefault(); e.stopPropagation(); onDropFiles(e.dataTransfer.files, node.id); return } // empty area → root
    if (!drag) return
    e.preventDefault()
    if (many) onMoveMany(selectedIds, node.id, null)
    else onMove(drag, node.id, null)
    setDrag(null)
  }
  return (
    <ul className="tree" role="tree" aria-multiselectable="true" aria-label={t('Dokumentstruktur')} onDragOver={(e) => { if (drag || hasFiles(e)) e.preventDefault() }} onDrop={dropOnRoot}>
      {(node.children ?? []).map((c, i, arr) => (
        <TreeNode tabStopId={tabStopId} key={c.id} path={`/${c.id}`} node={c} parentId={node.id} index={i} depth={0} isLast={i === arr.length - 1}
          selectedIds={selectedIds} primaryId={primaryId} primaryIdRef={primaryIdRef} grabbedId={grabbedId} forceExpand={forceExpand} reorderDisabled={reorderDisabled}
          editing={editing} setEditing={setEditing} onRename={onRename} renameTimerRef={renameTimerRef} onToggleCollapse={onToggleCollapse}
          onSelect={onSelect} onContext={onContext}
          onMove={onMove} onMoveMany={onMoveMany} levelsFor={levelsFor} drag={drag} setDrag={setDrag}
          dragLabel={dragLabel} dragIcon={dragIcon} onDropFiles={onDropFiles} pending={pending} statusMap={statusMap} forbidden={forbidden} />
      ))}
      {pending.filter((p) => p.parentId === node.id).map((p) => (
        <PendingRow key={p.key} name={p.name} depth={0} />
      ))}
    </ul>
  )
}
