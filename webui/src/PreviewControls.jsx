// Working-preview compression controls for the selected leaf — LAZY.
//
// Selecting a leaf runs no compression: the preview shows the stored bytes
// (plain render). The method list (which runs compression) is fetched only when
// the user opens the dropdown; a transient compressed preview is shown only when
// they pick a method or move the DPI slider. The document changes only on a
// deliberate apply ("❓ Lesbarkeit geprüft" → Compress, "Original" → Reset).
import { useState, useEffect, useRef } from 'react'
import { core } from './lib/core'
import { useT } from './i18n/LanguageProvider'

const kb = (n) => `${Math.round(n / 1024)} KB`

// backend compression method key → German display text (translated by t()).
const METHOD_DE = {
  jpg: 'JPEG (Graustufen)', jpg_color: 'JPEG (Farbe)',
  png: 'PNG (Graustufen)', pikepdf: 'Struktur (Farbe erhalten)',
}

// Remember the compression method the user last picked for each node, so
// re-selecting that node restores the choice instead of resetting to "original".
// Session-only (cleared on reload); keyed by node id.
const methodMemory = new Map()

export function PreviewControls({ node, session, dispatch, onPreview, defaultDpi = 150, onResolved }) {
  const { t } = useT()
  // backend method key → German display text, which t() then translates.
  const methodLabel = (m) => t(METHOD_DE[m] ?? m)
  // A committed node reloaded from disk has no source bytes (original dropped on
  // save) → it can't be re-compressed or reset; lock the controls.
  const noSource = node.has_source === false
  const off = node.no_compression || noSource
  const [dpi, setDpi] = useState(node.dpi_current ?? defaultDpi)
  const [options, setOptions] = useState(null) // method list, loaded on demand
  const [origSize, setOrigSize] = useState(null) // byte size of the uncompressed source
  const [loading, setLoading] = useState(false) // compression options being computed
  const [error, setError] = useState(null) // the last evaluation failed (not "nothing smaller")
  const [method,setMethod] = useState(node.compression_method ?? 'original')
  const loadReqId = useRef(0) // bumped on each loadOptions call — last-response-wins guard
  const applying = useRef(null) // the choice „Lesbarkeit geprüft“ just sent, else null
  const lost = useRef(null) // the method the slider's DPI does not offer, else null
  const pendingDpi = useRef(null) // DPI of the evaluation that is running, else null
  const keyPause = useRef(null) // timer: the slider is being moved with the keyboard
  const shownDpi = useRef(dpi) // where the slider stood when list and preview were last brought along
  const askedDpi = useRef(null) // DPI of the last evaluation asked for: the one the list is (or will be) of

  // keep the dropdown/slider in sync with the model after apply/reset/undo —
  // pure state, never triggers compression
  /* eslint-disable react-hooks/set-state-in-effect -- intentionally re-sync local controls from the model */
  const synced = useRef(false)
  useEffect(() => {
    if (synced.current) onPreview(null) // e.g. an undo: a method tried out before must not stay on screen
    synced.current = true
    lost.current = null
    setMethod(node.compression_method ?? 'original')
    setDpi(node.dpi_current ?? defaultDpi)
    shownDpi.current = node.dpi_current ?? defaultDpi
    clearTimeout(keyPause.current)
  }, [node.is_compressed, node.compression_method, node.dpi_current]) // eslint-disable-line react-hooks/exhaustive-deps
  /* eslint-enable react-hooks/set-state-in-effect */

  const preview = (d, m) => onPreview({ dpi: d, method: m })
  // Stores an evaluation result and returns its options. A failure leaves the list unloaded
  // (null), so opening the dropdown again retries.
  const takeResult = (r) => {
    pendingDpi.current = null
    const ok = !!r?.ok
    setError(ok ? null : r?.error || 'Komprimierung fehlgeschlagen.')
    setOptions(ok ? r.options : null)
    setOrigSize(ok ? r.original_size : null)
    setLoading(false)
    return ok ? r.options : []
  }
  const loadOptions = (d, then) => {
    if (off) return
    // Bump the request id so that an earlier in-flight call (e.g. a prior DPI value)
    // can detect it has been superseded and drop its result (last-response-wins guard).
    loadReqId.current += 1
    const reqId = loadReqId.current
    pendingDpi.current = askedDpi.current = d
    setLoading(true)
    core.compressOptions(session, node.id, d)
      .then((r) => {
        if (reqId !== loadReqId.current) return // superseded by a newer call
        const opts = takeResult(r)
        // refresh the front dot: no smaller option → decided; else still undecided.
        // Only when the call SUCCEEDED — a failed/cancelled {ok:false} proves nothing,
        // so leave the undecided dot (and the persisted no-gain verdict) untouched.
        // Nothing smaller ABOVE the default DPI decides nothing either (the core sees it the same way).
        if (r?.ok && !node.is_compressed && (opts.length || d <= defaultDpi)) onResolved?.(node.id, opts.length > 0)
        if (r?.ok) then?.(opts)
      })
      .catch(() => { if (reqId === loadReqId.current) takeResult(null) })
  }

  // Opening the list: nothing to do while the same evaluation already runs (a second one would
  // supersede it, and with it the proposal it makes).
  const openList = () => { if (!options && pendingDpi.current !== dpi) loadOptions(dpi) }

  // On displaying a (compressible, not-yet-committed) node: eagerly compute its
  // options and default to the previously chosen method, else the smallest one —
  // so a node shows its best compression by default. Non-blocking + cancellable;
  // the component is keyed by node id, so this runs once per displayed node.
  // Only auto-compute for small nodes — on a big node the all-methods compute is
  // expensive, so >5 pages just shows the original (compress manually via the dropdown).
  const AUTO_MAX_PAGES = 5
  const picked = useRef(false)
  const pickMethod = (d, opts) => {
    picked.current = true
    const remembered = methodMemory.get(node.id)
    const valid = remembered === 'original' || opts.some((o) => o.method === remembered)
    const pick = valid ? remembered : opts[0]?.method // options are smallest-first
    if (pick && pick !== 'original') { setMethod(pick); preview(d, pick) }
  }
  // The shown method may be missing from a new list: go on with the smallest one listed, and
  // return to it once a list has it again.
  const keepOrReplace = (d, opts) => {
    const wanted = lost.current ?? methodRef.current
    if (wanted === 'original') return
    const offered = opts.some((o) => o.method === wanted)
    const next = offered ? wanted : opts[0]?.method ?? 'original'
    lost.current = offered ? null : wanted
    if (next === methodRef.current) return
    setMethod(next)
    if (next === 'original' && !node.is_compressed) onPreview(null) // the stored bytes ARE the original
    else preview(d, next)
  }
  const methodRef = useRef(method)
  useEffect(() => { methodRef.current = method })
  /* eslint-disable react-hooks/set-state-in-effect -- async result drives the controls */
  useEffect(() => {
    if (off || node.is_compressed || node.compression_no_gain || node.pdf_length > AUTO_MAX_PAGES) return
    const d = node.dpi_current ?? defaultDpi
    loadOptions(d, (opts) => pickMethod(d, opts))
  }, [node.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // Left (the component is keyed by node id): a late answer of ANY evaluation is dropped.
  useEffect(() => () => { loadReqId.current += 1 }, [])

  // The same entry can get other bytes (rotated, saved in the PDF-Tool, undone): its list and sizes
  // are then those of the old content. The tree does not say WHAT changed, so any new version of the
  // entry counts; for unchanged bytes the core answers from its memo.
  const seen = useRef(node)
  useEffect(() => {
    const before = seen.current
    seen.current = node
    if (before === node) return
    const sent = applying.current
    applying.current = null
    if (node.is_compressed && !before.is_compressed && sent && sent.dpi === node.dpi_current
      && sent.method === node.compression_method
      && sent.dpi === askedDpi.current) return // just applied here: same source, same list
    if (off || node.is_compressed || node.compression_no_gain || node.pdf_length > AUTO_MAX_PAGES) {
      loadReqId.current += 1 // drop a running answer; the list is computed again when it is opened
      pendingDpi.current = null
      setLoading(false); setOptions(null); setOrigSize(null)
      return
    }
    if (before.is_compressed) picked.current = true // undone on purpose: propose nothing again
    // the slider was just set back to the entry's own value (see the sync effect above)
    const reset = before.is_compressed !== node.is_compressed || before.compression_method !== node.compression_method
      || before.dpi_current !== node.dpi_current
    const d = reset ? node.dpi_current ?? defaultDpi : dpi
    loadOptions(d, (opts) => {
      if (picked.current) keepOrReplace(d, opts)
      else pickMethod(d, opts)
    })
  }, [node]) // eslint-disable-line react-hooks/exhaustive-deps
  /* eslint-enable react-hooks/set-state-in-effect */

  const onDpi = (d) => {
    clearTimeout(keyPause.current)
    shownDpi.current = d
    setDpi(d)
    if (off) return
    if (method === 'original') {
      // no list yet: computed when it is opened, unless a method waits for its DPI to return
      if (!options && pendingDpi.current == null && !lost.current) return
      // the first proposal may still be running: it is made for the DPI the slider shows now
      const propose = !picked.current && !node.is_compressed && node.pdf_length <= AUTO_MAX_PAGES
      loadOptions(d, (opts) => (propose ? pickMethod(d, opts) : keepOrReplace(d, opts)))
      return
    }
    loadOptions(d, (opts) => keepOrReplace(d, opts)) // sizes and methods depend on the DPI
    preview(d, method)
  }
  // Every step was a full evaluation, and the last one waited for all before it (audit 88).
  const onDpiRef = useRef(onDpi)
  useEffect(() => { onDpiRef.current = onDpi })
  useEffect(() => () => clearTimeout(keyPause.current), [])
  const onDpiKey = (d, wait = 250) => {
    clearTimeout(keyPause.current)
    if (d === shownDpi.current) return
    if (wait) keyPause.current = setTimeout(() => onDpiRef.current(d), wait)
    else onDpi(d)
  }
  const onMethod = (m) => { lost.current = null; setMethod(m); methodMemory.set(node.id, m); preview(dpi, m) }

  const applied = node.is_compressed
    ? node.compression_method === method && node.dpi_current === dpi
    : method === 'original'

  // Live size of the current pick (updates when DPI/method change reloads options),
  // shown next to the controls so the size/"beste" is visible without opening the list.
  const currentOpt = options?.find((o) => o.method === method)
  const sizeNow = method === 'original' ? origSize : currentOpt?.size
  const isBest = !!options && options.length > 0 && method !== 'original' && options[0].method === method

  const applyChoice = () => {
    if (method === 'original') {
      if (node.is_compressed) dispatch({ type: 'Reset', node_id: node.id })
    } else {
      applying.current = { dpi, method }
      dispatch({ type: 'Compress', node_id: node.id, dpi, method })
    }
    // the stored bytes are shown once the model has changed (sync effect above); a refused
    // command leaves the tried version on screen
  }

  return (
    <div className="preview-controls">
      {/* first: the list, the size and the button behind them change their width while the user aims */}
      <button title={t('links drehen')} aria-label={t('links drehen')} onClick={() => dispatch({ type: 'Rotate', node_id: node.id, direction: 'left' })}>↺</button>
      <button title={t('rechts drehen')} aria-label={t('rechts drehen')} onClick={() => dispatch({ type: 'Rotate', node_id: node.id, direction: 'right' })}>↻</button>
      <span className="sep" />
      <label className="dpi" title={t('Komprimierungs-DPI')}>
        DPI <b>{dpi}</b>
        <input
          type="range" min="50" max="300" step="10" value={dpi} disabled={off}
          onChange={(e) => { clearTimeout(keyPause.current); setDpi(Number(e.target.value)) }}
          onMouseUp={(e) => onDpi(Number(e.target.value))} onTouchEnd={(e) => onDpi(Number(e.target.value))}
          onKeyUp={(e) => { if (/^(Arrow|Page|Home|End)/.test(e.key)) onDpiKey(Number(e.target.value)) }}
          onBlur={(e) => onDpiKey(Number(e.target.value), 0)}
        />
      </label>

      <select className="compress-select" aria-label={t('Komprimierungsmethode')}
        value={noSource ? 'original' : method /* a locked list shows why it is locked */} disabled={off}
        onMouseDown={() => { openList() }}
        onFocus={() => { openList() }}
        onChange={(e) => onMethod(e.target.value)}>
        <option value="original">{
          noSource ? t('bereits komprimiert (keine Quelle)')
            : loading ? t('Komprimierung läuft …')
              : `${t('unkomprimierte Fassung')}${origSize != null ? ` — ${kb(origSize)}` : ''}`
        }</option>
        {/* before the list loads, keep the saved method selectable */}
        {!options && method !== 'original' && <option value={method}>{methodLabel(method)}</option>}
        {options?.map((o, i) => (
          <option key={o.method} value={o.method}>
            {methodLabel(o.method)} — {kb(o.size)}{i === 0 ? ` · ${t('beste')}` : ''}
          </option>
        ))}
      </select>

      {sizeNow != null && !off && (
        // the last size stays, pale: with „…“ the button behind it jumped away under the mouse (audit round 90)
        <span className={loading ? 'csize old' : 'csize'} aria-busy={loading} title={t('Größe der aktuellen Auswahl bei diesem DPI')}>
          {kb(sizeNow)}{isBest ? ` · ${t('beste')}` : ''}
        </span>
      )}

      {error && !loading && <span className="error" role="alert">⚠ {t(error)}</span>}

      <button onClick={applyChoice} disabled={off || applied}
        title={t('Die aktuell angezeigte Komprimierung übernehmen')}>
        {applied ? `✓ ${t('übernommen')}` : `❓ ${t('Lesbarkeit geprüft')}`}
      </button>
    </div>
  )
}
