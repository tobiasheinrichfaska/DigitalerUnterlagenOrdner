// Pure logic of the pattern search in the redaction mode: what CoreApi.find_redaction_matches answers,
// and one reducer over draft + search so that a late answer can never enter a newer draft. The hit
// texts live only in this state (memory of the page); nothing stores or logs them.
import { draftReducer, emptyDraft } from './redaction'

export const idleSearch = () => ({ status: 'idle', run: null, hits: [], outside: [], warnings: [], error: '' })
export const emptyState = () => ({ draft: emptyDraft(), search: idleSearch() })

// The core answers one entry per RECTANGLE; a hit that wraps over lines shares its `match` number.
// `run` makes the keys unique per search, so bars restored by undo never belong to a newer hit.
export function hitsFromMatches(matches, run) {
  const byKey = new Map()
  for (const m of Array.isArray(matches) ? matches : []) {
    const r = m?.region
    if (!r || !Number.isInteger(r.page)) continue
    const key = `s${run}-${m.match}`
    if (!byKey.has(key)) {
      byKey.set(key, { key, page: r.page, pattern: m.pattern, label: m.label, text: m.text,
        confidence: m.confidence, partial: !!m.partial, rects: [] })
    }
    byKey.get(key).rects.push({ page: r.page, x0: r.x0, y0: r.y0, x1: r.x1, y1: r.y1 })
  }
  return [...byKey.values()]
}

export const rectsOfHit = (hit) => hit.rects.map((r) => ({ ...r, match: hit.key, label: hit.label }))

export function interpretSearch(resp, run) {
  if (!resp?.ok) return { ok: false, message: String(resp?.error ?? '') }
  if (!Array.isArray(resp.matches)) return { ok: false, message: '' }
  return {
    ok: true,
    hits: hitsFromMatches(resp.matches, run),
    outside: Array.isArray(resp.outside_visible) ? resp.outside_visible : [],
    warnings: Array.isArray(resp.warnings) ? resp.warnings : [],
  }
}

// 'all' | 'some' | 'none' of the hit's rectangles are bars of the draft.
export function hitState(regions, hit) {
  const n = regions.filter((r) => r.match === hit.key).length
  if (!n) return 'none'
  return n >= hit.rects.length ? 'all' : 'some'
}

const isCurrent = (search, run) => search.status === 'running' && search.run === run

export function redactionReducer(state, action) {
  switch (action.type) {
    case 'searchStart': // the earlier result stays on screen until the new one is here
      return { ...state, search: { ...state.search, status: 'running', run: action.run, error: '' } }
    case 'searchDone': {
      if (!isCurrent(state.search, action.run)) return state
      const { hits, outside, warnings } = action.found
      const draft = draftReducer(state.draft, { type: 'replaceSource', source: 'pattern', rects: hits.flatMap(rectsOfHit) })
      return { draft, search: { status: 'done', run: action.run, hits, outside, warnings, error: '' } }
    }
    case 'searchFailed':
      if (!isCurrent(state.search, action.run)) return state
      return { ...state, search: { ...state.search, status: 'error', error: action.message } }
    case 'geometry': // the pages changed: bars and hits no longer sit on the text
      return {
        draft: emptyDraft(),
        search: state.search.status === 'idle' ? state.search : { ...idleSearch(), status: 'stale' },
      }
    case 'reset':
      return emptyState()
    default: {
      const draft = draftReducer(state.draft, action)
      return draft === state.draft ? state : { ...state, draft }
    }
  }
}
