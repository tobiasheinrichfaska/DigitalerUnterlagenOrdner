// PDF-Tool surface (see docs/pdf-tool.md). Renders the BOUND PDF and lets the user
// add text (FreeText / typewriter) and fill forms, then save it back into the node:
//   PDF.js saveDocument() bakes the additions in as real FreeText annotations + form
//   values → bytes → bridge.save_node_back(session, b64) → SetNodeBytes on the node.
// Self-authored text round-trips: reopening the node loads the annotations back into
// the editor as editable objects (PDF.js re-loads its own annotations).
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { EventBus, PDFViewer, PDFLinkService, LinkTarget } from 'pdfjs-dist/web/pdf_viewer.mjs'
import 'pdfjs-dist/web/pdf_viewer.css'
import { chooseSource, readyBridge, base64ToUint8, uint8ToBase64, datevAction, createDirtyReporter, saveFailure } from './source.js'
import { openFileDialog } from './fileDialog.js'
import { savePdf } from './overwrite.js'
import { openOverwriteDialog } from './overwriteDialog.js'
import { datevSavedNotice, datevVerdictKey } from '../lib/datev.js'
import { installDropGuard } from '../lib/dropGuard.js'
import { shieldFields } from './shield.js'
import { openPasswordDialog } from './passwordDialog.js'
import { toolT, applyStaticText, currentLang } from './lang.js'
import { localizeMessage } from '../lib/messages.js'
import {
  clampZoom, zoomIn, zoomOut, zoomLabel, wheelFactor, fitWidthScale, parsePageInput, pageForKey, zoomForKey,
} from './zoom.js'
import { correctNotePosition } from './notePosition.js'

applyStaticText()   // static toolbar text + <html lang> + text-only RTL hook (same language as the organizer)
// Backend/bridge error text is German source text → localize it like the organizer does.
const te = (e) => localizeMessage(toolT, String(e))

// A file/link dropped on this window must never navigate it: pywebview would re-inject the JS
// bridge into the dropped page (security review 2026-11-25, H-3).
installDropGuard(window)

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

// PDF.js v6 fetches its image decoders (wasm) + cmap/standard-font data at render time. DATEV
// documents are SCANS (JBIG2 / JPEG2000), which decode via wasm/jbig2.wasm + wasm/openjpeg.wasm
// — without these served the page count is correct but every page renders BLANK. The vite
// `pdfjsAssets` plugin serves them at /pdfjs/* (dev) and copies them into the build (prod);
// absolute URLs (resolved against baseURI) so the PDF.js worker can fetch them too.
const PDFJS_ASSET_BASE = new URL('pdfjs/', document.baseURI).href
const PDFJS_ASSET_OPTS = {
  cMapUrl: `${PDFJS_ASSET_BASE}cmaps/`,
  cMapPacked: true,
  standardFontDataUrl: `${PDFJS_ASSET_BASE}standard_fonts/`,
  wasmUrl: `${PDFJS_ASSET_BASE}wasm/`,
  iccUrl: `${PDFJS_ASSET_BASE}iccs/`,
}

const container = document.getElementById('viewerContainer')
const eventBus = new EventBus()
// externalLinkTarget=BLANK: a link in an untrusted PDF must never navigate THIS
// window — pywebview re-injects the full JS bridge into whatever loads here, so a
// same-window navigation would hand window.pywebview.api to a remote page (and
// even a benign link would discard unsaved edits). target=_blank is routed by
// pywebview to the SYSTEM browser. Guarded by e2e "PDF-Tool external links".
const linkService = new PDFLinkService({ eventBus, externalLinkTarget: LinkTarget.BLANK })
const pdfViewer = new PDFViewer({
  container,
  eventBus,
  linkService,
  // ENABLE_FORMS renders AcroForm widgets as interactive HTML inputs;
  // annotationEditorMode=NONE turns the editor infrastructure ON in selection mode
  // (so we can switch to FREETEXT) without starting a tool.
  annotationMode: pdfjsLib.AnnotationMode.ENABLE_FORMS,
  annotationEditorMode: pdfjsLib.AnnotationEditorType.NONE,
})
linkService.setViewer(pdfViewer)

// Signal flags the e2e spec waits on (cheaper than guessing timings).
eventBus.on('textlayerrendered', () => { window.__viewerTextLayerReady = true })
eventBus.on('annotationlayerrendered', () => { window.__viewerFormLayerReady = true })

// State for the save-back wiring.
let bridge = null
let boundSession = null
let pdfDoc = null
let sourceMode = null        // 'session' | 'bridge' | 'url' — DATEV UI for a 'bridge' .pdf or a 'session' node
let datevConnected = false   // the open .pdf is a DATEV checkout (provenance from its path)
let datevCheckedOut = false  // the DATEV doc is checked out at open → no API write-back (use Speichern)
let datevSourceName = ''     // the linked DATEV source file name (for the "verknüpft" badge)
const dirtyRep = createDirtyReporter(() => bridge)  // unsaved-edit flag for the host's close guard
let suggestedName = ''       // default Bezeichnung for the filing dialog (name of the file or entry)

const textBtn = document.getElementById('btn-text')
const saveBtn = document.getElementById('btn-save')
const datevBtn = document.getElementById('btn-datev')
const statusEl = document.getElementById('pdf-status')
// status text is ellipsized in the toolbar (so long errors don't squash the buttons) →
// mirror the full text into the tooltip so the user can still read all of it on hover.
// "<msg> — lokal: <err>" tail for a parallel local save that failed (err is German backend text).
const withLocalError = (msg, err) => (err ? toolT('{message} — lokal: {error}', { message: msg, error: te(err) }) : msg)
let loadWarning = ''  // what a damaged file has lost, shown once it is on screen
const setStatus = (t) => { if (statusEl) { statusEl.textContent = t; statusEl.title = t || '' } }

// --- zoom + page navigation (pure logic in zoom.js) ------------------------------------------
// Everything goes through PDFViewer.currentScale / updateScale / currentPageNumber, so the canvas,
// the text layer and the form/annotation layers are re-laid-out with ONE scale. None of it touches
// the annotation storage → the dirty model is unaffected.
const zoomLabelEl = document.getElementById('zoom-label')
const pageInputEl = document.getElementById('page-input')
const pageTotalEl = document.getElementById('page-total')
const curScale = () => pdfViewer.currentScale || 1
// PDF.js ends the writing of a note when the size changes, and once more when the page has been drawn anew. Nothing of
// it is needed: the note grows with its page.
const keepNoteOpen = (change) => {
  const note = document.activeElement?.closest?.('.freeTextEditor .internal')
  if (!note || !notes || Object.hasOwn(notes, 'commitOrRemove')) { change(); return }
  notes.commitOrRemove = () => {}
  try { change() } finally { delete notes.commitOrRemove }
}
// In between it hides the layers of the page, which takes the keys from the note or the form field being filled: on a
// scan for so long that what was typed on was lost (audit round 101).
new MutationObserver((changes) => {
  for (const { target } of changes) if (target.hidden && target.contains(document.activeElement)) target.hidden = false
}).observe(container, { subtree: true, attributes: true, attributeFilter: ['hidden'] })
const layerOf = pdfjsLib.AnnotationEditorLayer.prototype
const drawnAnew = layerOf.update
layerOf.update = function update(view) { keepNoteOpen(() => drawnAnew.call(this, view)) }
const setScale = (z) => { if (pdfDoc) keepNoteOpen(() => { pdfViewer.currentScale = clampZoom(z) }) }
const gotoPage = (n) => { if (pdfDoc && n) pdfViewer.currentPageNumber = n }
const syncPageUi = () => {
  const total = pdfViewer.pagesCount || 0
  if (pageTotalEl) pageTotalEl.textContent = `/ ${total}`
  if (pageInputEl) { pageInputEl.value = total ? String(pdfViewer.currentPageNumber) : ''; pageInputEl.disabled = !total }
}
// updateScale() computes from the raw scale, which is still UNKNOWN (0) until a scale was set; pagesinit
// below sets the effective default (1) explicitly, and relative zoom waits for the first scalechanging.
let scaleReady = false
eventBus.on('scalechanging', ({ scale }) => {
  scaleReady = true
  window.__viewerScaleReady = true
  if (zoomLabelEl) zoomLabelEl.textContent = zoomLabel(scale)
})
eventBus.on('pagechanging', ({ pageNumber }) => { if (pageInputEl && document.activeElement !== pageInputEl) pageInputEl.value = String(pageNumber) })
eventBus.on('pagesinit', () => {
  // Make the (already effective) default scale explicit so relative zoom has a defined base.
  if (!scaleReady) pdfViewer.currentScale = curScale()
  syncPageUi()
  if (zoomLabelEl) zoomLabelEl.textContent = zoomLabel(curScale())
})
// Their click leaves the keys where they are: in the note or the field being written.
for (const id of ['btn-zoom-in', 'btn-zoom-out', 'btn-zoom-fit', 'btn-save']) document.getElementById(id)?.addEventListener('mousedown', (e) => e.preventDefault())
document.getElementById('btn-zoom-in')?.addEventListener('click', () => setScale(zoomIn(curScale())))
document.getElementById('btn-zoom-out')?.addEventListener('click', () => setScale(zoomOut(curScale())))
document.getElementById('btn-zoom-fit')?.addEventListener('click', () => {
  if (!pdfDoc) return
  const pv = pdfViewer.getPageView(Math.max(0, pdfViewer.currentPageNumber - 1))
  const w1 = pv && pv.viewport ? pv.viewport.width / curScale() : 0
  setScale(fitWidthScale(container.clientWidth, w1, 12))
})
document.getElementById('btn-page-prev')?.addEventListener('click', () => gotoPage(pageForKey('PageUp', pdfViewer.currentPageNumber, pdfViewer.pagesCount)))
document.getElementById('btn-page-next')?.addEventListener('click', () => gotoPage(pageForKey('PageDown', pdfViewer.currentPageNumber, pdfViewer.pagesCount)))
pageInputEl?.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return
  e.preventDefault()
  const p = parsePageInput(pageInputEl.value, pdfViewer.pagesCount)
  if (p) gotoPage(p)
  syncPageUi()
})
pageInputEl?.addEventListener('blur', syncPageUi)
shieldFields()
// Ctrl + wheel zooms about the pointer (a plain wheel keeps scrolling).
container.addEventListener('wheel', (e) => {
  if (!e.ctrlKey || !pdfDoc) return
  e.preventDefault()
  if (!scaleReady) return
  const f = wheelFactor(curScale(), e.deltaY, e.deltaMode)
  if (f === 1) return
  const view = container.getBoundingClientRect()  // PDF.js measures from the container's own parent
  if (typeof pdfViewer.updateScale === 'function') keepNoteOpen(() => pdfViewer.updateScale({ scaleFactor: f, origin: [e.clientX - view.left, e.clientY - view.top] }))
  else setScale(curScale() * f)
}, { passive: false })
// PgUp/PgDn = previous/next page (never while typing in a field / editing text); Ctrl +/−/0 = zoom.
document.addEventListener('keydown', (e) => {
  if (!pdfDoc) return
  const z = zoomForKey(e, curScale())
  if (z !== null) { e.preventDefault(); setScale(z); return }
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return
  const t = e.target
  if (inEditTarget(e) || (t && t.closest && t.closest('input, textarea, select, [contenteditable]'))) return
  const p = pageForKey(e.key, pdfViewer.currentPageNumber, pdfViewer.pagesCount)
  if (!p) return
  e.preventDefault()
  // no page below: on to its end, never back to its top
  if (e.key === 'PageDown' && p === pdfViewer.currentPageNumber) container.scrollBy(0, container.clientHeight * 0.9)
  else gotoPage(p)
})

// Toggle the FreeText (typewriter) tool. NONE = selection/idle, FREETEXT = place text.
let textOn = false
// PDF.js can take text only from here on; without permission to edit the event never comes
let notes = null  // PDF.js' manager of the text notes
eventBus.on('annotationeditoruimanager', (e) => { notes = e.uiManager; if (textBtn) textBtn.disabled = false })
textBtn?.addEventListener('click', () => {
  textOn = !textOn
  textBtn.classList.toggle('on', textOn)
  textBtn.setAttribute('aria-pressed', String(textOn))
  pdfViewer.annotationEditorMode = {
    mode: textOn ? pdfjsLib.AnnotationEditorType.FREETEXT : pdfjsLib.AnnotationEditorType.NONE,
  }
})

// Unsaved-edit tracking (PT-2): PDF.js flags its annotationStorage as modified on every added /
// changed / removed FreeText and every changed form value. The state is pushed to the host
// (HostApi.set_dirty → the window close guard asks before discarding) and mirrored on
// window.__belegDirty like the organizer.
//
// R11-3 (2026-11-28): dirty is derived from OUR OWN state, never from PDF.js' reset signal
// (saveDocument() resets the storage itself BEFORE the bridge write, so a failed save used to
// look clean). dirty = (hash of annotationStorage.serializable) != baseline, where the baseline
// is the load-time snapshot (re-taken on every layer render until the user first touches a
// widget/editor → PDF.js' own setValue calls while rendering radio widgets never count) and,
// after a save, exactly the bytes' snapshot — set only once the bridge reported success.
let dirty = false
let saving = false
// One at a time for everything that saves (save, DATEV write-back, DATEV filing): the DATEV actions
// take their bytes at the start and may write them to the file at the end, which would replace what
// was saved in between; a double click would write to DATEV twice.
const whileSaving = (action) => async () => {
  if (saving) return
  saving = true
  if (saveBtn) saveBtn.disabled = true
  try { await action() } finally {
    saving = false
    if (saveBtn) saveBtn.disabled = !hasBinding()
  }
}
let editVersion = 0          // ++ on every onSetModified
let baseline = null          // storage snapshot considered "saved"; null until first render
let userTouched = false      // the user edited something (input/change/key/pointer on a widget)
window.__belegDirty = false
function setDirty(v) {
  if (dirty === v) return
  dirty = v
  window.__belegDirty = v
  if (saveBtn) saveBtn.classList.toggle('dirty', v)
  if (v) dirtyRep.mark(); else dirtyRep.clear()  // transitions only; a missing/failing bridge is ignored
}
function storageHash() {
  try { return pdfDoc.annotationStorage.serializable.hash || '' } catch { return `v${editVersion}` }
}
function refreshDirty() { if (baseline !== null) setDirty(storageHash() !== baseline) }
function onStorageModified() {
  editVersion += 1
  if (!userTouched) {
    // Render artefact (radio widgets call setValue while rendering): not an edit. Re-baseline and
    // re-arm PDF.js' modified flag so the user's first REAL edit raises the event again.
    baseline = storageHash()
    try { pdfDoc.annotationStorage.resetModified() } catch { /* ignore */ }
    return
  }
  refreshDirty()
}
// Capture what a bake is about to serialize (call synchronously before saveDocument()).
const bakeToken = () => ({ v: editVersion, h: storageHash() })
// Mark saved ONLY after the bridge confirmed; an edit made while the save was in flight stays dirty.
function markSaved(tok) {
  baseline = tok.h
  setDirty(stillTyping() || editVersion !== tok.v || storageHash() !== tok.h)
}
// R12-5: only REAL edit interactions arm userTouched: events targeting a form widget / an editor-layer
// element. Navigation keys (PageDown/arrows/Tab on the page) and scrolling never count.
const EDIT_TARGET = '.annotationLayer, .annotationEditorLayer, .freeTextEditor, [data-annotation-id], [contenteditable]'
const inEditTarget = (e) => !!(e.target && e.target.closest && e.target.closest(EDIT_TARGET))
const touch = (e) => { if (inEditTarget(e)) userTouched = true }
document.addEventListener('input', touch, true)
document.addEventListener('change', touch, true)
document.addEventListener('keydown', touch, true)
document.addEventListener('pointerdown', (e) => { if (inEditTarget(e) || textOn) userTouched = true }, true)
eventBus.on('annotationlayerrendered', () => { if (pdfDoc && !userTouched) baseline = storageHash() })
// PDF.js raises onSetModified only for the FIRST change since its last reset. Changing, moving,
// deleting or undoing an object already in the storage (saved before, or loaded with the document)
// raises nothing, so the storage is compared again after anything that can have changed it.
let typing = false           // text typed into an editor that PDF.js has not committed yet
const stillTyping = () => (typing = typing && !!container.querySelector('.freeTextEditor [contenteditable="true"]'))
let recheckTimer = 0
function recheckDirty() {
  clearTimeout(recheckTimer)
  recheckTimer = 0
  if (!pdfDoc || !userTouched) return
  if (stillTyping()) setDirty(true)
  else refreshDirty()
}
const scheduleRecheck = () => { if (!recheckTimer) recheckTimer = setTimeout(recheckDirty, 50) }
new MutationObserver(scheduleRecheck).observe(container, { subtree: true, childList: true, attributes: true, characterData: true })
document.addEventListener('input', (e) => {
  if (e.target?.closest?.('.freeTextEditor')) typing = true
  scheduleRecheck()
}, true)
document.addEventListener('change', scheduleRecheck, true)

function hasBinding() {
  return !!(bridge && boundSession && pdfDoc)
}

// The plain 💾 Speichern: persist the current PDF.js edits (form values + added FreeText) to
// the bound document AND to disk, via the method that matches HOW the surface was opened: a
// node binding (save_node_back, needs a pdftool binding) vs a directly-opened .pdf 'bridge'
// session (save_pdf_bytes — the bridge open creates NO node binding, so save_node_back rejects
// it). Returns the bridge result.
// A cancelled overwrite carries a local_error so the DATEV fallbacks report that nothing was written.
const NOT_OVERWRITTEN = 'Die Originaldatei wurde nicht überschrieben – zum Überschreiben bitte speichern.'
async function saveLocalPdf(b64) {
  const ask = async (question) => {
    const writeOn = keepWriting()
    const answer = await openOverwriteDialog(question)
    writeOn()
    return answer
  }
  const res = await savePdf({ bridge, session: boundSession, b64, ask })
  return res && res.error === 'cancelled'
    ? { ...res, local_error: NOT_OVERWRITTEN }
    : res
}
async function bakeEdits() {
  const b64 = uint8ToBase64(await pdfDoc.saveDocument())
  return sourceMode === 'session'
    ? bridge.save_node_back(boundSession, b64)
    : saveLocalPdf(b64)
}

// Bake edits into the SESSION ONLY (no disk) before a guarded DATEV op — the on-disk .pdf is
// written by the DATEV op AFTER a successful verdict, so a refused/declined write-back never
// clobbers the local checkout. DATEV is offered for a bridge .pdf AND a node binding
// ('session', file-anew only — setupDatevUi); both bake through update_pdf_bytes
// (session-only write, no disk).
async function bakeForDatev() {
  const b64 = uint8ToBase64(await pdfDoc.saveDocument())
  return bridge.update_pdf_bytes(boundSession, b64)
}

const saveBack = whileSaving(async () => {
  if (!hasBinding()) { setStatus(toolT('Kein gebundener Beleg')); return }
  recheckDirty()  // the click may have committed an editor just now
  // PT-4: nothing edited → nothing to write (a save would replace the node's source and reset
  // its compression decision for byte-identical content).
  // A file opened with damage has no path yet: its repaired version can be saved as it is.
  if (!dirty && !loadWarning) { setStatus(toolT('Keine Änderungen zu speichern.')); return }
  setStatus(toolT('Speichern…'))
  try {
    const tok = bakeToken()
    const res = await bakeEdits()
    if (res && res.error === 'cancelled') { setStatus(loadWarning && te(loadWarning)); return }  // nothing written
    const fail = saveFailure(res)
    if (fail === null) { markSaved(tok); loadWarning = '' }
    setStatus(fail === null ? datevSavedNotice(`${toolT('Gespeichert')} ✓`, res) : toolT('Fehler: {error}', { error: te(fail) }))
  } catch (e) {
    setStatus(toolT('Fehler: {error}', { error: te(e) }))
  }
})
// PDF.js ends the writing of a note whenever it is taken over or loses the focus, and leaves it only selected: what is
// typed next is lost and Backspace deletes the whole note. Remembers the note being written and the place in it (a live
// range, it follows PDF.js' changes); the answer goes on there.
function keepWriting() {
  const note = document.activeElement?.closest?.('.internal')?.closest('.freeTextEditor')
  const selection = window.getSelection()
  const place = note && selection.rangeCount ? selection.getRangeAt(0).cloneRange() : null
  return () => {
    if (!note?.isConnected) return
    note.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }))
    if (!place) return
    selection.removeAllRanges()
    selection.addRange(place)
  }
}
// Ctrl+S like in the organizer, also with Caps Lock on. Taken before PDF.js sees it: its own Ctrl+S ends the note even
// when nothing can be saved now, and knows the small letter only.
document.addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== 's') return
  e.preventDefault() // also while nothing can be saved: never the browser's own "save page"
  e.stopPropagation()
  saveBtn?.click()
}, true)
// By mouse or by key (its click leaves the focus where it is, see the zoom buttons): the focus leaves a form field and a
// note first, that commits what is being typed, and then goes back.
saveBtn?.addEventListener('click', () => {
  const field = document.activeElement?.closest('input, textarea, select')
  const writeOn = keepWriting()
  if (field) saveBtn.focus()
  notes?.commitOrRemove()
  saveBack()
  field?.focus()
  writeOn()
})

// --- DATEV (mode only; this surface opens a DATEV checkout .pdf) -------------
// Bake the current edits into the node first (so the effective bytes DATEV receives reflect
// them), then run the guarded write-back. save_to_datev shows a native confirm before the
// (revision-less, permanent) overwrite. The result names the locally-saved file so the format
// (a plain .pdf for a checkout) is explicit.
const datevWriteBack = whileSaving(async () => {
  if (!hasBinding()) { setStatus(toolT('Kein gebundener Beleg')); return }
  setStatus(toolT('Speichern…'))
  try {
    const tok = bakeToken()
    const b64 = uint8ToBase64(await pdfDoc.saveDocument())
    const saved = await bridge.update_pdf_bytes(boundSession, b64)  // session only; disk write after the guard
    if (!saved || !saved.ok) { setStatus(toolT('Fehler: {error}', { error: te((saved && saved.error) || toolT('unbekannt')) })); return }
    const res = await bridge.save_to_datev(boundSession)
    if (res && res.ok) {
      // checked_out_self = the doc is checked out by ME → DATEV won't take an API write-back, so we
      // saved the local working copy; the user checks it in via DATEV. Say exactly that.
      const msg = res.verdict === 'checked_out_self'
        ? `📥 ${toolT('In die ausgecheckte Datei gespeichert — bitte in DATEV einchecken')}`
        : `${toolT('Nach DATEV zurückgeschrieben')} ✓`
      if (!res.local_error) markSaved(tok)
      setStatus(withLocalError(datevSavedNotice(msg, res), res.local_error))
    } else if (res && res.verdict === 'checked_out_self') {
      // checked out by me, but the local working copy could not be written (locked) → nothing more
      // we can do (DATEV refuses the API write while checked out); surface it, don't re-try locally.
      setStatus(toolT('DATEV: Ausgecheckte Datei konnte nicht gespeichert werden (gesperrt?)')
        + (res.local_error ? ` — ${te(res.local_error)}` : ''))
    } else if (res && res.verdict === 'declined') {
      // "Nein" = only update the local checked-out file (no DATEV push); the bake was session-only
      // so persist the edited .pdf to disk now. The user checks it in via DATEV later.
      const local = await saveLocalPdf(b64)
      if (local && local.ok && !local.local_error) markSaved(tok)
      setStatus(local && local.ok && !local.local_error
        ? datevSavedNotice(toolT('Nur lokal gespeichert (nicht in DATEV)'), local)
        : toolT('Fehler beim lokalen Speichern: {error}', { error: te((local && local.local_error) || toolT('unbekannt')) }))
    } else {
      // conflict/locked/error → DATEV refused, but the edit is real work and must not be lost.
      // The bake above was session-only (never touched disk), so persist it to the on-disk .pdf
      // now — mirrors the organizer's saveFile() fallback. The DATEV server copy stays untouched.
      // A guard verdict (locked/conflict_*/no_structure_item) has a localized German message
      // (the four known ones are already prefixed "DATEV: "; an unknown verdict falls back to
      // "DATEV-Rückschreiben fehlgeschlagen."); the 'error' verdict carries the real cause in
      // res.error — show THAT with a "DATEV: " prefix, not the raw code. Mirrors App.jsx.
      const guard = res && res.verdict && res.verdict !== 'error'
      const who = res && res.checkout_by ? ` (${res.checkout_by})` : ''  // locked → WHO has it
      const head = (guard ? toolT(datevVerdictKey(res.verdict))
        : toolT('DATEV: {error}', { error: te((res && res.error) || toolT('fehlgeschlagen')) })) + who
      const local = await saveLocalPdf(b64)
      if (local && local.ok && !local.local_error) markSaved(tok)
      // save_pdf_bytes returns ok:true once the session bake succeeds, even if the on-disk
      // write inside _datev_local_persist failed (local_error set). Only claim "lokal gesichert"
      // when the disk write actually landed — otherwise surface the local error so the user
      // never closes the window believing a lost edit is safe.
      setStatus(local && local.ok && !local.local_error
        ? datevSavedNotice(toolT('{message} — lokal gesichert', { message: head }), local)
        : withLocalError(head, local && local.local_error))
    }
  } catch (e) { setStatus(toolT('Fehler: {error}', { error: te(e) })) }
})

// Not-connected .pdf → file it as a NEW DATEV document. Opens the same filing dialog as the
// organizer (searchable Mandant + folder/register + Belegdatum + Veranlagung year/month). No
// client data ⇒ filing is refused (the user's rule) rather than a blind prompt.
const datevFileNew = whileSaving(async () => {
  if (!hasBinding()) { setStatus(toolT('Kein gebundener Beleg')); return }
  setStatus(toolT('Mandanten werden geladen…'))
  let clientsRes, placeRes
  try {
    [clientsRes, placeRes] = await Promise.all([bridge.datev_clients(), bridge.datev_placements()])
  } catch (e) { setStatus(toolT('Fehler: {error}', { error: te(e) })); return }
  if (!clientsRes || !clientsRes.ok) {
    setStatus(toolT('DATEV: {error}', { error: te((clientsRes && clientsRes.error) || toolT('Mandantenliste nicht verfügbar')) })); return
  }
  const clients = clientsRes.clients || []
  if (!clients.length) { setStatus(toolT('Keine Mandanten gefunden — DATEV-Ablage nicht möglich.')); return }
  const opts = await openFileDialog({ clients,
    placements: (placeRes && placeRes.ok && placeRes.folders) || [],
    currentYear: new Date().getFullYear(), defaultName: suggestedName })
  if (!opts) { setStatus(''); return }  // cancelled
  setStatus(toolT('Ablegen…'))
  try {
    recheckDirty()
    const edited = dirty
    const tok = bakeToken()
    const saved = await bakeForDatev()  // session only; abort if it fails so we never file unedited bytes
    if (!saved || !saved.ok) { setStatus(toolT('Fehler: {error}', { error: te((saved && saved.error) || toolT('unbekannt')) })); return }
    const res = await bridge.datev_file(boundSession, opts.clientGuid, null, opts.description ?? null, 1,
      opts.folderId ?? null, opts.registerId ?? null, opts.documentDate ?? null,
      opts.fiscalYear ?? null, opts.fiscalMonth ?? null)
    // On success the parallel local save may still have failed (filed in DATEV but the on-disk
    // .pdf wasn't updated → now stale). Surface res.local_error too, never a bare "✓" — mirrors
    // App.jsx fileToDatev and datevWriteBack's ok-path so the user knows to re-save locally.
    if (res && res.ok) {
      const localError = !edited && res.local_error === NOT_OVERWRITTEN ? null : res.local_error  // nothing to save
      if (!localError) markSaved(tok)
      setStatus(withLocalError(datevSavedNotice(`${toolT('In DATEV abgelegt')} ✓`, res), localError))
      if (datevBtn) datevBtn.hidden = true  // linked now — a second click would file a duplicate (R7-D2)
    } else setStatus(toolT('DATEV: {error}', { error: te((res && res.error) || toolT('fehlgeschlagen')) }))
  } catch (e) { setStatus(toolT('Fehler: {error}', { error: te(e) })) }
})

// Reveal the DATEV button for a PDF opened in DATEV mode — either a directly-opened .pdf
// ('bridge') or a node opened "in PDF-Tool" ('session'). A connected checkout (.pdf only)
// offers write-back; everything else offers file-anew. A node binding is never "connected"
// (the organizer owns any DATEV link), so it always offers file-anew. DATEV mode off → no UI.
async function setupDatevUi() {
  if (!datevBtn || !bridge || (sourceMode !== 'bridge' && sourceMode !== 'session')) return
  let datevMode = false
  let st = null
  try { st = await bridge.datev_status(); datevMode = !!(st && st.datev_mode) } catch { /* off */ }
  if (!datevMode) return
  // action: 'writeback' (connected + NOT checked out), 'file' (not connected), or null (connected
  // AND checked out → no API write-back; the user updates the working copy with 💾 Speichern and
  // checks it in via DATEV). DATEV mode off already returned above.
  const action = datevAction({ datevMode, connected: datevConnected, checkedOut: datevCheckedOut })
  if (action === 'writeback') {
    datevBtn.textContent = `🔗 ${toolT('Nach DATEV zurückschreiben')}`
    datevBtn.onclick = datevWriteBack
    datevBtn.hidden = false
  } else if (action === 'file') {
    datevBtn.textContent = `📤 ${toolT('Nach DATEV ablegen')}`
    datevBtn.onclick = datevFileNew
    datevBtn.hidden = false
  } else {
    datevBtn.hidden = true   // connected + checked out → no write-back button (use 💾 Speichern)
  }
  // A persistent "linked to DATEV" badge (a connected checkout) — the user could not tell a
  // checkout was DATEV-linked from the action button alone. When checked out, the badge also says
  // HOW to save (Speichern → check in via DATEV), since there is no write-back button.
  const linkEl = document.getElementById('datev-link')
  if (linkEl && datevConnected) {
    const co = datevCheckedOut ? ` · ${toolT('ausgecheckt (💾 Speichern → in DATEV einchecken)')}` : ''
    linkEl.textContent = `🔗 ${toolT('Mit DATEV verknüpft')}${datevSourceName ? ` · ${datevSourceName}` : ''}${co}`
    linkEl.title = linkEl.textContent   // full text on hover when ellipsised
  }
  if (datevBtn.hidden) return   // no action button → no connection polling needed
  // Never offer a DATEV write without a connection — disable + explain instead of a dead click.
  // The connect runs in the background (slow SSO), so while it is still in flight (connecting)
  // re-poll ~every 1.5s and re-enable once it settles, mirroring the organizer (App.jsx) — a
  // single read would otherwise latch the button disabled even after the connect succeeds.
  const applyConn = (status) => {
    const connected = !!(status && status.connected)
    datevBtn.disabled = !connected
    datevBtn.title = connected ? '' : (status && status.connecting
      ? `${toolT('Verbindung zur DATEV-Schnittstelle')}…` : toolT('Keine Verbindung zur DATEV-Schnittstelle'))
    if (!connected && status && status.connecting) {
      // Promise.resolve so a sync bridge return (tests) works as well as the real async bridge.
      setTimeout(() => Promise.resolve(bridge.datev_status()).then(applyConn).catch(() => {}), 1500)
    }
  }
  applyConn(st)
}

// The bridge methods the surface needs to LOAD a bound document. The PDF-Tool is
// ALWAYS a runtime-created (2nd) window, where pywebview can expose window.pywebview
// — and even .api — a beat BEFORE the methods are actually bound (the exact race
// lib/core.js guards for the organizer). The old getBridge() bailed to null the
// instant window.pywebview was missing, so a fresh window lost the bridge and fell
// through to the dev sample PDF (the "SPIKE" form) for BOTH node and .pdf opens.
const withoutPdf = (name) => String(name || '').replace(/\.pdf$/i, '')
const noAnswer = () => toolT('Das Programm antwortet noch nicht – bitte warten.')
const BRIDGE_METHODS = ['config', 'get_pdf_bytes', 'open']

// The live api iff window.pywebview.api exists AND every method we need is bound.
const bridgeReady = () => readyBridge(window, BRIDGE_METHODS)

// Resolve the host bridge, waiting out the 2nd-window injection race. Fast path:
// the 'pywebviewready' event. Safety net: poll until the methods bind. After the
// timeout with still no host the dev build (a plain browser / e2e) → null, so the surface loads a
// sample/URL document instead of hanging. Matches lib/core.js's 4 s budget. The product always has a
// host: a slow computer is waited for and told so, never answered with the sample.
async function getBridge(timeoutMs = 4000) {
  const ready = bridgeReady()
  if (ready) return ready
  return new Promise((resolve) => {
    const t0 = Date.now()
    const tick = () => {
      const api = bridgeReady()
      if (api) return resolve(api)
      if (Date.now() - t0 >= timeoutMs) {
        if (import.meta.env.DEV) return resolve(null)  // no host → sample URL
        if (statusEl?.textContent !== noAnswer()) setStatus(noAnswer()) // once: a screen reader reads every change
      }
      setTimeout(tick, 50)
    }
    window.addEventListener('pywebviewready', tick, { once: true })
    tick()
  })
}

async function resolveDocumentArgs() {
  // ?file= is a dev/e2e convenience only — in a production build the page can be navigated
  // (or linked) with a query string, and must not then load an arbitrary URL as its document.
  const fileParam = import.meta.env.DEV ? new URLSearchParams(location.search).get('file') : null
  const urlFallback = fileParam || '/spike-form.pdf'
  const api = await getBridge()
  bridge = api
  // No host at all (plain browser / e2e / dev) → load the sample or ?file= URL.
  if (!api) { sourceMode = 'url'; return { url: urlFallback } }
  Promise.resolve(api.set_language?.(currentLang())).catch(() => {})  // this window's own system dialogs
  const cfg = await api.config()
  const src = chooseSource({ hasBridge: true, cfg, fileParam })
  sourceMode = src.mode
  // In the host a PDF-Tool window is ALWAYS bound (node or .pdf). If the bridge call
  // fails we surface the REAL reason instead of silently rendering the dev sample —
  // a fake document the user can't tell from their own. The sample only ever shows
  // with no host or an explicit ?file= override (src.mode === 'url').
  if (src.mode === 'session') {
    boundSession = src.session
    const res = await api.get_pdf_bytes(src.session)
    suggestedName = withoutPdf(res?.name)
    if (res?.ok) return { data: base64ToUint8(res.data_b64) }
    throw new Error(toolT('Beleg konnte nicht geladen werden: {error}', { error: te((res && res.error) || toolT('unbekannt')) }))
  }
  if (src.mode === 'bridge') {
    const opened = await api.open(null, src.path)
    if (!opened?.ok) {
      throw new Error(toolT('Öffnen fehlgeschlagen: {error}', { error: te((opened && opened.error) || toolT('unbekannt')) }))
    }
    boundSession = opened.session
    if (opened.warning) loadWarning = `Datei beschädigt geladen: ${opened.warning} — Speichern legt eine neue Datei an.`
    // default Bezeichnung for a file-anew = the source file's name (without the .pdf extension)
    suggestedName = withoutPdf(String(src.path).split(/[\\/]/).pop())
    // a DATEV checkout path captures provenance on open → the open response flags it
    datevConnected = !!(opened.datev && opened.datev.connected)
    datevCheckedOut = !!(opened.datev && opened.datev.checked_out_at_open)
    datevSourceName = (opened.datev && opened.datev.source_name) || ''
    const res = await api.get_pdf_bytes(opened.session)
    if (res?.ok) return { data: base64ToUint8(res.data_b64) }
    throw new Error(toolT('Beleg konnte nicht geladen werden: {error}', { error: te((res && res.error) || toolT('unbekannt')) }))
  }
  if (!import.meta.env.DEV) throw new Error(toolT('Kein gebundener Beleg'))
  return { url: urlFallback }  // host present but nothing bound (shouldn't happen)
}

// PT-1: an encrypted PDF asks for its password. The password only flows dialog → PDF.js
// updatePassword; it is never logged or stored. Cancel aborts the load with a clear message.
class PasswordCancelled extends Error {}
function loadDocument(args) {
  const task = pdfjsLib.getDocument({ ...args, ...PDFJS_ASSET_OPTS })
  const cancelled = new Promise((_, reject) => {
    task.onPassword = async (updatePassword, reason) => {
      const pw = await openPasswordDialog({ wrong: reason === pdfjsLib.PasswordResponses.INCORRECT_PASSWORD })
      if (pw === null) {
        reject(new PasswordCancelled(toolT('Passwort-Eingabe abgebrochen – das Dokument wurde nicht geöffnet.')))
        try { task.destroy() } catch { /* ignore */ }
        return
      }
      updatePassword(pw)
    }
  })
  return Promise.race([task.promise, cancelled])
}

/** The note layer of PDF.js ignores the unit of a page (/UserUnit, large plans): a note landed beside the
 *  place clicked, also in the saved file (audit round 85). Without the unit all layers agree; the page
 *  only starts out smaller, the zoom does the rest. */
function showInPageUnits(pdfDocument) {
  const getPage = pdfDocument.getPage.bind(pdfDocument)
  pdfDocument.getPage = async (number) => {
    const page = await getPage(number)
    if (Object.hasOwn(page, 'getAnnotations')) return page // one object per page, already set up
    page.getAnnotations = async (...args) =>
      (await Object.getPrototypeOf(page).getAnnotations.apply(page, args)).map((data) => correctNotePosition(data, page.view[1]))
    return Object.defineProperty(page, 'userUnit', { value: 1, configurable: true })
  }
}

resolveDocumentArgs()
  .then(loadDocument)
  .then((pdfDocument) => {
    pdfDoc = pdfDocument
    pdfDocument.annotationStorage.onSetModified = onStorageModified
    // onResetModified is deliberately ignored (R11-3): PDF.js resets BEFORE the bridge write.
    baseline = ''  // empty storage until the first layer render re-baselines
    showInPageUnits(pdfDocument)
    linkService.setDocument(pdfDocument, null)
    pdfViewer.setDocument(pdfDocument)
    window.__viewerDocReady = true
    // Save only makes sense when bound to a node/file in the host (not the URL sample).
    if (saveBtn) saveBtn.disabled = !(bridge && boundSession)
    setupDatevUi()  // reveal the DATEV action for a checkout .pdf opened in DATEV mode
    if (loadWarning) setStatus(te(loadWarning))
    else if (statusEl?.textContent === noAnswer()) setStatus('')
  })
  .catch((err) => {
    window.__viewerError = String(err)
    console.error('pdf-tool load failed', err)
    // Show the real reason in the status bar instead of a blank window.
    setStatus(toolT('Fehler: {error}', { error: te((err && err.message) || err) }))
  })
