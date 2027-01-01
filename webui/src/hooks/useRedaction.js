// Redaction mode of the organizer: the draft (bars) lives ONLY here, nothing reaches the core until
// the user confirms. Flow: start(mode) -> core.redact; 'replace' first answers needs_confirmation
// with a token + the warnings -> dialog -> confirm() repeats the call with the token.
import { useReducer, useState, useCallback, useRef } from 'react'
import { core } from '../lib/core'
import { redactionReducer, emptyState, interpretSearch } from '../lib/redactionSearch'
import { usePatternCatalog } from './usePatternCatalog'
import {
  interpretResult, toWire, summarize, canUndo, canRedo,
  parsePageRange, copyToPages, DEFAULT_BAR, MAX_REGIONS,
} from '../lib/redaction'

// `watchDocument()` is called when a redaction starts and answers an async check: does the window still
// show the same document? (A file being opened may replace it while the call runs.)
// `confirmDiscard()` asks the user before a draft that was never applied is thrown away (true = discard).
export function useRedaction({ session, selected, run, afterChange, onCopyDone, confirmDiscard, onSettled, watchDocument }) {
  const [mode, setMode] = useState(null) // { nodeId } while the mode is on
  const [{ draft, search }, dispatchDraft] = useReducer(redactionReducer, undefined, emptyState)
  const catalog = usePatternCatalog()
  const runRef = useRef(0) // numbers the searches; only the latest one may answer
  const [chosenBar, setSelectedBar] = useState(null)
  const selectedBar = draft.regions.some((r) => r.id === chosenBar) ? chosenBar : null // undone = not there to act on
  const [focusBar, setFocusBar] = useState(null)
  const [rasterizeAll, setRasterizeAll] = useState(false)
  const [ask, setAsk] = useState(null) // { mode, token, warnings } confirmation dialog
  const [result, setResult] = useState(null) // { ok, mode, warnings, message, code }
  const [hint, setHint] = useState('') // short status line in the panel (polite live region)
  const [working, setWorking] = useState(false)

  const leave = useCallback(() => {
    setMode(null); setAsk(null); setSelectedBar(null); setFocusBar(null); setHint('')
    setRasterizeAll(false)
    dispatchDraft({ type: 'reset' })
  }, [])

  // Selecting another entry (or none) ends the mode and drops the draft — adjusting state during
  // render is the supported pattern for "derive from props".
  if (mode && selected?.id !== mode.nodeId) leave()

  const active = !!mode && !!selected && selected.id === mode.nodeId && !selected.is_folder
  const hasDraft = !!mode && draft.regions.length > 0

  // Leaving by the user's own action: an unapplied draft is only dropped after asking.
  const leaveAsking = useCallback(() => {
    if (working) return false // the running call ends the mode itself
    if (hasDraft && confirmDiscard && !confirmDiscard()) return false
    leave()
    return true
  }, [hasDraft, confirmDiscard, leave, working])

  const loadPatterns = catalog.load
  const enter = useCallback((node) => {
    if (!node || node.is_folder) return
    dispatchDraft({ type: 'reset' })
    setMode({ nodeId: node.id, geom: null }); setSelectedBar(null); setFocusBar(null); setHint(''); setResult(null)
    setRasterizeAll(false) // a copy ends the mode without leave(): the box must not carry over (audit round 12)
    loadPatterns()
  }, [loadPatterns])

  // The preview reports the page geometry of the node; a change (rotate, undo of a rotate, another
  // page count) makes the drawn bars wrong, so they are dropped — and the user is told.
  const onGeometry = useCallback((nodeId, key) => {
    if (!mode || mode.nodeId !== nodeId) return
    if (mode.geom === key) return
    setMode({ ...mode, geom: key })
    if (mode.geom !== null) {
      // told only when bars were really dropped (after a replace the new bytes change it with none left)
      const hadBars = draft.regions.length > 0
      dispatchDraft({ type: 'geometry' }); setSelectedBar(null)
      if (hadBars) setHint('geometry')
      // an open question about these bars would read „0 Balken …“: close it and say why (audit round 12)
      if (hadBars && ask) {
        setAsk(null)
        setResult({ ok: false, mode: ask.mode, code: 'draft_gone', message: '', name: selected?.name })
      }
    }
  }, [mode, draft.regions.length, ask, selected])

  const full = draft.regions.length >= MAX_REGIONS
  // While a redaction runs the draft is frozen: a bar drawn now would vanish silently when the call ends.
  const add = useCallback((page, rect) => {
    if (working) return
    if (full) { setHint('limit'); return }
    dispatchDraft({ type: 'add', rect: { page, ...rect } })
    setHint('')
  }, [working, full])

  const addDefaultBar = useCallback((page) => {
    if (working) return
    if (full) { setHint('limit'); return }
    const onPage = draft.regions.filter((r) => r.page === page).length
    const y0 = Math.min(0.9, 0.1 + 0.07 * (onPage % 12))
    const x0 = (1 - DEFAULT_BAR.w) / 2
    dispatchDraft({ type: 'add', rect: { page, x0, y0, x1: x0 + DEFAULT_BAR.w, y1: y0 + DEFAULT_BAR.h } })
    setFocusBar(`r${draft.nextId}`)
    setSelectedBar(`r${draft.nextId}`)
    setHint('')
  }, [draft, working, full])

  const tooSmall = useCallback(() => setHint('small'), [])
  const update = useCallback((id, rect) => { if (!working) dispatchDraft({ type: 'update', id, rect }) }, [working])
  const remove = useCallback((id) => {
    if (working) return
    dispatchDraft({ type: 'remove', id })
    setSelectedBar((cur) => (cur === id ? null : cur))
  }, [working])
  const undo = useCallback(() => { if (!working) dispatchDraft({ type: 'undo' }) }, [working])
  const redo = useCallback(() => { if (!working) dispatchDraft({ type: 'redo' }) }, [working])
  const clear = useCallback(() => { if (working) return; dispatchDraft({ type: 'clear' }); setSelectedBar(null) }, [working])

  // the selected bar is copied onto the pages of `text` ("1-3, 5"); the answer is a hint code
  const copyToRange = useCallback((text, pageCount) => {
    if (working) return { ok: false, error: 'nobar' }
    const bar = draft.regions.find((r) => r.id === selectedBar)
    if (!bar) return { ok: false, error: 'nobar' }
    const parsed = parsePageRange(text, pageCount)
    if (!parsed.ok) return parsed
    const rects = copyToPages(bar, parsed.pages)
    // all or nothing: a shortened copy would leave pages uncovered that the user believes done
    if (draft.regions.length + rects.length > MAX_REGIONS) return { ok: false, error: 'limit' }
    dispatchDraft({ type: 'addMany', rects, source: 'manual' }) // the user's decision: a new search keeps them
    return { ok: true, count: rects.length }
  }, [draft, selectedBar, working])

  // The answer enters the draft only if neither the mode nor the pages changed meanwhile (reducer).
  const chosen = catalog.chosen
  const searching = search.status === 'running'
  const startSearch = useCallback(async () => {
    if (!active || !session || working || searching || !chosen.length) return
    const run = ++runRef.current
    dispatchDraft({ type: 'searchStart', run })
    setSelectedBar(null); setHint('')
    const resp = await core.findRedactionMatches(session, selected.id, chosen)
      .catch((e) => ({ ok: false, error: String(e?.message || e) }))
    const found = interpretSearch(resp, run)
    dispatchDraft(found.ok ? { type: 'searchDone', run, found } : { type: 'searchFailed', run, message: found.message })
  }, [active, session, selected, working, searching, chosen])

  const toggleHit = useCallback((hit, on) => {
    if (working) return
    dispatchDraft(on ? { type: 'tickHits', hits: [hit] } : { type: 'setMatches', items: [{ match: hit.key, rects: [] }] })
    setSelectedBar(null)
  }, [working])
  const toggleAllHits = useCallback((on) => {
    if (working) return
    dispatchDraft(on ? { type: 'tickHits', hits: search.hits } : { type: 'replaceSource', source: 'pattern', rects: [] })
    setSelectedBar(null)
  }, [search.hits, working])
  const showBar = useCallback((id) => { setSelectedBar(id); setFocusBar(id) }, [])

  const finish = useCallback((resp, how) => {
    if (how.kind === 'done') {
      afterChange(resp)
      // the entry's own name: a copy gets selected right after, the dialog must still name the original
      setResult({ ok: true, mode: how.mode, warnings: how.warnings, name: selected?.name })
      setAsk(null)
      // the draft is spent: clear it BEFORE the copy is selected, so selecting it never asks to discard
      dispatchDraft({ type: 'reset' }); setSelectedBar(null)
      if (how.mode === 'copy') setMode(null)
      if (how.mode === 'copy' && how.nodeId) onCopyDone?.(resp, how.nodeId)
    } else {
      setAsk(null)
      setResult({ ok: false, mode: how.mode, code: how.code, message: how.message, name: selected?.name })
    }
  }, [afterChange, onCopyDone, selected])

  const call = useCallback(async (m, token) => {
    if (!active || !session || !selected || working) return
    const regions = toWire(draft.regions)
    if (!regions.length) {
      // the bars were dropped meanwhile (e.g. the entry changed under an open dialog): say so, never
      // let „Unwiderruflich schwärzen“ do nothing silently
      if (token) finish(null, { kind: 'error', mode: m, code: 'draft_gone', message: '' })
      return
    }
    setWorking(true)
    const sameDocument = watchDocument?.()
    try {
      const resp = await run(core.redact(session, selected.id, regions, m, rasterizeAll, token)
        .catch((e) => ({ ok: false, error: String(e?.message || e) })))
      if (sameDocument && !(await sameDocument())) {
        // the bars went with the old document; its answer must touch nothing here
        finish(null, { kind: 'error', mode: m, code: 'doc_changed', message: '' })
        return
      }
      if (!resp) return
      const how = interpretResult(resp, { sentToken: !!token })
      if (how.kind === 'confirm') setAsk({ mode: m, token: how.token, warnings: how.warnings })
      else finish(resp, { ...how, mode: how.mode ?? m })
    } finally {
      setWorking(false)
      onSettled?.() // also after a failure: a „bitte warten“ refusal is no longer true
    }
  }, [active, session, selected, working, draft.regions, rasterizeAll, run, finish, onSettled, watchDocument])

  const start = useCallback((m) => call(m, null), [call])
  const confirm = useCallback(() => (ask ? call(ask.mode, ask.token) : undefined), [ask, call])

  return {
    active, mode, enter, leave, leaveAsking, hasDraft, draft, summary: summarize(draft.regions),
    search, searching, catalog, startSearch, toggleHit, toggleAllHits, showBar,
    canUndo: canUndo(draft), canRedo: canRedo(draft),
    selectedBar, setSelectedBar, focusBar, clearFocus: () => setFocusBar(null),
    rasterizeAll, setRasterizeAll, ask, cancelAsk: () => setAsk(null),
    result, closeResult: () => setResult(null),
    hint, setHint, working,
    onGeometry, add, tooSmall, addDefaultBar, update, remove, undo, redo, clear, copyToRange,
    start, confirm,
  }
}
