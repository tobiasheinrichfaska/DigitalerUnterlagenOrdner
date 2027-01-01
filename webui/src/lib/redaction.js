// Pure logic of the redaction ("Schwärzen") draft in the organizer. No React, no DOM, no bridge.
// A region is a bar in FRACTIONS (0..1) of the VISIBLE page, origin top-left — exactly the wire
// format of CoreApi.redact ([page, x0, y0, x1, y1]). The draft lives only in the UI; nothing is
// stored until the user confirms. `source` says where a bar came from ('manual' = drawn by the
// user, 'pattern' = proposed by the pattern search, see lib/redactionSearch.js).

export const SOURCES = ['manual', 'pattern']
export const MAX_REGIONS = 2000 // same limit as core/redaction.py
export const MIN_SIDE = 0.004 // smaller drags (~2 px on a screen page) are a click, not a bar
export const DEFAULT_BAR = { w: 0.4, h: 0.05 } // bar added by the keyboard button
export const STEP = 0.01 // arrow-key nudge (Alt = fine step)
export const FINE_STEP = 0.001

export const clamp01 = (v) => Math.min(1, Math.max(0, Number.isFinite(v) ? v : 0))

// --- coordinates ----------------------------------------------------------------------------

export function pointToFraction(p, box) {
  if (!box || !(box.width > 0) || !(box.height > 0)) return { x: 0, y: 0 }
  return { x: clamp01((p.x - box.left) / box.width), y: clamp01((p.y - box.top) / box.height) }
}

export function fractionToPoint(f, box) {
  return { x: box.left + f.x * box.width, y: box.top + f.y * box.height }
}

// Ordered, clamped fraction rect from two corner points (pixels) inside the page box.
export function rectFromPoints(a, b, box) {
  const p = pointToFraction(a, box)
  const q = pointToFraction(b, box)
  return { x0: Math.min(p.x, q.x), y0: Math.min(p.y, q.y), x1: Math.max(p.x, q.x), y1: Math.max(p.y, q.y) }
}

export const isUsable = (r) => !!r && r.x1 - r.x0 >= MIN_SIDE && r.y1 - r.y0 >= MIN_SIDE
// MIN_SIDE tells a drag from a click; a search hit in tiny print on a large page may be smaller and
// must not vanish silently.
const hasArea = (r) => r.x1 > r.x0 && r.y1 > r.y0
const keeps = (r, source) => (source === 'pattern' ? hasArea(r) : isUsable(r))

// Percent strings so the bar follows any zoom without recomputing pixels.
export function rectStyle(r) {
  return {
    left: `${r.x0 * 100}%`, top: `${r.y0 * 100}%`,
    width: `${(r.x1 - r.x0) * 100}%`, height: `${(r.y1 - r.y0) * 100}%`,
  }
}

// Move by a fraction delta; the bar keeps its size and stays inside the page.
export function shiftRect(r, dx, dy) {
  const w = r.x1 - r.x0
  const h = r.y1 - r.y0
  const x0 = Math.min(1 - w, Math.max(0, r.x0 + dx))
  const y0 = Math.min(1 - h, Math.max(0, r.y0 + dy))
  return { ...r, x0, y0, x1: x0 + w, y1: y0 + h }
}

// Move the bottom-right corner; never smaller than MIN_SIDE, never outside the page.
export function growRect(r, dx, dy) {
  const x1 = Math.min(1, Math.max(r.x0 + MIN_SIDE, r.x1 + dx))
  const y1 = Math.min(1, Math.max(r.y0 + MIN_SIDE, r.y1 + dy))
  return { ...r, x1, y1 }
}

// --- page ranges ----------------------------------------------------------------------------

// "1-3, 5" -> 0-based sorted unique pages. Errors are codes the UI translates.
export function parsePageRange(text, pageCount) {
  const src = String(text ?? '').trim()
  if (!src) return { ok: false, error: 'empty' }
  const pages = new Set()
  // blanks around a hyphen belong to the range ("1 - 3", "1 -3", "1- 3"), not between two parts
  const tight = src.replace(/\s*([-–])\s*/g, '$1')
  for (const part of tight.split(/[,;]\s*|\s+/).filter(Boolean)) {
    const m = /^(\d+)(?:[-–](\d+))?$/.exec(part)
    if (!m) return { ok: false, error: 'syntax', part }
    const a = Number(m[1])
    const b = m[2] === undefined ? a : Number(m[2])
    if (a < 1 || b < 1 || a > pageCount || b > pageCount) return { ok: false, error: 'range', part }
    if (b < a) return { ok: false, error: 'order', part }
    for (let p = a; p <= b; p++) pages.add(p - 1)
  }
  return { ok: true, pages: [...pages].sort((x, y) => x - y) }
}

// [0,1,2,4] -> "1–3, 5" (1-based, for display)
export function formatPages(pages) {
  const sorted = [...new Set(pages)].sort((a, b) => a - b)
  const out = []
  for (let i = 0; i < sorted.length;) {
    let j = i
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++
    out.push(j > i ? `${sorted[i] + 1}–${sorted[j] + 1}` : `${sorted[i] + 1}`)
    i = j + 1
  }
  return out.join(', ')
}

// --- the draft (reducer with its own undo/redo) ----------------------------------------------

export const emptyDraft = () => ({ regions: [], nextId: 1, past: [], future: [] })

const HISTORY = 100
const commit = (state, regions, nextId = state.nextId) => ({
  regions, nextId, past: [...state.past, state.regions].slice(-HISTORY), future: [],
})

function make(state, rect, source, label, fits = keeps) {
  const src = SOURCES.includes(source) ? source : 'manual'
  if (!rect || !Number.isInteger(rect.page) || rect.page < 0) return null
  const r = { x0: clamp01(Math.min(rect.x0, rect.x1)), y0: clamp01(Math.min(rect.y0, rect.y1)),
    x1: clamp01(Math.max(rect.x0, rect.x1)), y1: clamp01(Math.max(rect.y0, rect.y1)) }
  if (!fits(r, src)) return null
  return { id: `r${state.nextId}`, page: rect.page, ...r, source: src, ...(label ? { label } : {}), ...(rect.match ? { match: rect.match } : {}) }
}

export function draftReducer(state, action) {
  switch (action.type) {
    case 'add': {
      const reg = make(state, action.rect, action.source ?? 'manual', action.label)
      if (!reg || state.regions.length >= MAX_REGIONS) return state
      return commit(state, [...state.regions, reg], state.nextId + 1)
    }
    case 'addMany': { // same bars on several pages / the pattern search
      let id = state.nextId
      const added = []
      for (const rect of action.rects || []) {
        if (state.regions.length + added.length >= MAX_REGIONS) break
        // never a drag: a copy of a tiny search hit is as small as the hit and must not vanish
        const reg = make({ nextId: id }, rect, action.source ?? 'manual', rect.label, hasArea)
        if (reg) { added.push(reg); id++ }
      }
      return added.length ? commit(state, [...state.regions, ...added], id) : state
    }
    case 'replaceSource': { // the pattern search re-runs: swap its bars, keep the rest
      const keep = state.regions.filter((r) => r.source !== action.source)
      let id = state.nextId
      const added = []
      for (const rect of action.rects || []) {
        if (keep.length + added.length >= MAX_REGIONS) break
        const reg = make({ nextId: id }, rect, action.source, rect.label)
        if (reg) { added.push(reg); id++ }
      }
      const next = [...keep, ...added]
      return next.length === state.regions.length && added.length === 0 ? state : commit(state, next, id)
    }
    case 'setMatches': { // tick / untick search hits: the bars of each are exactly its `rects` afterwards
      const items = action.items || []
      const matches = new Set(items.map((i) => i.match))
      const keep = state.regions.filter((r) => !matches.has(r.match))
      let id = state.nextId
      const added = []
      for (const rect of items.flatMap((i) => i.rects)) {
        if (keep.length + added.length >= MAX_REGIONS) break
        const reg = make({ nextId: id }, rect, 'pattern', rect.label)
        if (reg) { added.push(reg); id++ }
      }
      if (!added.length && keep.length === state.regions.length) return state
      return commit(state, [...keep, ...added], id)
    }
    case 'update': { // move / resize committed by the UI (rect in fractions)
      const old = state.regions.find((r) => r.id === action.id)
      if (!old) return state
      const merged = { ...old, ...action.rect }
      // too small to be a bar - unless it was that small before (copy of a tiny hit) and is only moved
      const shrinks = merged.x1 - merged.x0 < old.x1 - old.x0 - 1e-9 || merged.y1 - merged.y0 < old.y1 - old.y0 - 1e-9
      if (!keeps(merged, old.source) && (shrinks || !hasArea(merged))) return state
      if (['x0', 'y0', 'x1', 'y1'].every((k) => Math.abs(merged[k] - old[k]) < 1e-9)) return state // rounding
      return commit(state, state.regions.map((r) => (r.id === action.id ? merged : r)))
    }
    case 'remove': {
      if (!state.regions.some((r) => r.id === action.id)) return state
      return commit(state, state.regions.filter((r) => r.id !== action.id))
    }
    case 'clear':
      return state.regions.length ? commit(state, []) : state
    case 'undo': {
      if (!state.past.length) return state
      const past = state.past.slice(0, -1)
      return { ...state, regions: state.past[state.past.length - 1], past, future: [state.regions, ...state.future] }
    }
    case 'redo': {
      if (!state.future.length) return state
      return { ...state, regions: state.future[0], past: [...state.past, state.regions], future: state.future.slice(1) }
    }
    case 'reset':
      return emptyDraft()
    default:
      return state
  }
}

export const canUndo = (s) => s.past.length > 0
export const canRedo = (s) => s.future.length > 0

// The same bar copied onto other pages (the "Seitenbereich" action); skips its own page.
export function copyToPages(region, pages) {
  return pages.filter((p) => p !== region.page)
    .map((page) => ({ page, x0: region.x0, y0: region.y0, x1: region.x1, y1: region.y1 }))
}

// --- summary + wire ---------------------------------------------------------------------------

export function summarize(regions) {
  const pages = [...new Set(regions.map((r) => r.page))].sort((a, b) => a - b)
  return {
    count: regions.length,
    manual: regions.filter((r) => r.source === 'manual').length,
    pattern: regions.filter((r) => r.source === 'pattern').length,
    pages,
    pageLabel: formatPages(pages),
  }
}

export const toWire = (regions) => regions.map((r) => [r.page, r.x0, r.y0, r.x1, r.y1])

// --- answers of CoreApi.redact ----------------------------------------------------------------

// kind: 'confirm' (needs the dialog; token + warnings), 'done', 'error'. `sentToken` = this call
// already carried a token: a second needs_confirmation then means it expired -> an error, never a loop.
export function interpretResult(resp, { sentToken = false } = {}) {
  if (!resp || typeof resp !== 'object') return { kind: 'error', message: '' }
  if (resp.ok) return { kind: 'done', warnings: Array.isArray(resp.warnings) ? resp.warnings : [], nodeId: resp.node_id ?? null, mode: resp.mode ?? null }
  if (resp.code === 'needs_confirmation' && !sentToken && typeof resp.confirmation === 'string') {
    return { kind: 'confirm', token: resp.confirmation, warnings: Array.isArray(resp.warnings) ? resp.warnings : [] }
  }
  if (resp.code === 'needs_confirmation') return { kind: 'error', code: 'expired', message: '' }
  return { kind: 'error', code: resp.code ?? null, message: String(resp.error ?? '') }
}

export const hasWarning = (warnings, code) => (warnings || []).some((w) => w.code === code)
