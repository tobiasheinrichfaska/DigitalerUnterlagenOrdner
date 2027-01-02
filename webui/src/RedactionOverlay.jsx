// Drawing layer over ONE preview page in redaction mode. Everything is in fractions of the page
// box (so zoom, scroll and the page's aspect ratio never matter): the box is measured live, also
// during a drag, because the page may scroll under the pointer. Mouse/pen/touch: drag on empty page = new bar, drag a bar = move it. Keyboard
// (a11y): every bar is focusable — arrows move (Alt = fine), Shift+arrows resize, Delete removes,
// Esc deselects, Ctrl+Z/Y undo/redo.
import { useRef, useState, useEffect } from 'react'
import { useT } from './i18n/LanguageProvider'
import {
  rectFromPoints, rectStyle, shiftRect, growRect, isUsable, STEP, FINE_STEP,
} from './lib/redaction'

const show = (el) => el?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
const KEY_DELTA = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }

function Bar({ region, index, rect, selected, focus, onFocused, ops }) {
  const { t } = useT()
  const ref = useRef(null)
  useEffect(() => {
    if (!focus) return
    const el = ref.current
    el?.focus()
    show(el) // focus() leaves a bar cut off at the side
    onFocused?.()
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps
  const keyed = useRef(false) // the view follows a bar moved with the keys
  useEffect(() => {
    if (keyed.current) show(ref.current)
    keyed.current = false
  }, [region])

  const onKeyDown = (e) => {
    const mod = e.ctrlKey || e.metaKey
    const k = e.key
    if (mod && k.toLowerCase() === 'z') { e.preventDefault(); e.stopPropagation(); (e.shiftKey ? ops.redo : ops.undo)(); return }
    if (mod && k.toLowerCase() === 'y') { e.preventDefault(); e.stopPropagation(); ops.redo(); return }
    if (KEY_DELTA[k]) {
      e.preventDefault(); e.stopPropagation()
      const step = e.altKey ? FINE_STEP : STEP
      const [dx, dy] = KEY_DELTA[k]
      const next = e.shiftKey ? growRect(region, dx * step, dy * step) : shiftRect(region, dx * step, dy * step)
      keyed.current = true
      ops.update(region.id, { x0: next.x0, y0: next.y0, x1: next.x1, y1: next.y1 })
      return
    }
    if (k === 'Delete' || k === 'Backspace') { e.preventDefault(); e.stopPropagation(); ops.remove(region.id); return }
    if (k === 'Enter' || k === ' ') { e.preventDefault(); e.stopPropagation(); ops.select(region.id); return }
    if (k === 'Escape') { e.preventDefault(); e.stopPropagation(); ops.select(null) }
  }

  return (
    <div
      ref={ref}
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      data-testid="redact-bar"
      data-region-id={region.id}
      aria-label={region.source === 'pattern'
        ? t('Vorschlagsbalken {n} auf Seite {page}', { n: index + 1, page: region.page + 1 })
        : t('Schwärzbalken {n} auf Seite {page}', { n: index + 1, page: region.page + 1 })}
      title={region.label ? t(region.label) : undefined}
      className={`redact-bar${selected ? ' selected' : ''}${region.source === 'pattern' ? ' pattern' : ''}`}
      style={rectStyle(rect)}
      onKeyDown={onKeyDown}
      onFocus={() => ops.select(region.id)}
      onPointerDown={(e) => ops.startMove(e, region)}
    />
  )
}

// `drawable`: false while the page image is still a skeleton — the user cannot see what a bar would
// cover there, so drawing is refused (existing bars stay visible and editable).
export function RedactionOverlay({ page, regions, allRegions, selectedId, focusId, ops, drawable = true }) {
  const { t } = useT()
  const rootRef = useRef(null)
  const [gesture, setGesture] = useState(null) // {kind:'draw'|'move', a, b, id?, box, start?}

  const pageBox = () => {
    const b = rootRef.current.getBoundingClientRect()
    return { left: b.left, top: b.top, width: b.width, height: b.height }
  }

  const begin = (e, extra) => {
    const el = rootRef.current
    if (!el) return null
    el.setPointerCapture?.(e.pointerId)
    return { box: pageBox(), a: { x: e.clientX, y: e.clientY }, b: { x: e.clientX, y: e.clientY }, ...extra }
  }

  const onPointerDown = (e) => {
    if (e.button !== 0 && e.pointerType === 'mouse') return
    if (e.target !== rootRef.current) return // bars start their own gesture
    if (!drawable) return
    e.preventDefault()
    ops.select(null)
    setGesture(begin(e, { kind: 'draw' }))
  }

  const startMove = (e, region) => {
    if (e.button !== 0 && e.pointerType === 'mouse') return
    e.stopPropagation()
    if (ops.locked) return // the draft is frozen while a redaction runs
    ops.select(region.id)
    setGesture(begin(e, { kind: 'move', id: region.id, start: region }))
  }

  // The gesture with the pointer where it is now; its start stays on the same spot of the PAGE.
  const track = (g, e) => {
    const box = pageBox()
    const a = {
      x: box.left + (g.a.x - g.box.left) * (box.width / (g.box.width || 1)),
      y: box.top + (g.a.y - g.box.top) * (box.height / (g.box.height || 1)),
    }
    return { ...g, box, a, b: { x: e.clientX, y: e.clientY } }
  }

  const onPointerMove = (e) => {
    if (gesture) setGesture(track(gesture, e))
  }

  const finish = (e, cancel) => {
    if (!gesture) return
    rootRef.current?.releasePointerCapture?.(e.pointerId)
    const g = track(gesture, e)
    setGesture(null)
    if (cancel) return
    if (g.kind === 'draw') {
      const r = rectFromPoints(g.a, g.b, g.box)
      if (isUsable(r)) ops.add(page, r)
      else if (g.a.x !== g.b.x || g.a.y !== g.b.y) ops.tooSmall()
    } else {
      const dx = (g.b.x - g.a.x) / (g.box.width || 1)
      const dy = (g.b.y - g.a.y) / (g.box.height || 1)
      const moved = shiftRect(g.start, dx, dy)
      ops.update(g.id, { x0: moved.x0, y0: moved.y0, x1: moved.x1, y1: moved.y1 })
    }
  }

  // transient rectangle while dragging (committed on release)
  let ghost = null
  let moving = null
  if (gesture?.kind === 'draw') ghost = rectFromPoints(gesture.a, gesture.b, gesture.box)
  if (gesture?.kind === 'move') {
    const dx = (gesture.b.x - gesture.a.x) / (gesture.box.width || 1)
    const dy = (gesture.b.y - gesture.a.y) / (gesture.box.height || 1)
    moving = { id: gesture.id, rect: shiftRect(gesture.start, dx, dy) }
  }

  return (
    <div
      ref={rootRef}
      className="redact-overlay"
      data-testid="redact-overlay"
      data-page={page}
      aria-label={t('Schwärzfläche Seite {n}', { n: page + 1 })}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={(e) => finish(e, false)}
      onPointerCancel={(e) => finish(e, true)}
    >
      {regions.map((r) => (
        <Bar
          key={r.id}
          region={r}
          index={allRegions.indexOf(r)}
          rect={moving && moving.id === r.id ? moving.rect : r}
          selected={r.id === selectedId}
          focus={r.id === focusId}
          onFocused={ops.clearFocus}
          ops={{ ...ops, startMove }}
        />
      ))}
      {ghost && <div className="redact-bar ghost" style={rectStyle(ghost)} aria-hidden="true" />}
    </div>
  )
}
