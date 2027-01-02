import { useEffect, useLayoutEffect, useState, useCallback, useRef, useMemo, lazy, Suspense } from 'react'
import { core } from './lib/core'
import { Tree } from './Tree'
import { PreviewPane } from './PreviewPane'
import { ContextMenu } from './ContextMenu'
import { SaveDialog } from './SaveDialog'
import { OverwriteDialog } from './OverwriteDialog'
import { ExportDialog } from './ExportDialog'
import { Toolbar } from './Toolbar'
import { TagViewBar } from './TagViewBar'
import { StatusBar } from './StatusBar'
import { Messages } from './Messages'
import { DatevBar } from './DatevBar'
import { DatevFileDialog } from './DatevFileDialog'
import { RedactionConfirmDialog, RedactionResultDialog } from './RedactionDialog'
import { useRedaction } from './hooks/useRedaction'
import { displayName } from './lib/displayName'
import { isDatevConnected, datevVerdictKey, datevSavedNotice } from './lib/datev'
import { allTags, filterTree, groupByTag, isGroupNode, displayedNodeIds, realSelectionIds, countHiddenLeaves } from './lib/tags'
import { findNode, findParent, buildIndex, afterLevels, newFolderTarget, isAncestorOf, successor } from './lib/tree'
import { sweepCandidates } from './lib/status'
import { useResizablePane } from './hooks/useResizablePane'
import { useOsFileDrop } from './hooks/useOsFileDrop'
import { useKeyboard } from './hooks/useKeyboard'
import { useSelection } from './hooks/useSelection'
import { useDialogs } from './hooks/useDialogs'
import { useTagView } from './hooks/useTagView'
import { visibleOrder, rangeIds, selectionAfterClosing } from './lib/treeNav'
import { resolveSelection, mergeableIds } from './lib/selection'
import { localizeMessage } from './lib/messages'
import { useT } from './i18n/LanguageProvider'
import './App.css'

// Lazy: the Help modal + its 19-language content load only when Help is first opened,
// so the ~all-languages help text stays out of the startup bundle.
const HelpModal = lazy(() => import('./HelpModal').then((m) => ({ default: m.HelpModal })))

function readAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(r.result)
    r.onerror = () => reject(r.error)
    r.readAsDataURL(file)
  })
}

const noop = () => {}

export default function App() {
  const { t, lang, setLang } = useT()
  const [state, setState] = useState(null) // { session, tree, can_undo, can_redo }
  const [error, showError] = useState(null)
  const [notice, setNotice] = useState(null) // transient success message (e.g. export)
  // a new failure ends the success message of the action before it; whoever reports both at once
  // (a partial import with a notice) sets the error first
  // (`shown`: how it joins what stands there already)
  const setError = useCallback((value, shown = value) => {
    if (typeof value === 'string' && value) { setNotice(null); failures.current += 1 }
    showError(shown)
  }, [])
  // An answer takes away the failures the user saw when they started the action, never one that came after
  // (saving failed while a long import was running): `startedAt` = count of failures at the start, by answer.
  const failures = useRef(0)
  const startedAt = useRef(new WeakMap())
  const { selected, setSelected, selectedIds, setSelectedIds, anchorId, setAnchorId } = useSelection()
  const [pages, setPages] = useState(null) // null = nothing rendered yet, [] = no preview
  const [busy, setBusy] = useState(0) // active async core calls (counter)
  const { menu, setMenu, saveAsk, setSaveAsk, exportAsk, setExportAsk, helpOpen, setHelpOpen, overwriteAsk, setOverwriteAsk } = useDialogs()
  const { tagsOn, setTagsOn, toggleTags, tagSearch, setTagSearch, groupBy, setGroupBy, viewActive, filterActive } = useTagView()
  const [zoom, setZoom] = useState(1) // preview zoom factor
  const [config, setConfig] = useState(null) // fixed core defaults (e.g. default_dpi)
  // {id, req: {dpi, method}} → transient compressed preview of entry `id`; null → plain. Bound to
  // the entry: one that takes over the preview (undo, split) must not inherit the request.
  const [previewFor, setPreviewFor] = useState(null)
  const [pageInfo, setPageInfo] = useState(null) // {page, total} of the windowed preview viewport
  const [dropActive, setDropActive] = useState(false) // OS file drag hovering the window
  const [dirty, setDirty] = useState(false) // unsaved changes since last open/save
  const [pending, setPending] = useState([]) // optimistic import placeholders in the tree
  const [grab, setGrab] = useState(null) // keyboard carry: { id, tree } (optical preview until drop)
  if (grab && viewActive) setGrab(null) // a search/group view has no positions to drop at: it ends the carry
  const [datevMode, setDatevMode] = useState(false) // DATEV mode on (per-user host setting)
  // SERVICE connection: null = off/unknown, true = connected, false = mode on but no connection.
  // Gates the DATEV write actions — never attempt a save/file when there is no connection.
  const [datevServiceConnected, setDatevServiceConnected] = useState(null)
  const [datevFileDialog, setDatevFileDialog] = useState(null) // {open, loading, clients, placements, error}
  const [datevOpen, setDatevOpen] = useState(null) // {checked_out_at_open, source_name} from the open response
  const { width: treeWidth, min: treeMin, max: treeMax, startResize, onSplitterKey } = useResizablePane()
  // Ctrl + mouse-wheel zooms the preview (native non-passive listener so we can
  // preventDefault the webview's page zoom). Bound via a *callback ref* so it attaches
  // exactly when the preview element mounts. (A prior useEffect with [] deps ran once
  // during the "Verbinde mit Core…" loading screen — before the element existed — so it
  // bailed on the null ref and never re-bound, silently killing Ctrl+wheel for the whole
  // session.) setZoom is a stable useState setter, so the callback never needs to change.
  const previewWheelCleanup = useRef(null)
  const previewRef = useCallback((el) => {
    if (previewWheelCleanup.current) {
      previewWheelCleanup.current()
      previewWheelCleanup.current = null
    }
    if (!el) return
    const onWheel = (e) => {
      if (!e.ctrlKey) return
      e.preventDefault()
      setZoom((z) => Math.min(4, Math.max(0.25, z + (e.deltaY < 0 ? 0.15 : -0.15))))
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    previewWheelCleanup.current = () => el.removeEventListener('wheel', onWheel)
  }, [])

  // run any core call with the global busy indicator on. A bridge REJECTION (vs a
  // {ok:false} response) surfaces as a visible error instead of an unhandled
  // rejection that silently kills the action; downstream .then() handlers all
  // tolerate the null it resolves to.
  const run = useCallback((promise) => {
    setBusy((n) => n + 1)
    const before = failures.current
    return promise
      .then((resp) => { if (resp && typeof resp === 'object') startedAt.current.set(resp, before); return resp })
      .catch((e) => { setError(String(e?.message || e)); return null })
      .finally(() => setBusy((n) => Math.max(0, n - 1)))
  }, [setError])

  const clearSeen = useCallback((resp) => {
    if ((startedAt.current.get(resp) ?? failures.current) === failures.current) setError(null)
  }, [setError])

  // Every call runs in a thread of its own, so its answer can arrive after a newer one (`rev` counts
  // the states the core has sent). A late answer keeps what it says, but the newer document stays.
  const shown = useRef(null)
  const liveRef = useRef({ state: null, dirty: false, busy: 0, selected: null, selectedIds: [], viewActive: false })
  const newest = useCallback((resp) => {
    if (!resp?.tree) return resp
    if (!(resp.rev < shown.current?.rev)) { shown.current = resp; return resp }
    const live = liveRef.current // what the page itself has noted since (dot, DATEV link, saved)
    const { rev, tree, can_undo, can_redo, dirty } = live.state?.rev === shown.current.rev
      ? { ...live.state, dirty: live.dirty } : shown.current
    return { ...resp, rev, tree, can_undo, can_redo, dirty }
  }, [])
  // „saved“ in the answer of a save or a write-back: an edit shown meanwhile is newer and stays unsaved
  const noteSaved = (resp) => { if (!(resp.rev < shown.current?.rev)) setDirty(resp.dirty ?? false) }

  // stable identity (only stable state setters inside) so callbacks that depend
  // on it don't get re-created every render.
  const apply = useCallback((resp) => {
    if (!resp) return
    if (resp.ok === false) {
      if (resp.error !== 'cancelled') setError(resp.error)
      return
    }
    clearSeen(resp)
    setNotice(null)
    setState(resp)
  }, [setError, clearSeen])

  // Live-update a leaf's front "undecided" dot once compression options resolve:
  // auto-compute/loadOptions run AFTER the tree response was built, so the engine now
  // knows whether anything smaller exists. No options found → decided (no red dot); the
  // verdict is persisted at save via compression_no_gain. Keeps the dot in sync without
  // refetching the whole tree.
  // An answer that arrives after the entry was decided (applied, not compressible, no source)
  // still lists smaller versions; it never brings the dot back (same rule as the core's
  // _compression_undecided).
  const setUndecided = useCallback((nodeId, undecided) => {
    const open = (n) => undecided && !n.is_compressed && !n.no_compression && n.has_source !== false
    setState((prev) => {
      if (!prev?.tree) return prev
      const mark = (n) => (
        n.id === nodeId
          ? { ...n, compression_undecided: open(n) }
          : (n.children?.length ? { ...n, children: n.children.map(mark) } : n)
      )
      return { ...prev, tree: mark(prev.tree) }
    })
  }, [])

  const session = state?.session
  // Bumped whenever another document replaces the current one in this window (open). CoreApi.open
  // may reuse the session id, so the id alone can't tell a late async result it is stale (R5N-3).
  const docEpoch = useRef(0)
  // A DATEV filing (file-anew / export → DATEV) is running: the UI is not modal, so Öffnen /
  // Export / a second filing must be refused meanwhile (audit r7 D1/D3). fileDlgTok invalidates
  // a still-loading filing dialog after Abbrechen / document change (D6).
  const filingRef = useRef(false)
  const fileDlgTok = useRef(0)
  // Öffnen stays possible during an upload/import: late answers wait for a running open and
  // then check the epoch, so they never touch the document shown now.
  const openingRef = useRef(null)
  const refuseWhileFiling = () => {
    if (!filingRef.current) return false
    setError(t('DATEV-Ablage läuft bereits.'))
    return true
  }
  const filingOver = () => {
    filingRef.current = false
    const busyText = t('DATEV-Ablage läuft bereits.')
    setError((cur) => (cur === busyText ? null : cur)) // no longer true
  }

  // a (re)opened document replaces what the window shows
  const adoptOpened = (answer) => {
    const resp = newest(answer)
    apply(resp)
    if (!resp?.ok) return
    setError(null) // whatever it was, it belongs to the document before
    docEpoch.current += 1
    fileDlgTok.current += 1
    setGrab(null)
    setMenu(null); setExportAsk(null); setSaveAsk(null); setOverwriteAsk(null); setDatevFileDialog(null) // all about the document before
    setSelected(null); setSelectedIds([]); setPages(null); setPreviewFor(null); setDirty(!!resp.dirty)
    setAnchorId(null) // a range starts at a row clicked in THIS document
    setTagSearch(''); setGroupBy(false) // a search for the previous file's tags could hide everything
    setDatevOpen(resp.datev || null) // DATEV provenance/checked-out hint captured at open
    if (allTags(resp.tree).length > 0) setTagsOn(true) // a tagged file auto-enables tagging
    // degraded load (corrupt file): the backend refused to bind the path — tell
    // the user what was lost and that saving creates a NEW file (H-1/M-3 fix)
    if (resp.warning) setError(`Datei beschädigt geladen: ${resp.warning} — Speichern legt eine neue Datei an.`)
    else if (resp.notice) setNotice(localizeMessage(t, resp.notice))
  }

  // the repaired copy opened in this (empty) window: keep naming the other refused files
  const alsoRefused = (reasons) => {
    const others = reasons.map((m) => localizeMessage(t, m)).join('; ') // each on its own: some templates take the whole text
    if (others) showError((cur) => (cur ? `${localizeMessage(t, cur)}; ${others}` : others))
  }

  // Damaged/ambiguous files are refused, never opened silently; repairing one is the
  // user's decision and yields an unsaved copy (the original is not written).
  const offerRepair = async (refusal, sid) => {
    const all = (refusal?.error || refusal?.warning || '').split('; ')
    for (const item of refusal?.repair || []) {
      const reason = localizeMessage(t, item.reason || all.join('; '))
      const question = t('„{name}“ kann repariert werden. Die Originaldatei bleibt unverändert, die reparierte Kopie ist noch nicht gespeichert. Jetzt reparieren?', { name: item.name })
      if (!window.confirm(`${reason}\n\n${question}`)) continue
      const resp = await run(core.repairFile(item.token, sid))
      if (resp?.new_window) setNotice(t('Die reparierte Kopie wurde in einem neuen Fenster geöffnet.'))
      else if (resp?.ok === false && resp.error !== 'cancelled') { // takes the place of its own reason only
        const failed = localizeMessage(t, resp.error)
        setError(failed, (cur) => {
          const now = localizeMessage(t, cur || reason)
          return now.includes(reason) ? now.replace(reason, () => failed) : `${now}; ${failed}`
        })
      } else {
        adoptOpened(resp)
        if (resp?.ok) alsoRefused(all.filter((m) => item.reason && m !== item.reason))
      }
    }
  }

  // Unified preview state for the selected node. Folders → [] (no pages — folders
  // carry no bytes, no bridge roundtrip needed). Leaves (plain stored bytes AND the
  // compressed working-preview) are windowed on demand by <Preview>; nothing to
  // fetch here. Re-fires when `selected` identity changes (every edit replaces it).
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- intentional: reset the page indicator when the selected node / preview request changes
    setPageInfo(null) // stale page indicator until the new node reports its viewport
    if (!session || !selected) { setPages(null); return }
    setPages(selected.is_folder ? [] : null)
  }, [selected, session])

  // Proactive no-gain sweep: once per opened document, evaluate the CHEAP (≤5-page)
  // undecided leaves in the background — reusing the same compressOptions call as
  // auto-compute — so their front "undecided" dot resolves without needing a view.
  // Sequential + cancellable so it yields to interaction; large nodes stay lazy. Each
  // compressOptions call that finds no gain makes the backend record the verdict live
  // (silent SetNoGain → Node.compression_no_gain), so it persists across moves and reopen.
  useEffect(() => {
    if (!session || !state?.tree) return undefined
    const ids = sweepCandidates(state.tree)
    if (!ids.length) return undefined
    let cancelled = false
    const dpi = config?.default_dpi ?? 150
    ;(async () => {
      for (const id of ids) {
        if (cancelled) return
        const r = await core.compressOptions(session, id, dpi).catch(() => null)
        if (!cancelled && r?.ok) setUndecided(id, r.options.length > 0)
      }
    })()
    return () => { cancelled = true }
    // Re-run per opened *document*, not per session: CoreApi.open reuses the session id
    // when reopening in the same window, so keying on [session] alone never re-swept a
    // second document. The root node id changes per document but is stable across edits.
  }, [session, state?.tree?.id]) // eslint-disable-line react-hooks/exhaustive-deps -- intentional: exclude full state.tree/config

  // every leaf preview is virtualized; only folders use the `pages` path
  const windowed = !!(selected && !selected.is_folder)

  // The tree shown in the pane: a keyboard carry preview, else the view-only
  // transforms (search filter, then group-by-tag), else the real tree. filterTree
  // returns the original ref for an empty query, so this is cheap when idle.
  const untaggedLabel = t('Ohne Tags')
  const baseTree = state?.tree
  const treeForView = useMemo(() => {
    if (grab) return grab.tree
    if (!tagsOn || !baseTree) return baseTree
    const filtered = tagSearch.trim() ? filterTree(baseTree, tagSearch) : baseTree
    return groupBy ? groupByTag(filtered, { untaggedLabel }) : filtered
  }, [grab, tagsOn, baseTree, tagSearch, groupBy, untaggedLabel])

  const selectedId = selected?.id
  const onPreview = useCallback((req) => setPreviewFor(req && { id: selectedId, req }), [selectedId])
  const previewReq = previewFor && previewFor.id === selectedId ? previewFor.req : null

  // push this window's unsaved state to the host (per-window close guard).
  // (A Python-side flag, not evaluate_js — the latter hangs during window close.)
  const [changing, setChanging] = useState(0) // changes sent but not answered yet: unsaved as well
  const unsaved = dirty || changing > 0
  useEffect(() => { core.setDirty(unsaved).catch(() => {}) }, [unsaved])

  // DATEV mode + SERVICE connection. The connect runs in the background on the host now
  // (it does a slow SSO handshake), so status can come back connecting:true — poll until it
  // settles so the bar can reflect the real connection (and refuse DATEV writes when there
  // is none). When mode is off the host never imports the datev package.
  // Re-runs whenever DATEV mode flips (incl. the header toggle) so enabling it mid-session
  // resumes polling — not just at mount. While connecting, serviceConnected is null (bar shows
  // „verbinde…"); connected → true; a settled failure → false („keine Verbindung").
  useEffect(() => {
    let stop = false
    let timer = null
    const tick = () => core.datevStatus().then((s) => {
      if (stop || !s?.ok) return
      setDatevMode(!!s.datev_mode)
      setDatevServiceConnected(!s.datev_mode ? null : s.connected ? true : s.connecting ? null : false)
      if (s.datev_mode && !s.connected && s.connecting) timer = setTimeout(tick, 1500)
    }).catch(() => {})
    tick()
    return () => { stop = true; if (timer) clearTimeout(timer) }
  }, [datevMode])

  useEffect(() => {
    // Fetch config first so we can honour a startup_path (a .belegtool handed
    // over by the legacy GUI's "open in new GUI"); otherwise open an empty doc.
    core.config()
      .then((r) => { if (r?.ok) setConfig(r); return r })
      .catch(() => null)
      .then((r) => run(core.open(null, r?.startup_path || null)).then((resp) => {
        if (resp?.ok || !r?.startup_path || !resp) { adoptOpened(resp); return undefined }
        // the startup file was refused: give the window an empty document, say why,
        // and (damaged files) offer the repair
        return run(core.open(null, null)).then((empty) => {
          apply(empty)
          setError(resp.error)
          return offerRepair(resp, empty?.session)
        })
      }))
      .catch((e) => setError(String(e.message || e)))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Entry whose unapplied redaction draft must not be dropped without asking (set below, once the
  // redaction hook exists); `select` answers false when the user keeps the draft.
  const redactDraftRef = useRef(null)
  const redactWorkingRef = useRef(false) // a redaction call runs: the selection must not move under it

  // The selection in a new tree; `liveRef` still holds the tree before it.
  const reselect = useCallback((tree) => {
    const ix = buildIndex(tree)
    setSelectedIds((ids) => ids.filter((id) => ix.has(id))) // drop vanished ids
    const kept = ix.get(liveRef.current.selectedIds.find((id) => ix.has(id)))?.node
    // nothing of it left (merged, split, undone): the place in a long tree is kept
    const next = kept || liveRef.current.viewActive ? null : successor(liveRef.current.state?.tree, liveRef.current.selected?.id, ix)
    if (next) { setSelectedIds([next.id]); setAnchorId(next.id) }
    const heir = kept || next || null
    // functional update: a late response (e.g. a slow import) must refresh the CURRENT
    // primary selection, not the one captured when the call started (W-3). If it vanished,
    // an entry that is still selected takes over: never a marked row without a preview.
    setSelected((cur) => (cur ? ix.get(cur.id)?.node || heir : cur))
  }, [setSelected, setSelectedIds, setAnchorId])

  // after any edit/undo/redo: apply, keep `selected` fresh from the new tree
  // (the preview effect re-renders because `selected`'s identity changed).
  const afterChange = useCallback(
    (answer, { sync = false } = {}) => {
      const resp = newest(answer)
      if (sync) { // nobody acted in this window: what the user has not read yet stays
        if (!resp?.ok) return
        setState(resp)
        if ((resp.dirty ?? true) && !liveRef.current.dirty) setNotice(null) // „Gespeichert“ is no longer true
      } else apply(resp)
      if (resp?.ok) {
        // the backend knows whether we are back at the saved state (undo to the last
        // save → clean, I-6); older responses without the field keep the safe default
        setDirty(resp.dirty ?? true)
        setGrab(null) // a whole-document change invalidates any keyboard-carry snapshot (AP-1)
        reselect(resp.tree)
      }
    },
    [apply, newest, reselect],
  )

  // W-1: another window (the PDF-Tool's save_node_back) can change THIS session behind our
  // back. The organizer's React state only follows its own call responses, so re-read the
  // session when the window regains focus and adopt it if it differs. A host without
  // `get_state` (or any failure) is ignored.
  useEffect(() => { liveRef.current = { state, dirty, busy, selected, selectedIds, viewActive } })
  useEffect(() => {
    if (!session) return undefined
    let inflight = false
    const onFocus = () => {
      if (inflight || liveRef.current.busy) return
      inflight = true
      core.getState(session).then((resp) => {
        if (!resp?.ok || !resp.tree || liveRef.current.busy) return
        const cur = liveRef.current
        const same = JSON.stringify(resp.tree) === JSON.stringify(cur.state?.tree)
        if (same && (resp.dirty ?? cur.dirty) === cur.dirty) return
        afterChange(resp, { sync: true })
      }).catch(() => {}).finally(() => { inflight = false })
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [session, afterChange])

  // A change on its way counts as unsaved (opening another file or closing the window asks); an answer that
  // arrives after another document was opened belongs to nobody any more, unless the core made the change in THAT
  // document: it had opened it, only its answer was still on its way.
  const change = useCallback((call, answered = afterChange) => {
    const epoch = docEpoch.current
    setChanging((n) => n + 1)
    return run(call.then((resp) => (epoch === docEpoch.current || resp?.rev > shown.current?.rev ? resp : null)))
      .then((resp) => { if (resp) answered(resp) })
      .finally(() => setChanging((n) => n - 1))
  }, [afterChange, run])
  const dispatch = useCallback((command) => change(core.dispatch(session, command)), [session, change])
  // R4-PT2: the host calls this after a PDF-Tool save-back changed a node behind our back —
  // re-read the document (tree, dirty flag; the new `selected` identity re-renders the preview).
  useEffect(() => {
    if (!session) return undefined
    window.__belegRefresh = () => { core.docState(session).then((resp) => afterChange(resp, { sync: true })).catch(() => {}) }
    return () => { delete window.__belegRefresh }
  }, [session, afterChange])
  const undo = () => change(core.undo(session))
  const redo = () => change(core.redo(session))

  // imports land in the selected folder (or root if a leaf/nothing is selected)
  const importTarget = () => (selected?.is_folder ? selected.id : null)
  const importAborted = (names) => setError(t('Import abgebrochen, weil inzwischen ein anderes Dokument geöffnet wurde. Nicht importiert: {names}', { names }))
  // resolves true when another document replaced the one the import was started for.
  // `batch` = one of several dropped files: each answer clears the messages of the one before,
  // so the caller collects them and shows them together (audit round 26)
  const handleImport = (promise, name = null, batch = null) => {
    const epoch = docEpoch.current
    return run(promise).then(async (resp) => {
      await openingRef.current
      if (resp?.stale || epoch !== docEpoch.current) {
        const names = name || resp?.imported?.join(', ')
        if (names) importAborted(names)
        else if (resp?.error && resp.error !== 'cancelled') setError(resp.error)
        return true
      }
      afterChange(resp)
      if (batch) { batch.push({ name, resp }); return false }
      // raw German composite — localized at render time via lib/messages.js
      // (the 'Teilweise importiert — {warning}' template + per-file templates)
      if (resp?.warning) setError(`Teilweise importiert — ${resp.warning}`)
      if (resp?.notice) setNotice(localizeMessage(t, resp.notice))
      await offerRepair(resp, session)
      return false
    })
  }

  // read each dropped file's content and import it under parentId at index (null =
  // append). Multiple files keep their order: each goes behind what the one before it added.
  // Several drops can run at once: they share one list, so no answer wipes another one's refusal.
  const dropRun = useRef({ epoch: -1, running: 0, batch: [] })
  const reasonsOf = (batch) => batch.map(({ resp }) => resp?.error || resp?.warning).filter(Boolean)
  const problemsOf = (batch) => reasonsOf(batch).map((m) => localizeMessage(t, m)).join('; ')
  const onDropFiles = async (files, parentId, index = null) => {
    setDropActive(false)
    if (viewActive) return // structural add disabled while a filtered view is active
    const target = parentId || state?.tree?.id
    const list = Array.from(files || [])
    const stamp = Date.now()
    // The place is kept by neighbour, not by number: the tree may change while files convert.
    const before = index === null ? null : findNode(state?.tree, target)?.children?.[index]?.id ?? null
    let after = null // the last entry this drop added
    const items = list.map((file, i) => ({ key: `pending-${stamp}-${i}`, file, name: file.name }))
    // show ALL dropped files in the tree immediately as progress placeholders
    setPending((p) => [...p, ...items.map(({ key, name }) => ({ key, name, parentId: target }))])
    // import sequentially (keeps order); drop each placeholder as it finishes
    const epoch = docEpoch.current
    if (!dropRun.current.running || dropRun.current.epoch !== epoch) dropRun.current = { epoch, running: 0, batch: [] }
    const shared = dropRun.current
    const { batch } = shared
    shared.running += 1
    const showBatch = () => {
      const problems = problemsOf(batch)
      const partial = batch.some(({ resp }) => resp?.ok)
      if (problems) setError(partial ? t('Teilweise importiert — {warning}', { warning: problems }) : problems)
      const notices = batch.map(({ resp }) => resp?.notice).filter(Boolean).join('; ')
      if (notices) setNotice(localizeMessage(t, notices))
    }
    for (const [i, it] of items.entries()) {
      let aborted = false
      try {
        const data = await readAsDataURL(it.file)
        await openingRef.current
        aborted = epoch !== docEpoch.current
          || await handleImport(
            core.importBytes(session, it.name, data, parentId, index, after, before)
              .then((resp) => { after = resp?.imported_last ?? after; return resp })
              .catch((err) => ({ ok: false, error: `${it.name}: ${err?.message || err}` })), it.name, batch)
      } catch { // the file itself could not be read: nearly always a folder (the browser's reason is English)
        batch.push({ name: it.name, resp: { ok: false, error: `${it.name}: nicht lesbar – bei einem Ordner bitte die Dateien darin ablegen` } })
      } finally {
        setPending((p) => p.filter((x) => x.key !== it.key))
      }
      if (aborted) {
        shared.running -= 1
        const rest = items.slice(i)
        importAborted(rest.map((x) => x.name).join(', '))
        setPending((p) => p.filter((x) => !rest.some((r) => r.key === x.key)))
        return
      }
      showBatch()
    }
    shared.running -= 1
    if (shared.running) return // the last drop offers the repairs of all
    for (const entry of [...batch]) {
      await offerRepair(entry.resp, session)
      if (epoch !== docEpoch.current) {
        alsoRefused(reasonsOf(batch.filter((b) => b !== entry)))
        return
      }
    }
  }

  // OS file drag onto the window: tree rows handle precise targeting (drop onto a
  // folder); this is the fallback for drops elsewhere → the selected folder/root.
  useOsFileDrop((files) => onDropFiles(files, importTarget()), setDropActive, !!session && !viewActive)

  // Resolve a multi-selection to a clean (non-mixed) set, asking the user how to
  // handle any folder that overlaps with its own selected items. Reused by delete,
  // move, group and export. `warnNone` adds the destructive "this also affects the
  // folder's unselected contents" prompt (delete only). Returns ids[] or null (abort).
  const resolveSel = useCallback((ids, { warnNone = false } = {}) => {
    const tree = state?.tree
    if (!tree) return null
    const ask = (kind, name) => {
      if (kind === 'none') {
        return window.confirm(t('Der Ordner „{name}“ enthält nicht ausgewählte Einträge, die mit einbezogen werden. Fortfahren?', { name })) ? 'proceed' : 'abort'
      }
      if (window.confirm(t('„{name}“: den ganzen Ordner einbeziehen? (Abbrechen = nur die ausgewählten Einträge, Ordner ausschließen)', { name }))) return 'all'
      if (window.confirm(t('Nur die ausgewählten Einträge verwenden und „{name}“ ausschließen? (Abbrechen = Vorgang abbrechen)', { name }))) return 'exclude'
      return 'abort'
    }
    return resolveSelection(tree, ids, ask, { warnNone })
  }, [state, t])

  // drag-drop move: dispatch a Move command (the core is the source of truth).
  // Adjust the index for the core's remove-then-insert when reordering within the
  // same parent to a later slot (the source's removal shifts everything down one).
  const onMove = useCallback((nodeId, newParentId, index) => {
    let idx = index
    if (idx != null && state?.tree) {
      const parent = findNode(state.tree, newParentId)
      const from = parent?.children?.findIndex((c) => c.id === nodeId)
      if (from != null && from !== -1 && from < idx) idx = idx - 1
    }
    dispatch({ type: 'Move', node_id: nodeId, new_parent_id: newParentId, index: idx })
  }, [state, dispatch])

  // drag a multi-selection → move all of them at the drop position (the core
  // discounts the moved-out siblings before the slot). index null = append/into.
  const onMoveMany = useCallback((ids, newParentId, index = null) => {
    const clean = resolveSel(ids)  // resolve folder/child overlaps (no destructive warn)
    if (!clean || !clean.length) return undefined
    return dispatch({ type: 'MoveMany', node_ids: clean, new_parent_id: newParentId, index })
  }, [dispatch, resolveSel])

  // pop-out drop levels for the gap after a row (for the slide-to-choose-level UX)
  const levelsFor = useCallback((id) => (state?.tree ? afterLevels(state.tree, id) : []), [state])

  // plain click → single-select; Ctrl/Cmd-click → toggle; Shift-click → range
  // (over the visible pre-order, so it spans depths). The primary (preview) node
  // is the clicked one, or the last remaining on a Ctrl-deselect.
  const confirmDiscard = useCallback(
    () => window.confirm(t('Die gezogenen Schwärzbalken sind noch nicht angewendet und gehen verloren. Trotzdem verwerfen?')), [t])
  // a running redaction call finishes on this entry first; a refused click says so (never silently)
  const refuseWhileRedacting = useCallback(() => {
    if (!redactWorkingRef.current) return false
    setError(t('Schwärzen läuft – bitte warten.'))
    return true
  }, [t, setError])
  const clearRedactionBusy = useCallback(() => {
    const busy = t('Schwärzen läuft – bitte warten.')
    setError((e) => (e === busy ? null : e))
  }, [t, setError])
  // Another entry in the preview starts plain; its PreviewControls set the compressed preview on
  // mount. The SAME entry keeps its preview: the controls stay mounted and still show that method.
  const primaryId = selected?.id
  const showPrimary = useCallback((n) => {
    setSelected(n)
    if (n?.id !== primaryId) { setPages(null); setPreviewFor(null) }
  }, [primaryId, setSelected])
  const anchorPath = useRef(null) // the anchor's row: grouped by tag an entry has several
  const select = useCallback((node, mods = {}) => {
    if (isGroupNode(node.id)) return // synthetic group-by-tag folder: not a real node
    const { ctrl = false, shift = false, draftSpent = false, path = null } = mods
    if (mods.again) { // the chosen entry clicked once more: only the row a range starts at
      setAnchorId(node.id)
      anchorPath.current = path
      return
    }
    if (draftSpent) redactDraftRef.current = null // the draft was applied: nothing left to discard
    else if (refuseWhileRedacting()) return false // the running copy selects its result itself
    // leaving the draft's entry: another entry, or Ctrl-deselecting the entry itself
    const leavesDraft = redactDraftRef.current
      && (node.id !== redactDraftRef.current || (ctrl && selectedIds.includes(node.id)))
    if (leavesDraft && !confirmDiscard()) return false
    if (shift && anchorId && state?.tree) {
      // In an active tag-filter view the displayed rows come from treeForView, not
      // the full tree — use it so the range only covers VISIBLE (non-hidden) rows.
      // Group mode already bails on synthetic nodes via isGroupNode above.
      const rangeTree = viewActive ? treeForView : state.tree
      // visible rows only — a collapsed folder's hidden children must not be swept in
      const range = rangeTree && rangeIds(rangeTree, anchorId, node.id,
        { ignoreCollapsed: viewActive, anchorKey: anchorPath.current, targetKey: path })
      if (range) {
        // In a group-by-tag view the range crosses synthetic group rows and can repeat
        // a real leaf under several tags — keep only real, unique ids so the selection
        // count matches what export / SetStatusMany actually process.
        setSelectedIds(realSelectionIds(range))
        showPrimary(node)
        return
      }
    }
    if (ctrl && selectedIds.includes(node.id)) {
      const next = selectedIds.filter((i) => i !== node.id)
      setSelectedIds(next)
      showPrimary(next.length ? findNode(state.tree, next[next.length - 1]) : null)
    } else {
      setSelectedIds(ctrl ? [...selectedIds, node.id] : [node.id])
      showPrimary(node)
    }
    setAnchorId(node.id)
    anchorPath.current = path
  }, [showPrimary, selectedIds, state, anchorId, viewActive, treeForView, setSelectedIds, setAnchorId, confirmDiscard, refuseWhileRedacting])

  const watchDocument = useCallback(() => {
    const epoch = docEpoch.current
    return async () => {
      await openingRef.current // a running open decides first which document the window shows
      return epoch === docEpoch.current
    }
  }, [])

  // --- redaction ("Schwärzen"): draft bars live only in the UI until the user confirms ---
  const redaction = useRedaction({
    session, selected, run, afterChange,
    onCopyDone: (resp, nodeId) => { const n = findNode(resp.tree, nodeId); if (n) select(n, { draftSpent: true }) },
    confirmDiscard,
    onSettled: clearRedactionBusy,
    watchDocument,
  })
  const draftNodeId = redaction.hasDraft ? redaction.mode.nodeId : null
  useLayoutEffect(() => { redactDraftRef.current = draftNodeId }, [draftNodeId])
  useLayoutEffect(() => { redactWorkingRef.current = redaction.working }, [redaction.working])
  // The keys must never act on an entry that is not shown: moved into a closed folder, the folder closed by
  // undo/redo, a tag view left, redaction bars applied or dropped. Then the folder takes its place.
  const mayBeHidden = viewActive || !!draftNodeId || redaction.working
  useLayoutEffect(() => {
    const shown = !mayBeHidden && state?.tree && selectionAfterClosing(state.tree, selectedIds, selected?.id ?? null)
    if (!shown) return
    /* eslint-disable react-hooks/set-state-in-effect -- intentional: no render may leave a hidden entry chosen */
    setSelectedIds(shown.ids)
    setAnchorId(shown.primaryId)
    showPrimary(findNode(state.tree, shown.primaryId))
    /* eslint-enable react-hooks/set-state-in-effect */
  }, [mayBeHidden, state, selectedIds, selected, setSelectedIds, setAnchorId, showPrimary])
  // Back from a tag view the whole tree is there again: bring the chosen entry into sight.
  const fromView = useRef(false)
  useEffect(() => {
    if (viewActive) { fromView.current = true; return }
    if (!fromView.current) return
    const row = document.querySelector('.tree-pane .row.primary')
    if (row || !selected) fromView.current = false
    row?.scrollIntoView?.({ block: 'nearest' })
  }, [viewActive, selected])
  const redactable = !!(selected && !selected.is_folder && selected.pdf_length > 0 && !viewActive && selectedIds.length <= 1)
  const startRedaction = (node) => {
    if (!node || node.is_folder || viewActive) return
    if (redaction.active && redaction.mode?.nodeId === node.id) return // already on: entering again would drop the bars
    if ((selected?.id !== node.id || selectedIds.length !== 1) && select(node) === false) return
    setPreviewFor(null) // redact the real (applied) version, never a transient compression preview
    setGrab(null) // the mode swallows Insert/arrows: an open keyboard carry is cancelled like Esc
    redaction.enter(node)
  }
  const toggleRedaction = () => { if (redaction.active) redaction.leaveAsking(); else if (redactable) startRedaction(selected) }
  const forgoBackup = async () => {
    if (!window.confirm(t('Ohne Sicherungskopie ist die ungeschwärzte Fassung nach dem Speichern unwiederbringlich verloren – bitte bestätigen.'))) return
    const resp = await run(core.forgoOriginalBackup(session, true))
    if (resp?.ok) { setNotice(t('Beim Speichern wird keine Sicherungskopie der Originaldatei angelegt.')); redaction.closeResult() }
    // the redaction itself is done: a refused forgo must not read as „Schwärzen fehlgeschlagen … nicht
    // verändert“ (audit round 10); the backup will be made, the error line says why
    else if (resp?.error) { redaction.closeResult(); setError(resp.error) }
  }

  // --- folder collapse/expand (persisted: SetCollapsed / SetAllCollapsed) ---
  // `id` null = all folders. Not in a view (it shows every folder open) and not while redacting
  // (the bars belong to the entry; the keys act on them then).
  const leaveHidden = useCallback((id) => {
    if (!state?.tree || viewActive || redaction.active) return
    const next = selectionAfterClosing(state.tree, selectedIds, selected?.id ?? null, id)
    if (!next) return
    setSelectedIds(next.ids)
    showPrimary(findNode(state.tree, next.primaryId))
    setAnchorId(next.primaryId)
  }, [state, viewActive, redaction.active, selectedIds, selected, setSelectedIds, showPrimary, setAnchorId])
  const setCollapsedFor = useCallback((id, val) => {
    if (val) leaveHidden(id)
    return dispatch({ type: 'SetCollapsed', node_id: id, collapsed: val })
  }, [dispatch, leaveHidden])
  const toggleCollapse = useCallback((id) => {
    const n = state?.tree && findNode(state.tree, id)
    if (n) setCollapsedFor(id, !n.collapsed)
  }, [state, setCollapsedFor])
  const expandAll = useCallback(() => dispatch({ type: 'SetAllCollapsed', collapsed: false }), [dispatch])
  const collapseAll = useCallback(() => {
    leaveHidden(null)
    return dispatch({ type: 'SetAllCollapsed', collapsed: true })
  }, [dispatch, leaveHidden])

  // Stable callback + no-op guard: an inline onPage was recreated every render,
  // churning <Preview>'s fetch effect into a loop (constant "Vorschau lädt").
  const onPageInfo = useCallback((page, total) => {
    setPageInfo((p) => (p && p.page === page && p.total === total ? p : { page, total }))
  }, [])

  // total pages in this document (sum of leaf page counts) — for the cache "n / m"
  const docPages = useMemo(() => {
    let n = 0
    const walk = (node) => {
      if (!node) return
      if (!node.is_folder) n += node.pdf_length || 0
      ;(node.children || []).forEach(walk)
    }
    walk(state?.tree)
    return n
  }, [state?.tree])

  // Delete the whole selection (one undo), resolving folder/child overlaps first,
  // then focus the next remaining node.
  const deleteSelection = useCallback((idsOverride) => {
    const tree = state?.tree
    if (viewActive) return // a filtered folder may hide non-matching children → deleting it would remove them silently
    if (refuseWhileRedacting()) return // a running redaction finishes on this entry first
    const ids = Array.isArray(idsOverride) ? idsOverride : (selectedIds.length ? selectedIds : (selected ? [selected.id] : []))
    if (!ids.length || !tree) return
    const toDelete = resolveSel(ids, { warnNone: true })  // data layer rejects mixed
    if (!toDelete || !toDelete.length) return
    // pick the next node to focus: first still-present row after the deletion, else before
    const order = visibleOrder(tree)
    const delSet = new Set(toDelete)
    const treeIx = buildIndex(tree)
    const gone = (id) => {
      if (delSet.has(id)) return true
      for (let p = treeIx.get(id)?.parent; p; p = treeIx.get(p.id)?.parent) if (delSet.has(p.id)) return true
      return false
    }
    const firstIdx = order.findIndex((e) => gone(e.id))
    // an entry hidden in a closed folder has no neighbour: choose nothing, never the first row
    const nextId = firstIdx < 0 ? null : (order.slice(firstIdx + 1).find((e) => !gone(e.id))
      || order.slice(0, firstIdx).reverse().find((e) => !gone(e.id)))?.id || null
    // redaction draft: deleting its entry drops it (ask first); deleting another entry (context
    // menu) keeps the draft's entry selected instead of moving the selection away
    const draftId = redactDraftRef.current
    if (draftId && gone(draftId) && !confirmDiscard()) return
    const keepId = draftId && !gone(draftId) ? draftId : null
    change(core.dispatch(session, { type: 'DeleteMany', node_ids: toDelete }), (answer) => {
      const resp = newest(answer)
      apply(resp)
      if (resp?.ok) {
        if (String(liveRef.current.selectedIds) !== String(selectedIds)) { afterChange(resp); return } // chosen meanwhile: stays chosen
        setDirty(resp.dirty ?? true) // false: undone before this answer came
        setGrab(null) // the carry's tree still holds the deleted entries
        const focusId = keepId || nextId
        setSelectedIds(focusId ? [focusId] : [])
        showPrimary(focusId ? findNode(resp.tree, focusId) : null)
        setAnchorId(focusId)
      }
    })
  }, [selectedIds, selected, state, session, change, apply, newest, resolveSel, viewActive, showPrimary, setSelectedIds, setAnchorId, confirmDiscard, refuseWhileRedacting, afterChange])


  // 2+ selected sibling leaves → the ids that can be merged into one PDF, in
  // DOCUMENT order (else null) — pure logic in lib/selection.js (unit-tested there)
  const treeIndex = useMemo(() => buildIndex(state?.tree), [state?.tree])
  const mergeable = useMemo(() => mergeableIds(state?.tree, selectedIds, treeIndex), [state?.tree, selectedIds, treeIndex])

  // the selected node objects (for the multi-select tag editor, #7)
  const selectedNodes = useMemo(
    () => (state?.tree ? selectedIds.map((id) => treeIndex.get(id)?.node).filter(Boolean) : []),
    [state?.tree, selectedIds, treeIndex],
  )

  // 2+ selected nodes (any depth) → group into a new folder. The folder goes in
  // their common parent if they share one, else at the root (always safe).
  const docTree = state?.tree
  const groupable = useMemo(() => {
    if (selectedIds.length < 2 || !docTree) return null
    if (selectedIds.some((id) => !treeIndex.has(id))) return null
    const parents = selectedIds.map((id) => treeIndex.get(id).parent?.id)
    const parentId = new Set(parents).size === 1 && parents[0] != null ? parents[0] : docTree.id
    return { ids: selectedIds, parentId }
  }, [docTree, selectedIds, treeIndex])

  // group the selection into a new folder, resolving folder/child overlaps first
  const groupSelection = (name) => {
    if (viewActive || !name || !groupable || !state?.tree) return
    const ids = resolveSel(groupable.ids)
    if (!ids || !ids.length) return
    const parents = ids.map((id) => findParent(state.tree, id)?.id)
    const parentId = new Set(parents).size === 1 && parents[0] != null ? parents[0] : state.tree.id
    dispatch({ type: 'GroupIntoFolder', node_ids: ids, parent_id: parentId, name, new_id: null, index: null })
  }

  // Open a leaf in the PDF-Tool (binds + locks the node, opens a bound window where the
  // user can add text / fill forms and save back). Folders have no PDF → core refuses
  // them; the context-menu entry is leaf-only, and we mirror that guard here.
  const openInPdfTool = (node) => {
    if (!session || !node || node.is_folder) return
    run(core.openNodeInPdftool(session, node.id)).then((resp) => {
      if (resp && resp.ok === false) setError(resp.error || t('PDF-Tool konnte nicht geöffnet werden.'))
    })
  }

  // New folder at the selection (planned #8): inside a selected folder, as a sibling
  // after a selected leaf, else at the root — with a naming dialog (default pre-filled).
  const addFolderAtSelection = () => {
    if (viewActive || !state?.tree) return
    const target = newFolderTarget(state.tree, selected?.id)
    const raw = window.prompt(t('Name des neuen Ordners'), t('Neuer Ordner'))
    const name = raw != null ? raw.trim() : null
    if (!name) return
    dispatch({ type: 'AddFolder', parent_id: target.parentId, name, index: target.index, new_id: null })
  }

  const openFile = () => {
    if (refuseWhileFiling()) return
    if (refuseWhileRedacting()) return // a running redaction finishes on this document first
    if (unsaved && !window.confirm(t('Eine andere Datei öffnen und die ungespeicherten Änderungen verwerfen?'))) return
    if (redactDraftRef.current && !confirmDiscard()) return // opening another file ends the redaction mode
    const opened = run(core.openFile(session)).then((resp) => { adoptOpened(resp); return resp })
    openingRef.current = opened
    opened.then((resp) => offerRepair(resp, session))
  }

  // --- DATEV mode (v3.10.0; ops delegate to the host, no-ops when mode is off) ---
  const datevProvenance = state?.tree?.datev || null
  const datevConnected = isDatevConnected(datevProvenance)
  const patchProvenance = (prov) =>
    setState((p) => (p?.tree ? { ...p, tree: { ...p.tree, datev: prov } } : p))
  // Flip mode; the [datevMode] poll effect then re-arms and tracks the (background) connection,
  // so a runtime enable shows „verbinde…" → connected instead of latching on the single response.
  const datevToggling = useRef(false) // AP-2: ignore a second click while a toggle is in flight
  const toggleDatevMode = () => {
    if (datevToggling.current) return undefined
    datevToggling.current = true
    return run(core.setDatevMode(!datevMode))
      .then((s) => { if (s?.ok) setDatevMode(!!s.datev_mode); else if (s?.error) setError(s.error) })
      .finally(() => { datevToggling.current = false })
  }
  // Drawn bars exist only in this window. Whoever hands the document on (save, export, DATEV) must
  // know that it leaves unredacted; `ids` limits the question to an export that holds the entry.
  const confirmUnapplied = (ids = null) => {
    const draft = redactDraftRef.current
    if (!draft || (ids && !ids.some((id) => id === draft || isAncestorOf(state?.tree, id, draft)))) return true
    return window.confirm(t('Die gezogenen Schwärzbalken sind noch nicht angewendet: Die Datei enthält den Beleg ungeschwärzt. Trotzdem fortfahren?'))
  }
  // DATEV has it and nothing failed; the document has no file of its own yet and stays unsaved.
  const filedUnbound = (done) => `${t(done)} — ${t('lokal noch nicht gespeichert')}`
  const saveToDatev = () => {
    if (datevServiceConnected !== true) {  // never attempt a write-back without a connection
      setError(t('Keine Verbindung zur DATEV-Schnittstelle — nicht zurückgeschrieben.')); return undefined
    }
    if (!confirmUnapplied()) return undefined
    const epoch = docEpoch.current
    return run(core.saveToDatev(session)).then(async (res) => {
    await openingRef.current
    if (res?.stale || epoch !== docEpoch.current) {
      // the answer belongs to the previous document: no provenance, dirty state or
      // fallback save for the one shown now
      const done = t('Nach DATEV zurückgeschrieben')
      if (res?.ok && !res.local_error) setNotice(datevSavedNotice(done, res))
      else if (res?.ok) setError(`${done} — ${localizeMessage(t, res.local_error)}`)
      else if (res?.verdict === 'declined') setError(t('Das Dokument wurde währenddessen gewechselt – lokal nicht gespeichert.'))
      else if (res) setError(res.error || t(datevVerdictKey(res.verdict)))
    } else if (res?.ok) {
      if (res.provenance) patchProvenance(res.provenance)
      clearSeen(res) // the refusal of an earlier attempt is over
      if (res.verdict === 'checked_out_self') {
        // The DATEV doc is checked out by ME → an API write-back is impossible; the local working
        // copy was saved instead and the user checks it in via DATEV.
        noteSaved(res)
        setNotice(datevSavedNotice(t('In die ausgecheckte Datei gespeichert — bitte in DATEV einchecken'), res))
      } else if (res.local_unbound) {
        setNotice(filedUnbound('Nach DATEV zurückgeschrieben'))
      } else if (res.local_error) {
        // DATEV got the edit, but the parallel local save failed. Say BOTH facts (an error
        // alone would read as "the write-back failed") and KEEP the document dirty so the
        // user can re-save the local copy to a writable location.
        setError(`${t('Nach DATEV zurückgeschrieben, aber lokal nicht gespeichert.')} ${localizeMessage(t, res.local_error)}`)
      } else {
        // The host saved the bound local file in parallel (no Save As prompt). Show the saved
        // file name so the format is explicit — a .belegtool bundle (organizer) vs the plain
        // .pdf of a DATEV checkout — so the user can always tell WHICH format landed on disk.
        // Still dirty when a flat PDF could not carry the tree changes.
        noteSaved(res)
        setNotice(datevSavedNotice(t('Nach DATEV zurückgeschrieben'), res))
      }
    } else if (res && res.verdict === 'declined') {
      // "Nein" in the confirm = only update the local file, no DATEV push.
      saveFile()
    } else if (res) {
      // Nothing was overwritten in DATEV (guard refused / network error). Explain why and
      // OFFER the filesystem save fallback the design promises, so the edit isn't lost.
      // A guard verdict (locked/conflict_*/no_structure_item) has a localized message; the
      // 'error' verdict (mid-write network/HTTP failure) carries the real cause in res.error
      // — show THAT, not the generic fallback (which would hide why it failed).
      const guard = res.verdict && res.verdict !== 'error'
      const who = res.checkout_by ? ` (${res.checkout_by})` : ''  // locked → WHO has it checked out
      const refusal = (guard ? t(datevVerdictKey(res.verdict)) : localizeMessage(t, res.error || 'DATEV-Rückschreiben fehlgeschlagen.')) + who
      refusalRef.current = refusal
      setError(refusal)
      saveFile()
    }
    })
  }
  // Open the filing dialog: load the client list + folder/register tree first. No client data
  // (no connection / master-data unavailable) ⇒ the dialog shows the reason and filing is
  // disabled (the user's rule). The dialog collects Mandant + folder/register + Belegdatum +
  // Veranlagungszeitraum (year/month), then submitDatevFile files it.
  const fileToDatev = () => {
    if (datevServiceConnected !== true) {  // never attempt filing without a connection
      setError(t('Keine Verbindung zur DATEV-Schnittstelle — nicht abgelegt.')); return
    }
    if (!confirmUnapplied()) return
    if (refuseWhileFiling()) return
    const tok = ++fileDlgTok.current
    setDatevFileDialog({ open: true, loading: true, clients: [], placements: [], error: null })
    // a late response must not reopen a dialog the user already cancelled/submitted (W-7)
    const fill = (next) => setDatevFileDialog((prev) => (prev ? next : prev))
    Promise.all([core.datevClients(), core.datevPlacements()]).then(([c, p]) => {
      if (tok !== fileDlgTok.current) return  // cancelled / document changed meanwhile (R7-D6)
      if (!c?.ok) {
        fill({ open: true, loading: false, clients: [], placements: [],
          error: c?.error || t('Mandantenliste nicht verfügbar') })
        return
      }
      fill({ open: true, loading: false, clients: c.clients || [],
        placements: (p?.ok && p.folders) || [], error: null })
    }).catch((e) => {
      if (tok !== fileDlgTok.current) return
      fill({ open: true, loading: false, clients: [], placements: [], error: String(e) })
    })
  }
  const submitDatevFile = (opts) => {
    fileDlgTok.current += 1
    setDatevFileDialog(null)
    if (refuseWhileFiling()) return
    filingRef.current = true
    const epoch = docEpoch.current
    run(core.datevFile(session, opts)).then((res) => {
      if (res?.ok && (res.stale || epoch !== docEpoch.current)) {
        // The document was replaced while filing: the DATEV document exists, but its link was
        // NOT adopted into the new document — don't touch its provenance/dirty state (R7-D1).
        setNotice(null)
        setError(`${t('In DATEV abgelegt')} — ${t(res.local_error || 'Das Dokument wurde während des Ablegens gewechselt – Verknüpfung nicht übernommen.')}`)
      } else if (res?.ok) {
        if (res.provenance) patchProvenance(res.provenance)
        if (res.local_unbound) {
          clearSeen(res)
          setNotice(filedUnbound('In DATEV abgelegt'))
        } else if (res.local_error) {
          // Filed to DATEV, but the bound .belegtool couldn't be saved with the new link.
          // Say both facts and keep the document dirty so the link can be re-saved locally.
          setError(`${t('In DATEV abgelegt, aber lokal nicht gespeichert.')} ${localizeMessage(t, res.local_error)}`)
        } else {
          noteSaved(res)
          clearSeen(res)
          setNotice(datevSavedNotice(t('In DATEV abgelegt'), res))
        }
      } else if (res) setError(res.error || t('DATEV-Ablage fehlgeschlagen.'))
    }).finally(filingOver)
  }

  // Only OUR failure goes on success. A DATEV refusal stays readable: the failure of the saving offered after
  // it stands behind it and goes alone.
  const saveErrorRef = useRef(null)
  const refusalRef = useRef(null)
  const behindRefusal = (text) => `${refusalRef.current} ${localizeMessage(t, text)}`
  const onSaved = (resp, mode, store, epoch) => {
    if (resp?.ok) {
      const [failure, refusal] = [saveErrorRef.current, refusalRef.current]
      setError((cur) => (cur === failure ? null : cur && failure && cur === behindRefusal(failure) ? refusal : cur))
    }
    if (resp?.ok && (resp.stale || epoch !== docEpoch.current)) {
      setNotice(t('Gespeichert')) // written, but another document is shown now
    } else if (resp?.code === 'confirm_overwrite') {
      setOverwriteAsk({ path: resp.path, name: resp.name, backup: resp.backup, mode, store })
    } else if (resp?.ok) {
      noteSaved(resp); setNotice(t('Gespeichert'))
      // AC-3: the first Save-As of an untitled document renames the root; adopt it so the title refreshes.
      const { tree, rev, can_undo, can_redo } = newest(resp)
      // it can overtake the answer of a change that took the chosen entry away
      if (tree && liveRef.current.selectedIds.some((id) => !findNode(tree, id))) reselect(tree)
      if (tree) setState((prev) => (prev ? { ...prev, tree, rev, can_undo, can_redo, ...(resp.name ? { name: resp.name } : {}) } : prev))
      if (mode === 'as') {
        // Save As to another path drops the DATEV link in the backend (the page's own badge state
        // is not part of the tree) — re-read the document state so badge / write-back button follow (R5-D2b).
        core.docState(session).then((r) => {
          // another document was opened meanwhile → this answer belongs to the old one (R5N-3)
          if (!r?.ok || epoch !== docEpoch.current || (r.session && r.session !== session)) return
          patchProvenance(r.tree?.datev || null)
          if (!r.tree?.datev) setDatevOpen(null)
        }).catch(() => {})
      }
    }
    else if (resp?.error && resp.error !== 'cancelled') { // failed write must not be silent (W-2)
      const refusal = refusalRef.current
      saveErrorRef.current = resp.error
      setError(resp.error, (cur) => (refusal && cur?.startsWith(refusal) ? behindRefusal(resp.error) : resp.error))
    }
  }
  // In-flight guard (aa4 HA-1c): a double click / Ctrl+S key-repeat must not queue a flood of saves.
  const savingRef = useRef(false)
  const doSave = (mode, store) => {
    savingRef.current = true
    const epoch = docEpoch.current
    return run(mode === 'as' ? core.saveFileAs(session, store) : core.saveFile(session, store))
      .then((resp) => onSaved(resp, mode, store, epoch))
      .finally(() => { savingRef.current = false })
  }
  const overwriteOriginal = () => {
    const { path, mode, store } = overwriteAsk
    setOverwriteAsk(null)
    savingRef.current = true
    const epoch = docEpoch.current
    return run(core.overwriteOriginal(session, path, store))
      .then((resp) => onSaved(resp, mode, store, epoch))
      .finally(() => { savingRef.current = false })
  }
  // Preflight: only ask about alternatives when there are some to embed; else save straight.
  const preflightSave = (mode) => {
    if (savingRef.current) return undefined
    savingRef.current = true
    return run(core.saveInfo(session)).then((info) => {
      if (info?.ok && info.has_alternatives) { savingRef.current = false; setSaveAsk({ mode, count: info.count }) }
      else doSave(mode, true)
    }, (e) => { savingRef.current = false; throw e })
  }
  const saveFile = () => preflightSave('in')
  // HA-5: a failed new_window ({ok:false,error}) must be visible, not silently ignored
  const newWindow = () => run(core.newWindow()).then((r) => {
    if (r && r.ok === false && r.error && r.error !== 'cancelled') setError(r.error)
  })
  const saveFileAs = () => preflightSave('as')
  const askedSave = () => (confirmUnapplied() ? saveFile() : undefined)
  const askedSaveAs = () => (confirmUnapplied() ? saveFileAs() : undefined)

  // export to a TOC PDF. nodeIds = null → the WHOLE document (toolbar button);
  // the context menu passes specific ids for an explicit selection export.
  // a tag view hides entries, but a folder (or the document) still stands for all of them
  const confirmHidden = (ids, row = null) => {
    const n = viewActive ? countHiddenLeaves(state?.tree, row ?? treeForView, ids) : 0
    return !n || window.confirm(t('Das betrifft auch in dieser Tag-Ansicht nicht sichtbare Belege: {n}. Trotzdem fortfahren?', { n }))
  }
  const exportPdf = (nodeIds = null, row = null) => {
    if (refuseWhileFiling()) return undefined
    let ids = nodeIds
    if (Array.isArray(nodeIds)) {  // a selection → resolve folder/child overlaps first
      ids = resolveSel(nodeIds)
      if (!ids || !ids.length) return undefined
    }
    if (!confirmHidden(ids, row) || !confirmUnapplied(ids)) return undefined
    setExportAsk({ ids })  // ask TOC/index/bookmarks options, then the native save dialog
    return undefined
  }
  const doExport = (options) => {
    const ids = exportAsk?.ids ?? null
    setExportAsk(null)
    // #export-to-DATEV: file the exported PDF(s) as new DATEV document(s) under the same
    // client instead of writing to disk (every split part becomes its own document).
    if (options?.to_datev) {
      if (refuseWhileFiling()) return undefined
      filingRef.current = true
      return run(core.datevExport(session, ids, options)).then((res) => {
        if (res?.ok) { clearSeen(res); setNotice(t('In DATEV abgelegt ({n} Dokumente)', { n: res.parts })) }
        else if (res) {
          // name the parts that did NOT land so the user can retry exactly those (R7-D7)
          const failed = (res.filed || []).filter((f) => !f.ok).map((f) => f.name).filter(Boolean)
          const base = res.error ? localizeMessage(t, res.error) : t('DATEV-Ablage fehlgeschlagen.')
          setError(failed.length ? `${base} ${t('Nicht abgelegt: {names}', { names: failed.join(', ') })}` : base)
        }
      }).finally(filingOver)
    }
    return run(core.exportPdf(session, ids, options)).then((resp) => {
      if (resp?.ok) {
        clearSeen(resp)
        const entries = t(resp.count === 1 ? 'Eintrag' : 'Einträge')
        let base = t('PDF exportiert ({count} {entries})', { count: resp.count, entries })
        if (resp.paths && resp.paths.length > 1) base += ` — ${t('{n} Dateien', { n: resp.paths.length })}`
        // resp.warning is a German backend message ("Ohne Seiten übersprungen: …")
        // with dynamic names — localize it before composing the (translated) notice.
        setNotice(resp.warning ? `${base} — ${localizeMessage(t, resp.warning)}` : base)
      }
      else if (resp?.error && resp.error !== 'cancelled') setError(resp.error)
    })
  }

  // Open the CURRENTLY DISPLAYED view (filtered/grouped) as a fresh, editable window:
  // a real copy of just the shown nodes in normal tree order (grouping not applied).
  // The new document is named after the used tag, prefixed onto the old name.
  const openViewInNewWindow = () => {
    const ids = displayedNodeIds(treeForView)
    if (!ids.length) return
    const tag = tagSearch.trim()
    const oldName = state?.tree?.name || ''
    const name = tag ? `${tag} - ${oldName}`.trim() : oldName
    run(core.openViewInNewWindow(session, ids, name)).then((resp) => {
      if (resp?.ok) setNotice(t('Ansicht in neuem Fenster geöffnet ({count})', { count: resp.count }))
      else if (resp?.error && resp.error !== 'cancelled') setError(resp.error)
    })
  }

  // keyboard shortcuts (nav + carry-move + Ctrl-shortcuts; ignored while typing,
  // and fully disabled while any modal dialog or context menu is open)
  // the keys of the window (F2 in the tree too) stop while a dialog or menu lies over it
  const covered = !!(saveAsk || exportAsk || helpOpen || menu || datevFileDialog?.open || overwriteAsk || redaction.ask || redaction.result)
  const onShownOrder = useKeyboard({
    enabled: !!session && !covered, reorderEnabled: !viewActive, viewActive, skipId: isGroupNode, tree: viewActive ? treeForView : state?.tree, selected, selectedIds, grab, setGrab,
    select, dispatch, moveMany: onMoveMany,
    // synthetic group folders don't exist in the core → no collapse/expand there (W-8)
    setCollapsedFor: viewActive && groupBy ? noop : setCollapsedFor, saveFile: askedSave, openFile, exportPdf,
    newWindow, undo, redo, deleteSelection,
    canUndo: state?.can_undo, canRedo: state?.can_redo,
    redactionActive: redaction.active,
    redactionUndo: redaction.undo, redactionRedo: redaction.redo,
  })

  if (!state && !error) {
    return (
      <div className="app loading">
        <div className="spinner big" />
        <p className="status">{t('Verbinde mit Core…')}</p>
      </div>
    )
  }

  return (
    <div className={`app${busy ? ' busy' : ''}${tagsOn ? '' : ' tags-off'}`}>
      <header>
        <h1 title={state?.tree?.name || config?.app_name || 'DigitalerUnterlagenOrdner'}>{state?.tree?.name || config?.app_name || 'DigitalerUnterlagenOrdner'}{dirty ? ' •' : ''}</h1>
        <Toolbar
          onOpen={openFile}
          onNewWindow={newWindow}
          onImport={() => handleImport(core.importDialog(session, importTarget()))}
          onSave={askedSave}
          onSaveAs={askedSaveAs}
          onExport={() => exportPdf(selectedIds.length ? selectedIds : null)}
          onAddFolder={addFolderAtSelection}
          onUndo={undo} onRedo={redo} onToggleTags={toggleTags}
          onHelp={() => setHelpOpen(true)}
          lang={lang} setLang={setLang}
          dirty={dirty} selectedCount={selectedIds.length}
          // a document step could replace or remove the entry under unapplied bars: the bars' own
          // undo is Ctrl+Z / the panel buttons; the document's waits until they are applied or dropped
          canUndo={state?.can_undo && !draftNodeId} canRedo={state?.can_redo && !draftNodeId}
          tagsOn={tagsOn} busy={busy} editLocked={viewActive}
          onRedact={toggleRedaction} redactEnabled={(redactable || redaction.active) && !redaction.working} redactActive={redaction.active}
        />
        <DatevBar
          datevMode={datevMode} connected={datevConnected}
          serviceConnected={datevServiceConnected}
          sourceName={datevProvenance?.source_name || datevOpen?.source_name}
          checkedOutAtOpen={!!datevOpen?.checked_out_at_open}
          onToggleMode={toggleDatevMode} onSaveBack={saveToDatev} onFile={fileToDatev}
          busy={!!busy}
        />
      </header>

      <div className="body">
        <div className="pane tree-pane" style={{ flex: `0 0 ${treeWidth}px` }}>
          {tagsOn && (
            <TagViewBar search={tagSearch} setSearch={setTagSearch}
              grouped={groupBy} setGrouped={setGroupBy} active={viewActive}
              onReset={() => { setTagSearch(''); setGroupBy(false) }}
              onOpenInNewWindow={filterActive ? openViewInNewWindow : undefined} />
          )}
          {state && (
            <Tree
              node={treeForView}
              selectedIds={selectedIds}
              primaryId={selected?.id}
              grabbedId={grab?.id}
              forceExpand={!!grab || viewActive}
              renameDisabled={covered || !!grab}
              reorderDisabled={viewActive || !!grab /* a carried entry: the rows are a preview */}
              onToggleCollapse={toggleCollapse}
              onSelect={select}
              onContext={(x, y, node) => { if (!isGroupNode(node.id)) onShownOrder(() => setMenu({ x, y, node })) }}
              onMove={onMove}
              onMoveMany={onMoveMany}
              levelsFor={levelsFor}
              onRename={(id, name) => {
                const n = findNode(state.tree, id)
                if (n && name && name.trim() && name.trim() !== n.name) dispatch({ type: 'Rename', node_id: id, name: name.trim() })
              }}
              onDropFiles={onDropFiles}
              pending={pending}
            />
          )}
        </div>
        <div className="splitter" role="separator" aria-orientation="vertical" tabIndex={0}
          aria-valuenow={treeWidth} aria-valuemin={treeMin} aria-valuemax={treeMax}
          onMouseDown={startResize} onKeyDown={onSplitterKey} title={t('Breite der Baumansicht ziehen')} />
        <PreviewPane
          previewRef={previewRef} tagsOn={tagsOn} selected={selected} selectedNodes={selectedNodes}
          docTags={allTags(state?.tree)} dispatch={dispatch} session={session}
          onPreview={onPreview} defaultDpi={config?.default_dpi ?? 150}
          onCompressionResolved={setUndecided}
          windowed={windowed} pages={pages} pageInfo={pageInfo}
          zoom={zoom} setZoom={setZoom} previewReq={previewReq}
          onPageInfo={onPageInfo} busy={busy} redaction={redaction}
        />
      </div>

      <ContextMenu menu={menu} dispatch={dispatch} onClose={() => setMenu(null)} mergeIds={mergeable} group={groupable} onExport={exportPdf} confirmHidden={confirmHidden} onDelete={deleteSelection} onGroup={groupSelection} onOpenInPdfTool={openInPdfTool} onRedact={startRedaction} selectedIds={selectedIds}
        onSetCollapsed={setCollapsedFor} onExpandAll={expandAll} onCollapseAll={collapseAll} statuses={config?.statuses ?? []} editLocked={viewActive} draftId={draftNodeId} />

      {saveAsk && (
        <SaveDialog count={saveAsk.count}
          onCancel={() => setSaveAsk(null)}
          onChoose={(store) => { const m = saveAsk.mode; setSaveAsk(null); doSave(m, store) }} />
      )}

      {overwriteAsk && (
        <OverwriteDialog name={overwriteAsk.name} backup={overwriteAsk.backup}
          onCancel={() => setOverwriteAsk(null)}
          onOverwrite={overwriteOriginal}
          onSaveAs={() => { setOverwriteAsk(null); saveFileAs() }} />
      )}

      {exportAsk && (
        <ExportDialog hasTags={allTags(state?.tree).length > 0}
          datevAvailable={datevMode && datevConnected}
          onCancel={() => setExportAsk(null)} onChoose={doExport} />
      )}

      {datevFileDialog?.open && (
        <DatevFileDialog
          clients={datevFileDialog.clients} placements={datevFileDialog.placements}
          loading={datevFileDialog.loading} error={datevFileDialog.error}
          currentYear={new Date().getFullYear()} defaultName={baseTree?.name || ''}
          onSubmit={submitDatevFile} onCancel={() => { fileDlgTok.current += 1; setDatevFileDialog(null) }} />
      )}

      {redaction.ask && (
        <RedactionConfirmDialog name={selected?.name || ''} summary={redaction.summary} rasterizeAll={redaction.rasterizeAll}
          warnings={redaction.ask.warnings} searchWarnings={redaction.search.warnings} working={redaction.working}
          onConfirm={redaction.confirm} onCancel={redaction.cancelAsk} />
      )}
      {redaction.result && (
        <RedactionResultDialog result={redaction.result} name={selected?.name || ''} canForgoBackup
          forgoBusy={!!busy} onForgoBackup={forgoBackup} onClose={redaction.closeResult} />
      )}

      {helpOpen && (
        <Suspense fallback={null}>
          <HelpModal lang={lang} onClose={() => setHelpOpen(false)} />
        </Suspense>
      )}

      {dropActive && (
        <div className="drop-overlay">
          <div className="drop-overlay-badge">
            📥 {t('Dateien ablegen — auf eine Position im Baum (rein/zwischen) für ein genaues Ziel, sonst in {target}', { target: selected?.is_folder ? displayName(t, selected.name) : t('oberste Ebene') })}
          </div>
        </div>
      )}

      <StatusBar docPages={docPages}>
        <Messages error={error ? `⚠ ${localizeMessage(t, error)}` : ''} notice={notice ? `✓ ${notice}` : ''}
          onCloseError={() => setError(null)} onCloseNotice={() => setNotice(null)} />
      </StatusBar>
    </div>
  )
}
