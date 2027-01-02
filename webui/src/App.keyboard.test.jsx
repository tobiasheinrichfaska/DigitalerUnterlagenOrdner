// App-level UI tests for keyboard navigation, optical carry-move, and folder
// collapse — with a mocked pywebview core (no real backend / data model).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { leaf, root, settle } from './test-bridge'

// root
//  ├ Gruppe (folder, expanded)
//  │   └ alpha
//  └ beta
const TREE = {
  id: 'root', name: 'Dok', is_folder: true, children: [
    { id: 'F', name: 'Gruppe', is_folder: true, collapsed: false, children: [
      { id: 'A', name: 'alpha', is_folder: false, pdf_length: 1, has_source: true, children: [] },
    ] },
    { id: 'B', name: 'beta', is_folder: false, pdf_length: 1, has_source: true, children: [] },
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
    render: () => ({ ok: true, pages: [] }),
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

const lastDispatch = (calls) => [...calls].reverse().find((c) => c.method === 'dispatch')?.args?.[1]

async function renderApp(overrides) {
  const calls = installApi(overrides)
  render(<App />)
  await screen.findByText(/Gruppe/) // wait for config+open to resolve and the tree to render
  return calls
}

beforeEach(() => { vi.spyOn(window, 'confirm').mockReturnValue(true) })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

describe('App keyboard — modal gating', () => {
  // Audit round 69: without the lock in useKeyboard every test stayed green.
  const DIALOG = '[aria-modal="true"]'
  const button = (name) => fireEvent.click(screen.getByRole('button', { name }))
  it.each([
    ['save', DIALOG, { save_info: () => ({ ok: true, has_alternatives: true, count: 1 }) }, () => button('Speichern')],
    ['overwrite', DIALOG, { save_file: () => ({ ok: false, code: 'confirm_overwrite', path: 'C:/x.pdf', name: 'x.pdf' }) }, () => button('Speichern')],
    ['export', DIALOG, {}, () => button('Export PDF')],
    ['help', DIALOG, {}, () => button('Hilfe')],
    ['DATEV filing', DIALOG, { datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
      datev_clients: () => ({ ok: true, clients: [{ guid: 'g', number: '1', name: 'Muster' }] }) },
    async () => { await waitFor(() => expect(screen.getByText('Nach DATEV ablegen')).toBeEnabled()); fireEvent.click(screen.getByText('Nach DATEV ablegen')) }],
    ['context menu', '[role="menu"]', {}, () => fireEvent.contextMenu(screen.getByText(/beta/))],
  ])('Ctrl+Z and Ctrl+N do nothing behind an open overlay: %s', async (_name, overlay, answers, open) => {
    const calls = await renderApp({
      open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      undo: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: true }),
      save_info: () => ({ ok: true, has_alternatives: false }), ...answers,
    })
    const count = () => calls.filter((c) => c.method === 'undo' || c.method === 'new_window').length
    const keys = async () => {
      fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true })
      fireEvent.keyDown(document.body, { key: 'n', ctrlKey: true })
      await settle(30)
    }
    fireEvent.click(screen.getByText(/beta/))
    await open()
    await waitFor(() => expect(document.querySelector(overlay)).not.toBeNull())
    await keys()
    expect(count()).toBe(0)
    fireEvent.keyDown(document.body, { key: 'F2' }) // audit round 87: renamed the entry behind the dialog
    expect(screen.queryByLabelText('Umbenennen')).toBeNull()
    // control: the same keys work once it is closed
    fireEvent.keyDown(document.querySelector(overlay), { key: 'Escape' })
    await waitFor(() => expect(document.querySelector(overlay)).toBeNull())
    await keys()
    expect(count()).toBeGreaterThan(0)
  })

  it.each([['Ctrl+Y', { key: 'y' }], ['Ctrl+Shift+Z', { key: 'Z', shiftKey: true }]])('%s redoes', async (_name, key) => {
    const both = { ok: true, session: 's', tree: TREE, can_undo: true, can_redo: true }
    const calls = await renderApp({ open: () => both, undo: () => both, redo: () => both })
    fireEvent.keyDown(window, { ...key, ctrlKey: true })
    await waitFor(() => expect(calls.filter((c) => /^(un|re)do$/.test(c.method)).map((c) => c.method)).toEqual(['redo']))
  })

  it('Delete / Ctrl+S / ArrowDown do nothing while the export dialog is open', async () => {
    const calls = await renderApp()
    // Select beta so Delete would normally dispatch
    fireEvent.click(screen.getByText(/beta/))
    // Click the Export PDF toolbar button — this synchronously opens the ExportDialog
    // (exportPdf() just calls setExportAsk({ids}) — no async, no bridge call)
    fireEvent.click(screen.getByRole('button', { name: /Export PDF/ }))
    // Dialog is now open — the export dialog h2 should be visible
    expect(screen.getByText('PDF exportieren')).toBeInTheDocument()
    // Snapshot dispatch count before firing keyboard events
    const countBefore = calls.filter((c) => c.method === 'dispatch').length
    // All of these must be swallowed by the modal gate in useKeyboard
    fireEvent.keyDown(window, { key: 'Delete' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    const countAfter = calls.filter((c) => c.method === 'dispatch').length
    expect(countAfter).toBe(countBefore) // no new dispatches while dialog is open
  })
})

describe('App keyboard — navigation', () => {
  it('ArrowDown moves the selection to the next visible node', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/Gruppe/))         // select folder F
    fireEvent.keyDown(window, { key: 'ArrowDown' })      // → a (F is expanded)
    await waitFor(() =>
      expect(document.querySelector('.row.primary')?.textContent).toMatch(/alpha/))
  })

  it.each(['ArrowDown', 'ArrowUp'])('%s with nothing chosen begins at the first row', async (key) => {
    await renderApp()
    expect(document.querySelector('.row.primary')).toBeNull()
    fireEvent.keyDown(window, { key })
    await waitFor(() => expect(document.querySelector('.row.primary')).toBe(document.querySelector('.row')))
  })

  it('an undo that closes the folder over the chosen entry: the folder is chosen, the arrows go on there (audit round 79)', async () => {
    const closed = { ...TREE, children: [TREE.children[1], { ...TREE.children[0], collapsed: true }] }
    await renderApp({ open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      undo: () => ({ ok: true, session: 's', tree: closed, can_undo: false, can_redo: true }) })
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(screen.queryByText(/alpha/)).toBeNull())
    const chosen = () => document.querySelector('.row.primary')?.textContent
    await waitFor(() => expect(chosen()).toMatch(/Gruppe/))
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    await waitFor(() => expect(chosen()).toMatch(/beta/))
  })

  it('R10-3: scroll keys inside the preview region are not hijacked by tree navigation', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/Gruppe/))
    const region = document.createElement('div')
    region.setAttribute('role', 'region'); region.tabIndex = 0
    document.body.appendChild(region)
    for (const key of ['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End']) {
      const notPrevented = fireEvent.keyDown(region, { key })
      expect(notPrevented, key).toBe(true)
    }
    expect(document.querySelector('.row.primary')?.textContent).toMatch(/Gruppe/)
    region.remove()
  })
})

describe('App keyboard — folder collapse via ←', () => {
  it('ArrowLeft on an expanded folder dispatches SetCollapsed', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByText(/Gruppe/))
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    await waitFor(() =>
      expect(lastDispatch(calls)).toEqual({ type: 'SetCollapsed', node_id: 'F', collapsed: true }))
  })
})

describe('App keyboard — optical carry-move', () => {
  it('while an entry is carried the rows cannot be dragged: their places are a preview (audit round 37)', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    const rows = () => screen.getAllByRole('treeitem')
    expect(rows().some((r) => r.draggable)).toBe(true)
    fireEvent.keyDown(window, { key: 'Insert' })
    expect(rows().some((r) => r.draggable)).toBe(false)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(rows().some((r) => r.draggable)).toBe(true)
  })

  it('Insert → ArrowUp → Insert commits a single Move; nothing before the drop', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByText(/beta/))          // select leaf b (index 1 under root)
    fireEvent.keyDown(window, { key: 'Insert' })           // grab
    fireEvent.keyDown(window, { key: 'ArrowUp' })          // move OPTICALLY (no dispatch yet)
    expect(lastDispatch(calls)).toBeUndefined()
    fireEvent.keyDown(window, { key: 'Insert' })           // drop → one Move
    await waitFor(() =>
      expect(lastDispatch(calls)).toEqual({ type: 'Move', node_id: 'B', new_parent_id: 'root', index: 0 }))
  })

  it('Escape cancels the carry without dispatching', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    fireEvent.keyDown(window, { key: 'Escape' })
    fireEvent.keyDown(window, { key: 'Insert' }) // would re-grab, but no drop happened
    await new Promise((r) => { setTimeout(r, 20) }) // a drop is sent a moment later
    expect(lastDispatch(calls)).toBeUndefined()
  })
})

describe('App keyboard — carry is cleared by whole-document changes (AP-1)', () => {
  const TREE_B = {
    id: 'rootB', name: 'DokB', is_folder: true, children: [
      { id: 'G', name: 'gamma', is_folder: false, pdf_length: 1, has_source: true, children: [] },
    ],
  }

  it('opening another file while carrying shows the NEW tree, not the stale grab snapshot', async () => {
    await renderApp({ open_file: () => ({ ok: true, session: 's', tree: TREE_B, can_undo: false, can_redo: false }) })
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.click(screen.getByRole('button', { name: 'Öffnen' }))
    await screen.findByText(/gamma/)
    expect(screen.queryByText(/alpha/)).toBeNull()
  })

  it.each([['s', 'save_file'], ['e', null]])('Ctrl+%s while carrying drops the entry first, then does it (audit round 91)', async (key, method) => {
    const calls = await renderApp({ save_info: () => ({ ok: true, has_alternatives: false }) })
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    fireEvent.keyDown(window, { key, ctrlKey: true })
    if (method) await waitFor(() => expect(calls.some((c) => c.method === method)).toBe(true))
    else await screen.findByText('Exportieren')
    expect(lastDispatch(calls)).toMatchObject({ type: 'Move', node_id: 'B' })
  })
  it('undo while carrying shows the new tree', async () => {
    await renderApp({
      open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      undo: () => ({ ok: true, session: 's', tree: TREE_B, can_undo: false, can_redo: true }),
    })
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.click(screen.getByRole('button', { name: 'Rückgängig' }))
    await screen.findByText(/gamma/)
    expect(screen.queryByText(/alpha/)).toBeNull()
  })
})

describe('App keyboard: a control that takes no text keeps its own keys, not the Ctrl shortcuts (audit round 30)', () => {
  it('Ctrl+S works from the method list, arrows and Delete stay with it', async () => {
    const calls = await renderApp({ save_info: () => ({ ok: true }) })
    fireEvent.click(screen.getByText(/beta/))
    const list = await screen.findByRole('combobox', { name: 'Komprimierungsmethode' })
    list.focus()
    fireEvent.keyDown(list, { key: 'ArrowUp' })
    fireEvent.keyDown(list, { key: 'Delete' })
    expect(screen.getByRole('treeitem', { selected: true })).toHaveTextContent('beta')
    expect(calls.filter((c) => c.method === 'dispatch')).toHaveLength(0)
    fireEvent.keyDown(list, { key: 's', ctrlKey: true })
    await waitFor(() => expect(calls.some((c) => c.method === 'save_info')).toBe(true))
  })
})

describe('App keyboard: F2 (audit round 87)', () => {
  it('does not break off a carry', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.queryByLabelText('Umbenennen')).toBeNull()
    expect(document.querySelector('.grabbed')).not.toBeNull()
    fireEvent.keyDown(window, { key: 'Escape' })
    fireEvent.keyDown(window, { key: 'F2' })
    expect(await screen.findByLabelText('Umbenennen')).toBeInTheDocument()
  })

  it('neither F2 nor Insert reaches the tree from the open save menu (audit round 88)', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.click(screen.getByRole('button', { name: 'Weitere Speicheroptionen' }))
    const item = screen.getByRole('menuitem', { name: /Speichern unter/ })
    expect(item).toHaveFocus()
    for (const key of ['F2', 'Insert']) fireEvent.keyDown(item, { key })
    expect(screen.queryByLabelText('Umbenennen')).toBeNull()
    expect(document.querySelector('.grabbed')).toBeNull()
  })

  it('a name left as it was is no change', async () => {
    const calls = await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    for (const [typed, count] of [[null, 0], ['  beta ', 0], ['neu', 1]]) {
      fireEvent.keyDown(window, { key: 'F2' })
      const field = await screen.findByLabelText('Umbenennen')
      if (typed) fireEvent.change(field, { target: { value: typed } })
      fireEvent.keyDown(field, { key: 'Enter' })
      await waitFor(() => expect(screen.queryByLabelText('Umbenennen')).toBeNull())
      expect(calls.filter((c) => c.method === 'dispatch' && c.args[1].type === 'Rename')).toHaveLength(count)
    }
  })
})

describe('App keyboard: Ctrl+S while a name or tag is typed (audit round 82)', () => {
  const sent = (calls) => calls.map((c) => (c.method === 'dispatch' ? c.args[1].type : c.method)).filter((m) => /^(Rename|TagMany|save_info)$/.test(m))
  it('takes over the name being typed, then saves', async () => {
    const calls = await renderApp({ save_info: () => ({ ok: true }) })
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.keyDown(window, { key: 'F2' })
    const field = await screen.findByLabelText('Umbenennen')
    field.focus()
    fireEvent.change(field, { target: { value: 'neu' } })
    expect(fireEvent.keyDown(field, { key: 's', ctrlKey: true })).toBe(false) // never the browser's own "save page"
    await waitFor(() => expect(sent(calls)).toEqual(['Rename', 'save_info']))
    expect(screen.queryByLabelText('Umbenennen')).toBeNull()
  })
  it('takes over the tag being typed, saves once and lets the user type on', async () => {
    const calls = await renderApp({ save_info: () => ({ ok: true }) })
    fireEvent.click(screen.getByText(/beta/))
    if (!screen.queryByLabelText('+ Tag')) fireEvent.click(screen.getByRole('button', { name: /^Tags/ }))
    const field = await screen.findByLabelText('+ Tag')
    field.focus()
    fireEvent.change(field, { target: { value: 'Miete' } })
    fireEvent.keyDown(field, { key: 's', ctrlKey: true, repeat: true }) // a held key
    await settle()
    expect(sent(calls)).toEqual([])
    fireEvent.keyDown(field, { key: 's', ctrlKey: true })
    await waitFor(() => expect(sent(calls)).toEqual(['TagMany', 'save_info']))
    await settle()
    expect(sent(calls)).toHaveLength(2)
    expect(document.activeElement).toBe(field)
  })
  it('every other key stays with the field', async () => {
    const calls = await renderApp({ save_info: () => ({ ok: true }) })
    const field = document.querySelector('.tvb-search input') ?? document.body.appendChild(document.createElement('input'))
    for (const extra of [{}, { ctrlKey: true, altKey: true }, { ctrlKey: true, shiftKey: true }]) expect(fireEvent.keyDown(field, { key: 's', ...extra })).toBe(true)
    await settle()
    expect(sent(calls)).toEqual([])
  })
})

describe('App keyboard — a running carry ends (audit round 42)', () => {
  const T = root(leaf('A', 'alpha', { tags: ['bank'] }), leaf('B', 'beta'), leaf('C', 'gamma'))
  const row = (name) => screen.queryByText(new RegExp(name))?.closest('[role="treeitem"]')
  beforeEach(async () => {
    installApi({
      open: () => ({ ok: true, session: 's', tree: T, can_undo: true, can_redo: false }),
      dispatch: () => ({ ok: true, session: 's', tree: root(T.children[0], T.children[2]), can_undo: true, can_redo: false }),
    })
    render(<App />)
    await screen.findByText(/alpha/)
  })
  const carry = (name) => {
    fireEvent.click(screen.getByText(new RegExp(name)))
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    expect(document.querySelector('.row.grabbed')).not.toBeNull()
  }

  it('ends when the carried entry is deleted', async () => {
    carry('beta')
    fireEvent.contextMenu(row('beta'))
    fireEvent.click(await screen.findByRole('menuitem', { name: /Löschen/ }))
    await waitFor(() => expect(row('beta')).toBeFalsy())
    expect(document.querySelector('.row.grabbed')).toBeNull()
  })

  it('ends when a tag search starts, so the search filters', async () => {
    carry('beta')
    fireEvent.change(screen.getByPlaceholderText(/Tags suchen/), { target: { value: 'bank' } })
    await waitFor(() => expect(row('beta')).toBeFalsy())
    expect(row('alpha')).toBeTruthy()
  })
})
