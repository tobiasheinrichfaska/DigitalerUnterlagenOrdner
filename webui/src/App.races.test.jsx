// The UI is not modal during a save / DATEV write-back / import: a late answer must not
// mark unsaved changes as saved, nor touch a document opened meanwhile. Mocked pywebview core.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import App from './App'

const leaf = (id, name) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, children: [] })
const treeA = {
  id: 'rootA', name: 'Mappe A', is_folder: true,
  datev: { doc_guid: '0a0a0a01-0000-4000-8000-000000000001', file_id: 5, source_name: 'A.pdf' },
  children: [leaf('a', 'blattA')],
}
const treeB = { id: 'rootB', name: 'Mappe B', is_folder: true, datev: null, children: [leaf('b', 'blattB')] }
const doc = (tree, extra = {}) => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false, ...extra })

function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
    open: () => doc(treeA, { dirty: true }),
    open_file: () => doc(treeB),
    page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
    ...overrides,
  }
  window.pywebview = {
    api: new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== 'string' || prop === 'then') return undefined
        return (...args) => { calls.push({ method: prop, args }); return (base[prop] || (() => ({ ok: true })))(...args) }
      },
    }),
  }
  return calls
}

const renderApp = async (overrides) => {
  const calls = installApi(overrides)
  render(<App />)
  await screen.findByText(/blattA/, {}, SLOW)
  // The row can show before React has run the effects of that render (keyboard handler included);
  // on a busy machine a key press fired now is lost. The dirty flag is pushed by such an effect.
  await waitFor(() => expect(called(calls, 'set_dirty').at(-1)?.args[0]).toBe(true), SLOW)
  return calls
}

const SLOW = { timeout: 5000 } // a loaded machine (parallel gate runs)
const deferred = () => {
  let resolve
  const promise = new Promise((r) => { resolve = r })
  return { promise, resolve }
}
const called = (calls, method) => calls.filter((c) => c.method === method)
const title = () => screen.getByRole('heading', { level: 1 }).textContent
const openB = async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  fireEvent.keyDown(window, { key: 'o', ctrlKey: true })
  await screen.findByText(/blattB/, {}, SLOW)
}
const writeBack = () => fireEvent.click(screen.getByText('Nach DATEV zurückschreiben'))

afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

describe('App — unsaved state after a save / write-back', () => {
  it('keeps the dot when the save response says still dirty', async () => {
    const calls = await renderApp({ save_info: () => ({ ok: true }), save_file: () => ({ ok: true, dirty: true }) })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await screen.findByText(/Gespeichert/, {}, SLOW)
    expect(title()).toContain('•')
    expect(called(calls, 'set_dirty').at(-1).args[0]).toBe(true)
  })

  it('keeps the dot when a write-back could not carry the tree changes', async () => {
    await renderApp({ save_to_datev: () => ({ ok: true, verdict: 'ok', local_saved: 'C:\\x\\99', local_kind: 'pdf', dirty: true }) })
    writeBack()
    await screen.findByText(/Nach DATEV zurückgeschrieben/)
    expect(title()).toContain('•')
  })

  it('clears the dot when the write-back saved everything', async () => {
    await renderApp({ save_to_datev: () => ({ ok: true, verdict: 'ok', local_saved: 'C:\\x\\99', local_kind: 'pdf', dirty: false }) })
    writeBack()
    await screen.findByText(/Nach DATEV zurückgeschrieben/)
    expect(title()).not.toContain('•')
  })
})

describe('App — another document opened during a write-back', () => {
  it.each([
    ['a refused write-back', { ok: false, verdict: 'locked', stale: true }],
    ['a refusal seen only by the UI', { ok: false, verdict: 'locked' }],
    ['a declined dialog', { ok: false, verdict: 'declined' }],
  ])('%s does not save the newly opened document', async (_label, answer) => {
    const pending = deferred()
    const calls = await renderApp({ save_to_datev: () => pending.promise })
    writeBack()
    await openB()
    pending.resolve(answer)
    await waitFor(() => expect(document.querySelector('.error').textContent).not.toBe(''))
    expect(called(calls, 'save_info')).toHaveLength(0)
    expect(called(calls, 'save_file')).toHaveLength(0)
  })

  it('a completed upload does not hand its provenance to the new document', async () => {
    const pending = deferred()
    await renderApp({ save_to_datev: () => pending.promise })
    writeBack()
    await openB()
    pending.resolve({ ok: true, verdict: 'ok', stale: true, provenance: treeA.datev,
                      local_error: 'Das Dokument wurde währenddessen gewechselt – lokal nicht gespeichert.' })
    await screen.findByText(/lokal nicht gespeichert/)
    expect(screen.queryByText(/Mit DATEV verknüpft/)).toBeNull()
  })
})

describe('App — another document opened during a drop import', () => {
  const drop = (...names) => {
    const files = names.map((n) => new File(['%PDF'], n, { type: 'application/pdf' }))
    fireEvent.drop(window, { dataTransfer: { files, types: ['Files'] } })
  }

  it('stops the remaining files and names everything not imported', async () => {
    const pending = deferred()
    const calls = await renderApp({ import_bytes: () => pending.promise })
    drop('eins.pdf', 'zwei.pdf')
    await waitFor(() => expect(called(calls, 'import_bytes')).toHaveLength(1))
    await openB()
    pending.resolve({ ok: false, stale: true, error: 'Import abgebrochen' })
    await screen.findByText(/Nicht importiert: eins\.pdf, zwei\.pdf/)
    expect(called(calls, 'import_bytes')).toHaveLength(1)
    expect(screen.queryByText('zwei.pdf')).toBeNull() // no placeholder left
  })

  it('a cancelled import dialog stays silent after the switch', async () => {
    const pending = deferred()
    const calls = await renderApp({ import_dialog: () => pending.promise })
    fireEvent.click(screen.getByRole('button', { name: 'Importieren' }))
    await waitFor(() => expect(called(calls, 'import_dialog')).toHaveLength(1))
    await openB()
    await act(async () => { pending.resolve({ ok: false, error: 'cancelled' }) })
    expect(screen.queryByText(/cancelled/)).toBeNull()
  })

  it('an import the core broke off names its files', async () => {
    await renderApp({ import_dialog: () => ({ ok: false, stale: true, error: 'cancelled', imported: ['eins.pdf'] }) })
    fireEvent.click(screen.getByRole('button', { name: 'Importieren' }))
    await screen.findByText(/Nicht importiert: eins\.pdf/)
  })

  it('an answer from before the switch is not applied over the new document', async () => {
    const pending = deferred()
    await renderApp({ import_bytes: () => pending.promise })
    drop('eins.pdf')
    await openB()
    pending.resolve(doc(treeA, { dirty: true, imported: ['eins.pdf'] }))
    await screen.findByText(/Nicht importiert: eins\.pdf/)
    expect(screen.getByText(/blattB/)).toBeInTheDocument()
    expect(screen.queryByText(/blattA/)).toBeNull()
  })
})

describe('a change on its way (audit round 72)', () => {
  it('counts as unsaved, and its late answer does not touch the next document', async () => {
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const answer = deferred()
    const calls = installApi({ open: () => doc(treeA), undo: () => answer.promise, can_undo: true,
      dispatch: () => answer.promise })
    render(<App />)
    fireEvent.click(await screen.findByText(/blattA/, {}, SLOW))
    fireEvent.keyDown(window, { key: 'F2' })
    const field = await waitFor(() => { const f = document.querySelector('.rename-input'); expect(f).toBeTruthy(); return f })
    fireEvent.change(field, { target: { value: 'neu' } })
    fireEvent.keyDown(field, { key: 'Enter' })
    await waitFor(() => expect(called(calls, 'dispatch')).toHaveLength(1), SLOW)
    await waitFor(() => expect(called(calls, 'set_dirty').at(-1).args[0]).toBe(true), SLOW)
    fireEvent.keyDown(window, { key: 'o', ctrlKey: true })
    await screen.findByText(/blattB/, {}, SLOW)
    expect(asked).toHaveBeenCalledTimes(1)
    await act(async () => { answer.resolve({ ok: false, error: 'unknown session' }) })
    expect(document.querySelector('p.error').textContent).toBe('')
    await waitFor(() => expect(called(calls, 'set_dirty').at(-1).args[0]).toBe(false), SLOW)
  })
  it('deleting counts as well (audit round 73)', async () => {
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const answer = deferred()
    const calls = installApi({ open: () => doc(treeA), dispatch: () => answer.promise })
    render(<App />)
    fireEvent.click(await screen.findByText(/blattA/, {}, SLOW))
    fireEvent.keyDown(window, { key: 'Delete' })
    await waitFor(() => expect(called(calls, 'set_dirty').at(-1).args[0]).toBe(true), SLOW)
    fireEvent.keyDown(window, { key: 'o', ctrlKey: true })
    await screen.findByText(/blattB/, {}, SLOW)
    expect(asked).toHaveBeenCalledTimes(1)
    await act(async () => { answer.resolve({ ...doc(treeA), ok: true }) })
    expect(screen.queryByText(/blattA/)).toBeNull()
    expect(screen.getByText(/blattB/)).toBeInTheDocument()
  })
})

describe('a failure that comes while something else is running (audit round 73)', () => {
  it('stays until it has been seen: the late answer takes only older ones away', async () => {
    const answers = [deferred(), deferred()]
    let sent = 0
    installApi({ open: () => doc(treeA, { can_undo: true }), undo: () => answers[sent++].promise, save_info: () => ({ ok: true }),
      save_file: () => ({ ok: false, error: 'Platte voll' }) })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    const shown = () => document.querySelector('p.error').textContent
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(shown()).toMatch(/Platte voll/), SLOW)
    await act(async () => { answers[0].resolve(doc(treeA, { can_undo: true })) })
    expect(shown()).toMatch(/Platte voll/)
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await act(async () => { answers[1].resolve(doc(treeA, { can_undo: true })) })
    expect(shown()).toBe('')
  })

  // audit round 74: the PDF export and the three DATEV actions took every failure away
  it('also when a PDF export ends after it', async () => {
    const written = deferred()
    installApi({ open: () => doc(treeA), save_info: () => ({ ok: true }), export_dialog: () => written.promise,
      save_file: () => ({ ok: false, error: 'Platte voll' }) })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Exportieren' }))
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(document.querySelector('p.error').textContent).toMatch(/Platte voll/), SLOW)
    await act(async () => { written.resolve({ ok: true, count: 1 }) })
    expect(document.querySelector('p.notice').textContent).toMatch(/PDF exportiert/)
    expect(document.querySelector('p.error').textContent).toMatch(/Platte voll/)
  })
})

// audit round 76: every call runs in a thread of its own, so an answer can overtake the one before it
describe('App — an answer that comes after a newer one', () => {
  const state = (rev, ...names) => doc({ ...treeA, datev: null, children: names.map((n) => leaf(n, n)) }, { rev, dirty: true, can_undo: true })
  const rows = () => [...document.querySelectorAll('.tree-pane .row .name')].map((e) => e.textContent.replace('📄 ', ''))
  const start = async (method, more = {}) => {
    const answers = []
    installApi({ open: () => state(1, 'blattA', 'zweites', 'drittes'), doc_state: () => state(3, 'drittes'), [method]: () => { answers.push(deferred()); return answers.at(-1).promise }, ...more })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    return answers
  }

  it('keeps the newer document on screen', async () => {
    const answers = await start('undo')
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(answers).toHaveLength(2), SLOW)
    await act(async () => { answers[1].resolve(state(3, 'blattA', 'neu')) })
    expect(rows()).toEqual(['blattA', 'neu'])
    await act(async () => { answers[0].resolve(state(2, 'blattA', 'alt')) })
    expect(rows()).toEqual(['blattA', 'neu'])
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(answers).toHaveLength(3), SLOW)
    await act(async () => { answers[2].resolve(state(4, 'blattA', 'neuer')) })
    expect(rows()).toEqual(['blattA', 'neuer'])
  })

  it('takes a change the core made in the reopened document before its answer arrived (audit round 84)', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const reopened = deferred()
    const answers = await start('undo', { open_file: () => reopened.promise })
    fireEvent.keyDown(window, { key: 'o', ctrlKey: true })
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(answers).toHaveLength(1), SLOW)
    await act(async () => { reopened.resolve(state(2, 'frisch')) })
    expect(rows()).toEqual(['frisch'])
    await act(async () => { answers[0].resolve(state(3, 'frisch', 'neu')) })
    expect(rows()).toEqual(['frisch', 'neu'])
  })

  it.each([
    ['the export question', () => fireEvent.click(screen.getByRole('button', { name: 'Export PDF' })), 'dialog'],
    ['the context menu', () => fireEvent.contextMenu(screen.getByText('zweites').closest('.row')), 'menu'],
  ])('%s about the document before goes when another one opens (audit round 84)', async (_what, ask, role) => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const reopened = deferred()
    await start('undo', { open_file: () => reopened.promise })
    fireEvent.keyDown(window, { key: 'o', ctrlKey: true })
    ask()
    await screen.findByRole(role)
    await act(async () => { reopened.resolve(state(2, 'frisch')) })
    expect(rows()).toEqual(['frisch'])
    expect(screen.queryByRole(role)).toBeNull()
  })

  it('a change from outside is shown while an entry is carried', async () => {
    await start('undo')
    fireEvent.click(screen.getByText('zweites'))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    expect(rows()).toEqual(['zweites', 'blattA', 'drittes'])
    await act(async () => { window.__belegRefresh() })
    expect(rows()).toEqual(['drittes'])
  })

  it('does not choose by an old tree after a deletion', async () => {
    const answers = await start('dispatch')
    fireEvent.click(screen.getByText('blattA'))
    fireEvent.keyDown(window, { key: 'Delete' })
    await waitFor(() => expect(answers).toHaveLength(1), SLOW)
    await act(async () => { window.__belegRefresh() })
    expect(rows()).toEqual(['drittes'])
    await act(async () => { answers[0].resolve(state(2, 'zweites', 'drittes')) })
    expect(rows()).toEqual(['drittes'])
    expect(screen.getByText('drittes').closest('[aria-selected]')).toHaveAttribute('aria-selected', 'true')
  })

  // audit round 77
  it('keeps an edit unsaved that overtook the answer of a save', async () => {
    const saved = deferred()
    installApi({ open: () => state(1, 'blattA', 'zweites'), undo: () => state(4, 'blattA', 'neu'), save_file: () => saved.promise })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await screen.findByText(/neu/, {}, SLOW)
    await act(async () => { saved.resolve({ ...state(3, 'blattA', 'zweites'), dirty: false, path: '/x/a.belegtool' }) })
    await waitFor(() => expect(document.querySelector('p.notice').textContent).toMatch(/Gespeichert/), SLOW)
    expect(title()).toMatch(/•/)
    expect(rows()).toEqual(['blattA', 'neu'])
  })

  // audit round 78
  it('offers „Rückgängig“ when the answer of a save overtook that of the edit', async () => {
    const deleted = deferred()
    installApi({
      open: () => ({ ...state(1, 'blattA', 'zweites'), dirty: false, can_undo: false }), dispatch: () => deleted.promise,
      save_file: () => ({ ...state(3, 'zweites'), dirty: false, path: '/x/a.belegtool' }),
    })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    fireEvent.click(screen.getByText('blattA'))
    fireEvent.keyDown(window, { key: 'Delete' })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(rows()).toEqual(['zweites']), SLOW)
    expect(screen.getByRole('button', { name: 'Rückgängig' })).toBeEnabled()
    await act(async () => { deleted.resolve(state(2, 'zweites')) })
    expect(screen.getByRole('button', { name: 'Rückgängig' })).toBeEnabled()
    expect(title()).not.toMatch(/•/)
  })

  // audit round 79
  it('a save that overtakes a split moves the selection to what took the place', async () => {
    const split = deferred()
    const calls = installApi({
      open: () => state(1, 'blattA', 'zweites'), dispatch: () => split.promise,
      save_file: () => ({ ...state(3, 'teil1', 'teil2', 'zweites'), dirty: false, path: '/x/a.belegtool' }),
    })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    fireEvent.click(screen.getByText('blattA'))
    fireEvent.keyDown(window, { key: 'Delete' }) // any change that takes the entry away
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(rows()).toEqual(['teil1', 'teil2', 'zweites']), SLOW)
    const chosen = () => [...document.querySelectorAll('[aria-selected="true"] .name')].map((e) => e.textContent)
    await waitFor(() => expect(chosen()).toHaveLength(1), SLOW)
    const shown = chosen()[0]
    await act(async () => { split.resolve(state(2, 'teil1', 'teil2', 'zweites')) })
    expect(chosen()).toEqual([shown])
    await waitFor(() => expect(called(calls, 'page_count').some((c) => shown.includes(c.args[1]))).toBe(true), SLOW)
    fireEvent.click(screen.getByText('zweites'), { shiftKey: true }) // a range starts at what is marked (audit round 80)
    expect(shown).toMatch(/teil1/)
    expect(chosen().map((name) => name.replace('📄 ', ''))).toEqual(['teil1', 'teil2', 'zweites'])
  })

  it('a deletion undone before its answer leaves nothing unsaved', async () => {
    const deleted = deferred()
    installApi({
      open: () => state(1, 'blattA', 'zweites'), dispatch: () => deleted.promise,
      undo: () => ({ ...state(3, 'blattA', 'zweites'), dirty: false }),
    })
    render(<App />)
    await screen.findByText(/blattA/, {}, SLOW)
    fireEvent.click(screen.getByText('blattA'))
    fireEvent.keyDown(window, { key: 'Delete' })
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(title()).not.toMatch(/•/), SLOW)
    await act(async () => { deleted.resolve(state(2, 'zweites')) })
    expect(rows()).toEqual(['blattA', 'zweites'])
    expect(title()).not.toMatch(/•/)
  })

  it.each([
    ['the write-back', { ok: true, verdict: 'ok', local_saved: 'C:\\x\\99', local_kind: 'pdf' }],
    ['the checked-out copy', { ok: true, verdict: 'checked_out_self', local_saved: 'C:\\x\\99', local_kind: 'pdf' }],
  ])('keeps an edit unsaved that overtook the answer of %s', async (_what, answer) => {
    const written = deferred()
    await renderApp({
      open: () => doc(treeA, { rev: 1, dirty: true, can_undo: true }), save_to_datev: () => written.promise,
      undo: () => doc({ ...treeA, children: [leaf('n', 'neu')] }, { rev: 3, dirty: true }),
    })
    writeBack()
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await screen.findByText(/neu/, {}, SLOW)
    await act(async () => { written.resolve({ ...answer, dirty: false, rev: 2 }) })
    await waitFor(() => expect(document.querySelector('p.notice').textContent).not.toBe(''), SLOW)
    expect(title()).toMatch(/•/)
  })
})
