// App-level DATEV-mode integration: the toggle wiring, the connected badge + write-back
// notice, and the key fix from the v3.10.0 audit — a non-ok write-back verdict must OFFER
// the local-save fallback (call save_file), not just show an error. Mocked pywebview core.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'

const leaf = (id, name) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, children: [] })
// a DATEV-connected document: the root carries provenance (doc_guid + file_id)
const CONNECTED_TREE = {
  id: 'root', name: 'Rechnung', is_folder: true,
  datev: { doc_guid: '0a0a0a01-0000-4000-8000-000000000001', file_id: 9085411, source_name: 'Rechnung.pdf' },
  children: [leaf('A', 'seite1')],
}
// a NOT-connected document (no provenance on the root) → offers „Nach DATEV ablegen"
const UNLINKED_TREE = { id: 'root', name: 'Beleg', is_folder: true, datev: null, children: [leaf('A', 'seite1')] }

function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    datev_status: () => ({ ok: true, datev_mode: true, connected: true, feature: 'DokAb' }),
    datev_clients: () => ({ ok: true, clients: [{ guid: 'cg-1', number: '10001', name: 'Muster GmbH' }] }),
    datev_placements: () => ({ ok: true, folders: [] }),
    open: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, can_undo: false, can_redo: false,
                   datev: { connected: true, source_name: 'Rechnung.pdf', checked_out_at_open: false } }),
    set_dirty: () => ({ ok: true }),
    page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
    ...overrides,
  }
  const api = new Proxy({ calls }, {
    get(t, prop) {
      if (prop === 'calls') return calls
      if (typeof prop !== 'string' || prop === 'then') return undefined
      return (...args) => { calls.push({ method: prop, args }); return (base[prop] || (() => ({ ok: true })))(...args) }
    },
  })
  window.pywebview = { api }
  return calls
}

const renderApp = async (overrides) => {
  const calls = installApi(overrides)
  render(<App />)
  await screen.findByText(/seite1/)
  return calls
}

beforeEach(() => { vi.spyOn(window, 'prompt').mockReturnValue('10001') })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

const called = (calls, method) => calls.filter((c) => c.method === method)

describe('App — DATEV mode', () => {
  it('shows the connected badge + write-back action for a DATEV-linked document', async () => {
    await renderApp()
    expect(await screen.findByText(/Mit DATEV verknüpft/)).toBeInTheDocument()
    expect(screen.getByText('Nach DATEV zurückschreiben')).toBeInTheDocument()
  })

  it('says why the DATEV mode could not be switched', async () => {
    await renderApp({ set_datev_mode: () => ({ ok: false, error: 'DATEV-Einstellung konnte nicht gespeichert werden.' }) })
    fireEvent.click(screen.getByTitle('DATEV-Modus ein-/ausschalten'))
    expect(await screen.findByText(/DATEV-Einstellung konnte nicht gespeichert werden/)).toBeInTheDocument()
  })

  it('the DATEV toggle calls set_datev_mode', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByTitle('DATEV-Modus ein-/ausschalten'))
    await waitFor(() => expect(called(calls, 'set_datev_mode').length).toBeGreaterThan(0))
    // toggles to the opposite of the current (on) state
    expect(called(calls, 'set_datev_mode')[0].args[0]).toBe(false)
  })

  it('a quick double-click on the toggle does not send the same value twice (AP-2)', async () => {
    const calls = await renderApp({ set_datev_mode: (v) => new Promise((r) => setTimeout(() => r({ ok: true, datev_mode: v }), 30)) })
    const btn = screen.getByTitle('DATEV-Modus ein-/ausschalten')
    fireEvent.click(btn)
    fireEvent.click(btn)
    await waitFor(() => expect(called(calls, 'set_datev_mode').length).toBeGreaterThan(0))
    await new Promise((r) => setTimeout(r, 80))
    expect(called(calls, 'set_datev_mode').map((c) => c.args[0])).toEqual([false])
  })

  it('enabling DATEV mode at runtime re-polls and reflects the connection (not stuck offline)', async () => {
    // REGRESSION (audit): the status poll effect re-runs on the [datevMode] dep, so toggling DATEV
    // on mid-session resumes polling and the bar reaches connected — it used to latch on the single
    // toggle response and stay "keine Verbindung" until the window was reopened.
    let n = 0
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_status: () => (n++ === 0
        ? { ok: true, datev_mode: false, connected: false }                    // mount: mode off
        : { ok: true, datev_mode: true, connected: true, feature: 'DokAb' }),  // after toggle: connected
      set_datev_mode: () => ({ ok: true, datev_mode: true, connected: false, connecting: true }),
    })
    expect(screen.queryByText('Nach DATEV ablegen')).toBeNull()   // mode off → no DATEV action
    fireEvent.click(screen.getByTitle('DATEV-Modus ein-/ausschalten'))
    const fileBtn = await screen.findByText('Nach DATEV ablegen')  // effect re-polled → connected
    await waitFor(() => expect(fileBtn).not.toBeDisabled())        // online, not stuck offline
  })

  it('a successful write-back names the saved file (format explicit) and does NOT Save-As', async () => {
    const calls = await renderApp({
      save_to_datev: () => ({ ok: true, verdict: 'ok', provenance: CONNECTED_TREE.datev,
                              local_saved: 'C:\\Kanzlei\\Rechnung.belegtool', local_kind: 'belegtool' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    // the notice shows the saved file name so the .belegtool/.pdf format is clear
    await screen.findByText(/Nach DATEV zurückgeschrieben · Rechnung\.belegtool/)
    expect(called(calls, 'save_file').length).toBe(0)
  })

  it('a CONFLICT write-back shows the message AND offers the local-save fallback (audit fix)', async () => {
    const calls = await renderApp({
      save_to_datev: () => ({ ok: false, verdict: 'conflict_changed' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    // the fallback save is offered (save_info preflight → save_file), so the edit isn't lost
    await waitFor(() => expect(called(calls, 'save_info').length + called(calls, 'save_file').length)
      .toBeGreaterThan(0))
  })

  it('a maybe_written write-back shows the "check DATEV" message AND offers local save', async () => {
    const calls = await renderApp({
      save_to_datev: () => ({ ok: false, verdict: 'maybe_written' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    expect(await screen.findByText(/möglicherweise erhalten/)).toBeInTheDocument()
    await waitFor(() => expect(called(calls, 'save_info').length + called(calls, 'save_file').length)
      .toBeGreaterThan(0))
  })

  it('a refusal stays readable when the local save fails as well, and after it succeeds (audit round 73)', async () => {
    let works = false
    await renderApp({
      save_to_datev: () => ({ ok: false, verdict: 'maybe_written' }),
      save_info: () => ({ ok: true }),
      save_file: () => (works ? { ok: true, dirty: false } : { ok: false, error: 'Platte voll' }),
    })
    const shown = () => document.querySelector('p.error').textContent
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    await waitFor(() => expect(shown()).toMatch(/möglicherweise erhalten.*Platte voll/))
    fireEvent.keyDown(window, { key: 's', ctrlKey: true }) // fails once more: said once
    await waitFor(() => expect(shown().match(/Platte voll/g)).toHaveLength(1))
    works = true
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(shown()).not.toMatch(/Platte voll/))
    expect(shown()).toMatch(/möglicherweise erhalten/)
    expect(shown()).not.toMatch(/Lokal gespeichert/) // nobody knows that yet when it is shown
  })

  it('a failure that came while it was written back stays readable (audit round 74)', async () => {
    let written
    await renderApp({
      save_to_datev: () => new Promise((done) => { written = () => done({ ok: true, verdict: 'ok', provenance: CONNECTED_TREE.datev }) }),
      save_info: () => ({ ok: true }), save_file: () => ({ ok: false, error: 'Platte voll' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(document.querySelector('p.error').textContent).toMatch(/Platte voll/))
    written()
    await waitFor(() => expect(document.querySelector('p.notice').textContent).toMatch(/Nach DATEV zurückgeschrieben/))
    expect(document.querySelector('p.error').textContent).toMatch(/Platte voll/)
  })

  it('an ERROR-verdict write-back shows the real cause (not the generic message) and offers local save', async () => {
    // a mid-write network/HTTP failure returns {verdict:"error", error:"…"}; the UI must show
    // the actual cause, not swallow it behind the generic "Write-back failed" key.
    const calls = await renderApp({
      save_to_datev: () => ({ ok: false, verdict: 'error', error: 'Netzwerk nicht erreichbar' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    expect(await screen.findByText(/Netzwerk nicht erreichbar/)).toBeInTheDocument()
    await waitFor(() => expect(called(calls, 'save_info').length + called(calls, 'save_file').length)
      .toBeGreaterThan(0))   // the local-save fallback is still offered
  })

  it('a declined write-back ("only the local file") saves locally without an error', async () => {
    // "Nein" in the „In DATEV aktualisieren?" confirm = only update the local file, no DATEV push —
    // it falls through to a normal local save (so the edit is never lost) and shows NO error.
    const calls = await renderApp({
      save_to_datev: () => ({ ok: false, verdict: 'declined' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    await waitFor(() => expect(called(calls, 'save_to_datev').length).toBe(1))
    await waitFor(() => expect(called(calls, 'save_file').length).toBeGreaterThan(0))
    expect(screen.queryByText(/⚠/)).toBeNull()
  })

  it('write-back OK but local save failed surfaces BOTH facts (DATEV landed + local failed)', async () => {
    // the v3.10.0 parallel-save mode: DATEV landed, but the bound .belegtool couldn't be written.
    // The single visible message must say the write-back succeeded AND that the local save did
    // not — an error alone would read as if the whole write-back failed.
    await renderApp({
      save_to_datev: () => ({ ok: true, verdict: 'ok', provenance: CONNECTED_TREE.datev,
                              local_error: 'Lokales Speichern fehlgeschlagen' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    expect(await screen.findByText(/zurückgeschrieben, aber lokal nicht gespeichert.*Lokales Speichern fehlgeschlagen/))
      .toBeInTheDocument()
  })

  // The file-anew flow now opens the DatevFileDialog (searchable client + folder/register +
  // Belegdatum + Veranlagung), then files the chosen client GUID. Helper: open the dialog,
  // pick the (only) client, click Ablegen.
  const fileViaDialog = async () => {
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))      // opens the dialog (loads clients)
    const list = await screen.findByLabelText('Mandant')
    fireEvent.change(list, { target: { value: 'cg-1' } })        // pick the loaded client
    fireEvent.click(screen.getByText('Ablegen'))
  }

  it('a not-connected document files via the dialog with the chosen client GUID', async () => {
    const calls = await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_file: () => ({ ok: true, provenance: { doc_guid: 'new-guid', file_id: 1 },
                           local_saved: 'C:\\Kanzlei\\Beleg.belegtool', local_kind: 'belegtool' }),
    })
    await fileViaDialog()
    await waitFor(() => expect(called(calls, 'datev_file').length).toBe(1))
    // datev_file(session, clientGuid, mandantNumber, …) → the dialog passes the GUID as arg[1]
    expect(called(calls, 'datev_file')[0].args[1]).toBe('cg-1')
    await screen.findByText(/In DATEV abgelegt · Beleg\.belegtool/)
  })

  it('the dialog offers the folders of DATEV (audit round 92)', async () => {
    await renderApp({ open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_placements: () => ({ ok: true, folders: [{ id: 7, name: 'Steuern', registers: [] }] }) })
    fireEvent.click(await screen.findByText('Nach DATEV ablegen'))
    expect(await screen.findByRole('option', { name: 'Steuern' })).toBeInTheDocument()
  })

  it('a document checked out by the user counts as saved afterwards (audit round 92)', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, rev: 1, dirty: true, can_undo: true, can_redo: false,
        datev: { connected: true, source_name: 'Rechnung.pdf' } }),
      save_to_datev: () => ({ ok: true, verdict: 'checked_out_self', dirty: false, rev: 2, local_saved: 'C:/x/Rechnung.pdf' }),
    })
    await waitFor(() => expect(document.querySelector('.dirty-dot')).not.toBeNull())
    fireEvent.click(await screen.findByText('Nach DATEV zurückschreiben'))
    await screen.findByText(/bitte in DATEV einchecken/)
    expect(document.querySelector('.dirty-dot')).toBeNull()
  })

  it('a failed datev_file surfaces the error', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_file: () => ({ ok: false, error: 'Mandant 999 unbekannt' }),
    })
    await fileViaDialog()
    expect(await screen.findByText(/Mandant 999 unbekannt/)).toBeInTheDocument()
  })

  it('datev_file OK but local save failed surfaces BOTH facts', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_file: () => ({ ok: true, provenance: { doc_guid: 'new-guid', file_id: 1 },
                           local_error: 'Speichern fehlgeschlagen' }),
    })
    await fileViaDialog()
    expect(await screen.findByText(/abgelegt, aber lokal nicht gespeichert.*Speichern fehlgeschlagen/))
      .toBeInTheDocument()
  })

  it('a document without a file of its own: filing and writing back are a success, said with what is left to do (audit round 79)', async () => {
    const refused = [true]
    const unbound = { ok: true, provenance: CONNECTED_TREE.datev, local_saved: null, local_kind: null, local_unbound: true,
      local_error: 'Kein lokaler Speicherort gebunden.', dirty: true }
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false, dirty: true }),
      datev_file: () => (refused.pop() ? { ok: false, error: 'Server weg' } : unbound), save_to_datev: () => ({ ...unbound, verdict: 'ok' }),
    })
    const shown = (kind) => document.querySelector(`p.${kind}`).textContent
    fireEvent.click(screen.getByText('Nach DATEV ablegen')) // refused once: the old failure goes with the success
    fireEvent.click(await screen.findByText('Ablegen'))
    await waitFor(() => expect(shown('error')).toMatch(/Server weg/))
    await fileViaDialog()
    await waitFor(() => expect(shown('notice')).toBe('✓ In DATEV abgelegt — lokal noch nicht gespeichert'))
    expect(shown('error')).toBe('')
    expect(screen.getByRole('heading', { level: 1 }).textContent).toMatch(/•/)
    fireEvent.click(await screen.findByText('Nach DATEV zurückschreiben'))
    await waitFor(() => expect(shown('notice')).toBe('✓ Nach DATEV zurückgeschrieben — lokal noch nicht gespeichert'))
    expect(shown('error')).toBe('')
  })

  it('names who has the document checked out (audit round 79)', async () => {
    await renderApp({ save_to_datev: () => ({ ok: false, verdict: 'locked', checkout_by: 'Kollege' }), save_file: () => ({ ok: false, error: 'cancelled' }) })
    fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))
    expect(await screen.findByText(/ist ausgecheckt — nur lokal speichern möglich\. \(Kollege\)/)).toBeInTheDocument()
  })

  it('a client list that fails with an exception ends the waiting (audit round 79)', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_clients: () => Promise.reject(new Error('Verbindung weg')),
    })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    expect(await screen.findByText(/Mandantenliste nicht verfügbar.*Verbindung weg/)).toBeInTheDocument()
    expect(screen.queryByText('Mandanten werden geladen…')).toBeNull()
    expect(screen.getByText('Ablegen')).toBeDisabled()
  })

  it('the checked-out-at-open hint renders from the open response', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, can_undo: false, can_redo: false,
                     datev: { connected: true, source_name: 'Rechnung.pdf', checked_out_at_open: true } }),
    })
    expect(await screen.findByText(/in DATEV ausgecheckt/)).toBeInTheDocument()
  })

  it('export → DATEV files via datev_export and surfaces a partial-failure message', async () => {
    const calls = await renderApp({
      datev_export: () => ({ ok: false, parts: 2, filed_ok: 1,
                             error: 'Nur 1 von 2 Teil(en) nach DATEV abgelegt' }),
    })
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))            // toolbar export
    // the export-options dialog opens with the DATEV option (connected + mode on)
    fireEvent.click(await screen.findByText(/Nach DATEV ablegen \(gleicher Mandant\)/))
    fireEvent.click(screen.getByRole('button', { name: 'Exportieren' }))           // confirm
    await waitFor(() => expect(called(calls, 'datev_export').length).toBe(1))
    expect(await screen.findByText(/Nur 1 von 2/)).toBeInTheDocument()
  })

  it.each(['datev_file', 'datev_export'])('a failure that came while %s was running stays readable (audit round 75)', async (what) => {
    let filed
    const calls = await renderApp({
      ...(what === 'datev_file' && { open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }) }),
      [what]: () => new Promise((done) => { filed = () => done({ ok: true, parts: 1, provenance: CONNECTED_TREE.datev }) }),
      new_window: () => ({ ok: false, error: 'Fenster kaputt' }),
    })
    if (what === 'datev_file') await fileViaDialog()
    else {
      fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
      fireEvent.click(await screen.findByText(/Nach DATEV ablegen \(gleicher Mandant\)/))
      fireEvent.click(screen.getByRole('button', { name: 'Exportieren' }))
    }
    await waitFor(() => expect(called(calls, what).length).toBe(1))
    fireEvent.click(screen.getByRole('button', { name: /Neues Fenster/ }))
    await screen.findByText(/Fenster kaputt/)
    filed()
    await screen.findByText(/In DATEV abgelegt/)
    expect(screen.getByText(/Fenster kaputt/)).toBeInTheDocument()
  })

  it('a successful export → DATEV reports the document count', async () => {
    const calls = await renderApp({
      datev_export: () => ({ ok: true, parts: 3, filed_ok: 3 }),
    })
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    fireEvent.click(await screen.findByText(/Nach DATEV ablegen \(gleicher Mandant\)/))
    fireEvent.click(screen.getByRole('button', { name: 'Exportieren' }))
    await waitFor(() => expect(called(calls, 'datev_export').length).toBe(1))
    expect(await screen.findByText(/In DATEV abgelegt \(3 Dokumente\)/)).toBeInTheDocument()
  })
})

describe('App — shortcuts are off while the DATEV filing dialog is open (F3, audit r1)', () => {
  it('Delete on a dialog button does not delete the selected tree node', async () => {
    const calls = await renderApp({
      open: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      dispatch: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: true, can_redo: false }),
    })
    fireEvent.click(screen.getByText(/seite1/))                  // select a node
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))      // open the filing dialog
    const cancel = await screen.findByText('Abbrechen')
    cancel.focus()
    fireEvent.keyDown(cancel, { key: 'Delete' })
    fireEvent.keyDown(document.body, { key: 'Delete' }) // not on a button: only the lock stops it
    await new Promise((r) => setTimeout(r, 50)) // the bridge call is async — give it time to (wrongly) fire
    expect(called(calls, 'dispatch').length).toBe(0)
    // control: after the dialog closed the very same key DOES delete (the test can fail)
    fireEvent.click(cancel)
    await waitFor(() => expect(screen.queryByText('Abbrechen')).toBeNull())
    fireEvent.keyDown(document.body, { key: 'Delete' })
    await waitFor(() => expect(called(calls, 'dispatch').length).toBe(1))
  })
})

describe('App — Speichern unter löst die DATEV-Verknüpfung in der Anzeige (R5-D2b)', () => {
  it('badge and write-back button disappear after Save As when the backend dropped the link', async () => {
    const calls = await renderApp({
      save_file_as: () => ({ ok: true, session: 's', path: 'C:/x/kopie.belegtool' }),
      doc_state: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
    })
    expect(await screen.findByText(/Mit DATEV verknüpft/)).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen'))
    fireEvent.click(await screen.findByText('Speichern unter…'))
    await waitFor(() => expect(called(calls, 'save_file_as').length).toBe(1))
    await waitFor(() => expect(screen.queryByText(/Mit DATEV verknüpft/)).toBeNull())
    expect(screen.queryByText('Nach DATEV zurückschreiben')).toBeNull()
  })

  it('„ausgecheckt“ of the old link is gone when the copy is filed anew', async () => {
    const calls = await renderApp({
      open: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, can_undo: false, can_redo: false,
                     datev: { connected: true, source_name: 'Rechnung.pdf', checked_out_at_open: true } }),
      save_file_as: () => ({ ok: true, session: 's', path: 'C:/x/kopie.belegtool' }),
      doc_state: () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false }),
      datev_file: () => ({ ok: true, provenance: { doc_guid: 'neu', file_id: 1 }, local_saved: 'C:/x/kopie.belegtool', local_kind: 'belegtool' }),
    })
    await screen.findByText(/in DATEV ausgecheckt/)
    fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen'))
    fireEvent.click(await screen.findByText('Speichern unter…'))
    fireEvent.click(await screen.findByText('Nach DATEV ablegen'))
    fireEvent.change(await screen.findByLabelText('Mandant'), { target: { value: 'cg-1' } })
    fireEvent.click(screen.getByText('Ablegen'))
    await waitFor(() => expect(called(calls, 'datev_file')).toHaveLength(1))
    await screen.findByText(/Mit DATEV verknüpft/)
    expect(screen.queryByText(/in DATEV ausgecheckt/)).toBeNull()
  })

  it('control: the link stays when the backend kept it (same-path Save As)', async () => {
    const calls = await renderApp({
      save_file_as: () => ({ ok: true, session: 's', path: 'C:/x/orig.belegtool' }),
      doc_state: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, can_undo: false, can_redo: false }),
    })
    fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen'))
    fireEvent.click(await screen.findByText('Speichern unter…'))
    await waitFor(() => expect(called(calls, 'doc_state').length).toBe(1))
    expect(screen.getByText(/Mit DATEV verknüpft/)).toBeInTheDocument()
  })
})

describe('App — Speichern-unter-Nachlauf bei Dokumentwechsel (R5N-3)', () => {
  it('a late doc_state of the OLD document does not touch the newly opened one', async () => {
    let resolveState
    const calls = await renderApp({
      save_file_as: () => ({ ok: true, session: 's', path: 'C:/x/kopie.belegtool' }),
      doc_state: () => new Promise((res) => { resolveState = res }),
      // same session id on purpose: CoreApi.open reuses it in the same window
      open_file: () => ({ ok: true, session: 's', tree: CONNECTED_TREE, can_undo: false, can_redo: false,
                          datev: { connected: true, source_name: 'Rechnung.pdf', checked_out_at_open: false } }),
    })
    expect(await screen.findByText(/Mit DATEV verknüpft/)).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen'))
    fireEvent.click(await screen.findByText('Speichern unter…'))
    await waitFor(() => expect(called(calls, 'doc_state').length).toBe(1))
    // another (DATEV-linked) document is opened while the follow-up is still pending
    fireEvent.click(screen.getByLabelText('Öffnen'))
    await waitFor(() => expect(called(calls, 'open_file').length).toBe(1))
    resolveState({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false })
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.getByText(/Mit DATEV verknüpft/)).toBeInTheDocument()
  })
})


describe('App — DATEV filing races (audit r7 D1/D3/D6/D7)', () => {
  const UNLINKED = () => ({ ok: true, session: 's', tree: UNLINKED_TREE, can_undo: false, can_redo: false })
  const deferred = () => { let resolve; const p = new Promise((r) => { resolve = r }); return { p, resolve } }

  it('D6: a client list arriving after Abbrechen does not re-open the dialog', async () => {
    const d = deferred()
    await renderApp({ open: UNLINKED, datev_clients: () => d.p })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    fireEvent.click(await screen.findByText('Abbrechen'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    d.resolve({ ok: true, clients: [{ guid: 'cg-1', number: '1', name: 'X' }] })
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('D1: Öffnen is refused while a DATEV filing is running', async () => {
    const d = deferred()
    const calls = await renderApp({ open: UNLINKED, datev_file: () => d.p })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    fireEvent.change(await screen.findByLabelText('Mandant'), { target: { value: 'cg-1' } })
    fireEvent.click(screen.getByText('Ablegen'))
    await waitFor(() => expect(called(calls, 'datev_file').length).toBe(1))
    fireEvent.click(screen.getByRole('button', { name: 'Öffnen' }))
    await new Promise((r) => setTimeout(r, 30))
    expect(called(calls, 'open_file').length).toBe(0)
    d.resolve({ ok: true, provenance: { doc_guid: 'g', file_id: 1 } })
    expect(await screen.findByText(/In DATEV abgelegt/)).toBeInTheDocument()
    expect(screen.queryByText(/läuft bereits/)).toBeNull()  // the refusal hint is cleared on success
  })

  it('D1: a stale filing result is not adopted (no link badge, no clean state) and says why', async () => {
    await renderApp({
      open: UNLINKED,
      datev_file: () => ({ ok: true, stale: true, provenance: { doc_guid: 'g', file_id: 1 },
                           local_saved: null,
                           local_error: 'Das Dokument wurde während des Ablegens gewechselt – Verknüpfung nicht übernommen.' }),
    })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    fireEvent.change(await screen.findByLabelText('Mandant'), { target: { value: 'cg-1' } })
    fireEvent.click(screen.getByText('Ablegen'))
    expect(await screen.findByText(/Verknüpfung nicht übernommen/)).toBeInTheDocument()
    expect(screen.queryByText(/Mit DATEV verknüpft/)).toBeNull()
  })

  it('R7N-2: after a FAILED filing (bridge throws) Öffnen/Export are usable again', async () => {
    const calls = await renderApp({ open: UNLINKED, open_file: UNLINKED, datev_file: () => { throw new Error('bridge down') } })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    fireEvent.change(await screen.findByLabelText('Mandant'), { target: { value: 'cg-1' } })
    fireEvent.click(screen.getByText('Ablegen'))
    await waitFor(() => expect(called(calls, 'datev_file').length).toBe(1))
    await new Promise((r) => setTimeout(r, 50))
    fireEvent.click(screen.getByRole('button', { name: 'Öffnen' }))
    await waitFor(() => expect(called(calls, 'open_file').length).toBe(1))
  })

  it('R7N-3: opening another file invalidates a pending client-list load (dialog stays empty)', async () => {
    const d = deferred()
    const calls = await renderApp({ open: UNLINKED, open_file: UNLINKED, datev_clients: () => d.p })
    fireEvent.click(screen.getByText('Nach DATEV ablegen'))
    await waitFor(() => expect(called(calls, 'datev_clients').length).toBe(1))
    fireEvent.click(screen.getByRole('button', { name: 'Öffnen' }))
    await waitFor(() => expect(called(calls, 'open_file').length).toBe(1))
    await new Promise((r) => setTimeout(r, 30))
    d.resolve({ ok: true, clients: [{ guid: 'cg-1', number: '1', name: 'Alt-Mandant' }] })
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByText(/Alt-Mandant/)).toBeNull()
  })

  it('D3: a second export is refused while an export → DATEV is running', async () => {
    const d = deferred()
    const calls = await renderApp({ datev_export: () => d.p })
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    fireEvent.click(await screen.findByText(/Nach DATEV ablegen \(gleicher Mandant\)/))
    fireEvent.click(screen.getByRole('button', { name: 'Exportieren' }))
    await waitFor(() => expect(called(calls, 'datev_export').length).toBe(1))
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByRole('button', { name: 'Exportieren' })).toBeNull()
    d.resolve({ ok: true, parts: 1 })
    await screen.findByText(/In DATEV abgelegt \(1 Dokumente\)/)
  })

  it('D7: a partial split failure names the parts that were NOT filed', async () => {
    await renderApp({
      datev_export: () => ({ ok: false, parts: 2, filed_ok: 1,
        error: 'Nur 1 von 2 Teil(en) nach DATEV abgelegt — die bereits abgelegten bleiben in DATEV.',
        filed: [{ name: 'Teil A', ok: true }, { name: 'Teil B', ok: false, error: 'boom' }] }),
    })
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    fireEvent.click(await screen.findByText(/Nach DATEV ablegen \(gleicher Mandant\)/))
    fireEvent.click(screen.getByRole('button', { name: 'Exportieren' }))
    expect(await screen.findByText(/Teil B/)).toBeInTheDocument()
    expect(screen.queryByText(/Teil A/)).toBeNull()
  })
})

describe('App — DATEV filing dialog (audit v4, W-5 and W-7)', () => {
  const TWO = { ...UNLINKED_TREE, children: [leaf('A', 'seite1'), leaf('B', 'seite2')] }
  const open = (extra = {}) => renderApp({
    open: () => ({ ok: true, session: 's', tree: TWO, can_undo: false, can_redo: false }), ...extra,
  })

  it('W-5: Delete on a dialog button does not reach the tree', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const calls = await open({ datev_clients: () => ({ ok: true, clients: [{ guid: 'g', number: '1', name: 'Muster' }] }) })
    fireEvent.click(screen.getByText(/seite2/))
    fireEvent.click(await screen.findByText('Nach DATEV ablegen'))
    const cancel = await screen.findByRole('button', { name: 'Abbrechen' })
    const before = called(calls, 'dispatch').length
    fireEvent.keyDown(cancel, { key: 'Delete' }) // Ctrl+Z: App.keyboard.test.jsx, modal gating
    await new Promise((r) => { setTimeout(r, 50) })
    expect(called(calls, 'dispatch').length).toBe(before)
    expect(confirm).not.toHaveBeenCalled()
  })

  it('W-7: a late client list does not reopen a dialog the user cancelled', async () => {
    let resolveClients
    await open({ datev_clients: () => new Promise((r) => { resolveClients = () => r({ ok: true, clients: [{ guid: 'g', number: '1', name: 'Muster' }] }) }) })
    fireEvent.click(await screen.findByText('Nach DATEV ablegen'))
    fireEvent.click(await screen.findByRole('button', { name: 'Abbrechen' }))
    expect(screen.queryByRole('button', { name: 'Ablegen' })).toBeNull()
    resolveClients()
    await new Promise((r) => { setTimeout(r, 50) })
    expect(screen.queryByRole('button', { name: 'Ablegen' })).toBeNull()
  })
})
