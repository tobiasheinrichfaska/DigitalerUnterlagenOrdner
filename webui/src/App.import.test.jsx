// App-level UI tests for the IMPORT flow with fake (mocked) imports — the import
// button and OS file drag-drop — without a real backend / data model.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { folder, leaf, root } from './test-bridge'

const TREE = {
  id: 'root', name: 'Dok', is_folder: true, children: [
    { id: 'F', name: 'Gruppe', is_folder: true, collapsed: false, children: [] },
    { id: 'B', name: 'beta', is_folder: false, pdf_length: 1, has_source: true, children: [] },
  ],
}
// tree the import endpoints "return" — two imported siblings at the same level
const TREE_AFTER = {
  ...TREE,
  children: [
    ...TREE.children,
    { id: 'I1', name: 'eins.pdf', is_folder: false, pdf_length: 1, has_source: true, children: [] },
    { id: 'I2', name: 'zwei.pdf', is_folder: false, pdf_length: 1, has_source: true, children: [] },
  ],
}

function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false }),
    dispatch: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
    set_dirty: () => ({ ok: true }),
    page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
    import_dialog: () => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false }),
    repair_file: () => ({ ok: true, new_window: true }),
    import_bytes: () => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false }),
  }
  const api = new Proxy({ calls }, {
    get(t, prop) {
      if (prop === 'calls') return calls
      if (typeof prop !== 'string' || prop === 'then') return undefined
      return (...args) => { calls.push({ method: prop, args }); return (overrides[prop] || base[prop] || (() => ({ ok: true })))(...args) }
    },
  })
  window.pywebview = { api }
  return calls
}

async function renderApp(overrides) {
  const calls = installApi(overrides)
  render(<App />)
  await screen.findByText(/Gruppe/)
  return calls
}

const callsOf = (calls, m) => calls.filter((c) => c.method === m)

beforeEach(() => { vi.spyOn(window, 'confirm').mockReturnValue(true) })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

const READ = FileReader.prototype.readAsDataURL

describe('App import — toolbar button', () => {
  it('imports into the root when nothing/leaf is selected, and shows the new nodes', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(callsOf(calls, 'import_dialog').length).toBe(1))
    expect(callsOf(calls, 'import_dialog')[0].args[1]).toBeNull()  // target = null (root)
    expect(await screen.findByText(/eins\.pdf/)).toBeInTheDocument()
    expect(await screen.findByText(/zwei\.pdf/, {}, { timeout: 8000 })).toBeInTheDocument()
  })

  it('imports into the selected folder', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByText(/Gruppe/))   // select the folder
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(callsOf(calls, 'import_dialog').length).toBe(1))
    expect(callsOf(calls, 'import_dialog')[0].args[1]).toBe('F')
  })
})

describe('App import — partial import warning', () => {
  it('shows the composed warning in an aria-live error paragraph (localized at render)', async () => {
    const calls = await renderApp({
      import_dialog: () => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false,
        warning: 'geheim.pdf: Datei ist passwortgeschützt' }),
    })
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(callsOf(calls, 'import_dialog').length).toBe(1))
    // default language is German (the source), so the composite renders as-is;
    // the English mapping of these templates is locked in lib/messages.test.js
    const err = await screen.findByText(/Teilweise importiert — geheim\.pdf: Datei ist passwortgeschützt/)
    expect(err.closest('p.error')).toHaveAttribute('aria-live', 'polite')
  })
})

describe('App — always-mounted aria-live regions', () => {
  it('error + notice live regions exist (empty) before any error, and the error TEXT is inserted into the existing node', async () => {
    await renderApp({ import_dialog: () => ({ ok: false, error: 'nichts importiert' }) })
    // both regions are in the DOM from the start — screen readers only reliably
    // announce text inserted into an EXISTING live region, not a freshly mounted one
    const container = document.body
    const errRegion = container.querySelector('p.error[aria-live="polite"]')
    const noticeRegion = container.querySelector('p.notice[aria-live="polite"]')
    expect(errRegion).toBeInTheDocument()
    expect(noticeRegion).toBeInTheDocument()
    expect(errRegion).toHaveTextContent('')        // empty (visually collapsed via :empty CSS)
    expect(noticeRegion).toHaveTextContent('')

    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(errRegion).toHaveTextContent('nichts importiert'))
    // the SAME node received the text (it was never unmounted/remounted)
    expect(container.querySelector('p.error[aria-live="polite"]')).toBe(errRegion)
  })
})

describe('App — a cancelled file dialog', () => {
  it('is no error', async () => {
    const calls = await renderApp({ open_file: () => ({ ok: false, error: 'cancelled' }) })
    fireEvent.click(screen.getByRole('button', { name: 'Öffnen' }))
    await waitFor(() => expect(callsOf(calls, 'open_file')).toHaveLength(1))
    await new Promise((r) => { setTimeout(r, 50) })
    expect(document.querySelector('p.error')).toHaveTextContent('')
  })
})

describe('App — bridge REJECTION surfaces as a visible error', () => {
  it('a rejected core call sets the error region instead of dying silently', async () => {
    // regression: run() had no .catch → an api-level throw was an unhandled
    // rejection; the spinner cleared and the user saw nothing.
    await renderApp({ import_dialog: () => { throw new Error('Bridge weg') } })
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    const err = await screen.findByText(/Bridge weg/)
    expect(err.closest('p.error')).toHaveAttribute('aria-live', 'polite')
  })
})

describe('App import — OS file drag-drop (fake files)', () => {
  it('drops two fake files: placeholders appear, each is imported, then they land as siblings', async () => {
    // The mocked import stays pending until released: the placeholders only exist WHILE an
    // import is running, so an instantly-resolving mock raced the assertions on a slow CI
    // runner (flaky red on GitHub Actions, green locally).
    let release
    const gate = new Promise((resolve) => { release = resolve })
    const calls = await renderApp({
      import_bytes: () => gate.then(() => (
        { ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false })),
    })
    const files = [new File(['a'], 'eins.pdf'), new File(['b'], 'zwei.pdf')]
    fireEvent.drop(window, { dataTransfer: { files, types: ['Files'] } })

    // both dropped files show as progress placeholders immediately (same level)
    // explicit generous timeout: the 1000 ms default is too tight on a loaded CI runner
    expect(await screen.findByText(/eins\.pdf/, {}, { timeout: 8000 })).toBeInTheDocument()
    expect(await screen.findByText(/zwei\.pdf/, {}, { timeout: 8000 })).toBeInTheDocument()
    release()

    // each file is imported via import_bytes (sequentially, order preserved)
    await waitFor(() => expect(callsOf(calls, 'import_bytes').length).toBe(2), { timeout: 8000 })
    expect(callsOf(calls, 'import_bytes').map((c) => c.args[1])).toEqual(['eins.pdf', 'zwei.pdf'])
    // multiple files append (index null) so they don't collide / stagger
    for (const c of callsOf(calls, 'import_bytes')) expect(c.args[4]).toBeNull()
  })

  it('each file goes behind the one before, in front of the entry it was dropped on (audit round 84)', async () => {
    let n = 0
    const calls = await renderApp({ import_bytes: () => ({ ok: true, session: 's', tree: TREE, imported_last: `neu${++n}` }) })
    const row = screen.getByText(/beta/).closest('.row')
    row.getBoundingClientRect = () => ({ top: 0, height: 100, left: 0, width: 300 })
    const dataTransfer = { types: ['Files'], files: [new File(['a'], 'eins.pdf'), new File(['b'], 'zwei.pdf')] }
    for (const type of ['dragover', 'drop']) { // jsdom has no DragEvent: the place of the pointer needs a mouse event
      fireEvent(row, Object.assign(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: 20, clientY: 5 }), { dataTransfer }))
    }
    await waitFor(() => expect(callsOf(calls, 'import_bytes')).toHaveLength(2), { timeout: 8000 })
    expect(callsOf(calls, 'import_bytes').map((c) => c.args.slice(3))).toEqual([['root', 1, null, 'B'], ['root', 1, 'neu1', 'B']])
  })

  it('a dropped folder says what to do; the files beside it arrive (audit round 88)', async () => {
    const calls = await renderApp()
    const folder = new File([''], 'Belege 2025')
    const reader = vi.spyOn(FileReader.prototype, 'readAsDataURL').mockImplementation(function (file) {
      if (file !== folder) return READ.call(this, file)
      setTimeout(() => this.onerror(new Event('error')))
    })
    try {
      fireEvent.drop(window, { dataTransfer: { types: ['Files'], files: [folder, new File(['b'], 'zwei.pdf')] } })
      expect(await screen.findByText(/Belege 2025: nicht lesbar – bei einem Ordner bitte die Dateien darin ablegen/)).toBeInTheDocument()
      await waitFor(() => expect(callsOf(calls, 'import_bytes').map((c) => c.args[1])).toEqual(['zwei.pdf']))
    } finally { reader.mockRestore() }
  })

  it('only files call up the hint where to drop them', async () => {
    await renderApp()
    fireEvent.dragOver(window, { dataTransfer: { types: ['text/plain'] } })
    expect(document.querySelector('.drop-overlay')).toBeNull()
    fireEvent.dragOver(window, { dataTransfer: { types: ['Files'] } })
    expect(document.querySelector('.drop-overlay')).not.toBeNull()
  })
})

describe('App import/open — notice (not an error)', () => {
  it('open dialog: a notice shows in the notice bar, never as the corrupt-file banner', async () => {
    const calls = await renderApp({
      open_file: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false,
        notice: 'x.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren' }),
    })
    fireEvent.click(screen.getByRole('button', { name: /Öffnen/ }))
    await waitFor(() => expect(callsOf(calls, 'open_file').length).toBe(1))
    expect(await screen.findByText(/verschlüsseltes PDF/)).toBeInTheDocument()
    expect(screen.queryByText(/Datei beschädigt geladen/)).toBeNull()
  })

  it('import: a notice shows in the notice bar, not as "Teilweise importiert"', async () => {
    const calls = await renderApp({
      import_dialog: () => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false,
        notice: 'x.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren' }),
    })
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(callsOf(calls, 'import_dialog').length).toBe(1))
    expect(await screen.findByText(/verschlüsseltes PDF/)).toBeInTheDocument()
    expect(screen.queryByText(/Teilweise importiert/)).toBeNull()
  })

  it('import: warning AND notice together show both (notice not lost)', async () => {
    const calls = await renderApp({
      import_dialog: () => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false,
        warning: 'kaputt.pdf: Datei ist beschädigt',
        notice: 'x.pdf: verschlüsseltes PDF – Einschränkungen des Eigentümers (Drucken/Kopieren) gehen beim Bearbeiten verloren' }),
    })
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(callsOf(calls, 'import_dialog').length).toBe(1))
    expect(await screen.findByText(/Teilweise importiert/)).toBeInTheDocument()
    expect(await screen.findByText(/verschlüsseltes PDF/)).toBeInTheDocument()
  })
})

describe('App import — several dropped files: no refusal is lost (audit round 26)', () => {
  const ok = (extra) => ({ ok: true, session: 's', tree: TREE_AFTER, can_undo: true, can_redo: false, ...extra })
  const LOCKED = 'Datei ist passwortgeschützt'
  const dropAll = async (answers) => {
    const names = Object.keys(answers)
    const calls = await renderApp({ import_bytes: (_s, name) => answers[name]() })
    fireEvent.drop(window, { dataTransfer: { files: names.map((n) => new File(['a'], n)), types: ['Files'] } })
    await waitFor(() => expect(callsOf(calls, 'import_bytes')).toHaveLength(names.length))
    await waitFor(() => expect(document.querySelectorAll('.row.pending')).toHaveLength(0))
    return { error: () => document.querySelector('p.error').textContent, notice: () => document.querySelector('p.notice').textContent, calls }
  }

  it('refused, then a good one: the refused file is still named', async () => {
    const { error } = await dropAll({ 'a.pdf': () => ({ ok: false, error: `a.pdf: ${LOCKED}` }), 'b.pdf': () => ok() })
    await waitFor(() => expect(error()).toContain(`Teilweise importiert — a.pdf: ${LOCKED}`))
  })

  it('partial archive, then a good one: warning and notice stay', async () => {
    const { error, notice } = await dropAll({ 'a.zip': () => ok({ warning: `x.pdf: ${LOCKED}`, notice: 'Hinweis eins' }), 'b.pdf': () => ok({ notice: 'Hinweis zwei' }) })
    await waitFor(() => expect(error()).toContain(`Teilweise importiert — x.pdf: ${LOCKED}`))
    expect(notice()).toContain('Hinweis eins; Hinweis zwei')
  })

  it('all refused: every file is named, nothing claims a partial import', async () => {
    const { error } = await dropAll({ 'a.pdf': () => ({ ok: false, error: `a.pdf: ${LOCKED}` }), 'b.pdf': () => { throw new Error('Bridge weg') } })
    await waitFor(() => expect(error()).toContain(`a.pdf: ${LOCKED}; b.pdf: Bridge weg`))
    expect(error()).not.toContain('Teilweise')
  })

  it('a repair that fails leaves the other refused files named (audit round 93)', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const names = ['halb.pdf', 'leer.pdf']
    const calls = await renderApp({
      import_bytes: (_s, name) => ({ ok: false, error: `${name}: ${LOCKED}`, repair: name === 'halb.pdf' ? [{ token: 'r1', name }] : [] }),
      repair_file: () => ({ ok: false, error: 'halb.pdf: Reparatur fehlgeschlagen (Datei ist zu stark beschädigt)' }),
    })
    fireEvent.drop(window, { dataTransfer: { files: names.map((n) => new File(['a'], n)), types: ['Files'] } })
    await waitFor(() => expect(callsOf(calls, 'repair_file')).toHaveLength(1))
    await waitFor(() => expect(document.querySelector('p.error').textContent).toContain('Reparatur fehlgeschlagen'))
    expect(document.querySelector('p.error').textContent).toContain(`leer.pdf: ${LOCKED}`)
  })

  it('a repair is offered after all files are in, and its message survives', async () => {
    const { notice, calls } = await dropAll({
      'a.pdf': () => ({ ok: false, error: 'a.pdf: Datei ist unvollständig (PDF-Ende fehlt)', repair: [{ token: 'r1', name: 'a.pdf' }] }), 'b.pdf': () => ok() })
    await waitFor(() => expect(callsOf(calls, 'repair_file')).toHaveLength(1))
    const order = calls.map((c) => c.method).filter((m) => m === 'import_bytes' || m === 'repair_file')
    expect(order).toEqual(['import_bytes', 'import_bytes', 'repair_file'])
    await waitFor(() => expect(notice()).toContain('Die reparierte Kopie wurde in einem neuen Fenster geöffnet.'))
  })
})

it('two drops at once: the repair of each refused file is offered once', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  const waiting = []
  const calls = await renderApp({ import_bytes: (_s, name) => new Promise((done) => {
    waiting.push(() => done({ ok: false, error: `${name}: Datei ist unvollständig (PDF-Ende fehlt)`, repair: [{ token: name, name }] })) }) })
  for (const name of ['a.pdf', 'b.pdf']) {
    fireEvent.drop(window, { dataTransfer: { files: [new File(['a'], name)], types: ['Files'] } })
    await new Promise((r) => { setTimeout(r, 5) })
  }
  await waitFor(() => expect(callsOf(calls, 'import_bytes')).toHaveLength(2))
  waiting[0]()
  await waitFor(() => expect(document.querySelectorAll('.row.pending')).toHaveLength(1))
  waiting[1]()
  await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2))
  await new Promise((r) => { setTimeout(r, 50) })
  expect(confirm.mock.calls.map((c) => c[0].match(/[ab]\.pdf/)[0])).toEqual(['a.pdf', 'b.pdf'])
  confirm.mockRestore()
})

describe('App save — an old failure does not stand next to „Gespeichert“ (audit round 26)', () => {
  it('failed, then saved', async () => {
    let n = 0
    const calls = await renderApp({ save_info: () => ({ ok: true, has_alternatives: false, count: 0 }),
      save_file: () => (n++ ? { ok: true, dirty: false } : { ok: false, error: 'Zugriff verweigert' }) })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await screen.findByText(/Zugriff verweigert/)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(callsOf(calls, 'save_file')).toHaveLength(2))
    await screen.findByText(/Gespeichert/)
    expect(screen.queryByText(/Zugriff verweigert/)).toBeNull()
  })
})

const selectedRow = () => document.querySelector('[aria-selected="true"]')

describe('App import — a late answer must not reset the selection (audit v4, W-3)', () => {
  it('keeps the row the user clicked while the import was running', async () => {
    let resolveImport
    const before = root(folder('F', 'Gruppe', [leaf('A', 'alpha')]), leaf('B', 'beta'))
    const after = { ...before, children: [...before.children, leaf('I1', 'eins.pdf')] }
    const calls = await renderApp({
      open: () => ({ ok: true, session: 's', tree: before, can_undo: false, can_redo: false }),
      import_dialog: () => new Promise((r) => { resolveImport = () => r({ ok: true, session: 's', tree: after, can_undo: true, can_redo: false }) }),
    })
    fireEvent.click(screen.getByText(/alpha/))            // selected at import-click time
    fireEvent.click(screen.getByRole('button', { name: /Importieren/ }))
    await waitFor(() => expect(resolveImport).toBeTypeOf('function'))
    fireEvent.click(screen.getByText(/beta/))             // user moves on while it runs
    expect(selectedRow().textContent).toMatch(/beta/)
    resolveImport()
    await screen.findByText(/eins\.pdf/)
    expect(selectedRow().textContent).toMatch(/beta/)
    // the PRIMARY selection (drives the preview) must still be beta, not reset to alpha
    const pc = callsOf(calls, 'page_count')
    expect(pc[pc.length - 1].args[1]).toBe('B')
  })
})
