// App-level integration tests for tree selection: plain click (single),
// Ctrl/Cmd-click (toggle add/remove), and Shift-click (range over the VISIBLE
// pre-order). Selection is asserted through `aria-selected` on each treeitem —
// the source of truth the UI and screen readers both read — and the preview
// "primary" node through the `.row.primary` class. Mocked pywebview core.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { dispatched, folder, installBridge, leaf as bridgeLeaf, root, settle } from './test-bridge'

// root
//  ├ alpha   (leaf)
//  ├ beta    (leaf)
//  ├ gamma   (leaf)
//  └ Gruppe  (folder, expanded)
//      └ delta (leaf)
// visible pre-order: alpha, beta, gamma, Gruppe, delta
const leaf = (id, name) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, children: [] })
const TREE = {
  id: 'root', name: 'Dok', is_folder: true, children: [
    leaf('A', 'alpha'), leaf('B', 'beta'), leaf('C', 'gamma'),
    { id: 'G', name: 'Gruppe', is_folder: true, collapsed: false, children: [leaf('D', 'delta')] },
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

async function renderApp() {
  installApi()
  render(<App />)
  await screen.findByText(/alpha/)
}

const rowOf = (name) => screen.getByText(new RegExp(name)).closest('[role="treeitem"]')
const isSel = (name) => rowOf(name).getAttribute('aria-selected') === 'true'
const selCount = () => document.querySelectorAll('[role="treeitem"][aria-selected="true"]').length
const primaryText = () => document.querySelector('.row.primary')?.textContent

beforeEach(() => { vi.spyOn(window, 'confirm').mockReturnValue(true) })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

describe('„In neuen Ordner“', () => {
  it.each([[['delta', 'epsilon'], 'G'], [['alpha', 'delta'], 'root']])('of %s goes into %s', async (names, parent) => {
    vi.spyOn(window, 'prompt').mockReturnValue('Neu')
    const deep = { ...TREE, children: [...TREE.children.slice(0, 3), { ...TREE.children[3], children: [leaf('D', 'delta'), leaf('E', 'epsilon')] }] }
    const calls = installApi({ open: () => ({ ok: true, session: 's', tree: deep, can_undo: false, can_redo: false }) })
    render(<App />)
    await screen.findByText(/alpha/)
    fireEvent.click(rowOf(names[0]))
    fireEvent.click(rowOf(names[1]), { ctrlKey: true })
    fireEvent.contextMenu(rowOf(names[1]))
    fireEvent.click(await screen.findByRole('menuitem', { name: /In neuen Ordner/ }))
    await waitFor(() => expect(calls.find((c) => c.method === 'dispatch')?.args[1])
      .toMatchObject({ type: 'GroupIntoFolder', parent_id: parent, node_ids: names.map((n) => n[0].toUpperCase()) }))
  })
})

describe('selection — plain click', () => {
  it('selects exactly the clicked node and makes it primary', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/beta/))
    expect(isSel('beta')).toBe(true)
    expect(selCount()).toBe(1)
    expect(primaryText()).toMatch(/beta/)
  })
})

describe('selection — Ctrl/Cmd-click (toggle)', () => {
  it('adds further nodes to the selection', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
    expect(isSel('alpha')).toBe(true)
    expect(isSel('gamma')).toBe(true)
    expect(selCount()).toBe(2)
  })

  it('Cmd (metaKey) behaves like Ctrl on mac', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/beta/), { metaKey: true })
    expect(selCount()).toBe(2)
  })

  it('Ctrl-clicking an already-selected node removes it; primary falls back to the last remaining', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/beta/), { ctrlKey: true })   // [alpha, beta]
    fireEvent.click(screen.getByText(/alpha/), { ctrlKey: true })  // remove alpha → [beta]
    expect(isSel('alpha')).toBe(false)
    expect(isSel('beta')).toBe(true)
    expect(selCount()).toBe(1)
    expect(primaryText()).toMatch(/beta/)
  })

  it('of several left the one chosen last is shown (audit round 101)', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    for (const name of [/beta/, /gamma/, /gamma/]) fireEvent.click(screen.getByText(name), { ctrlKey: true })
    expect([selCount(), primaryText()]).toEqual([2, expect.stringMatching(/beta/)])
  })
})

describe('selection — Shift-click (range)', () => {
  it('selects the contiguous range over the visible pre-order from the anchor', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))                      // anchor = alpha
    fireEvent.click(screen.getByText(/gamma/), { shiftKey: true })  // alpha..gamma
    expect(isSel('alpha')).toBe(true)
    expect(isSel('beta')).toBe(true)
    expect(isSel('gamma')).toBe(true)
    expect(isSel('Gruppe')).toBe(false)
    expect(isSel('delta')).toBe(false)
    expect(selCount()).toBe(3)
  })
})

describe('selection + Insert carry-move (multi-node)', () => {
  const lastDispatch = () => {
    const calls = window.pywebview.api.calls
    return [...calls].reverse().find((c) => c.method === 'dispatch')?.args?.[1]
  }
  const singleMoveCount = () => window.pywebview.api.calls.filter((c) => c.args?.[1]?.type === 'Move').length

  // A multi-selection is "locked in" by Insert: the primary moves optically while the
  // rest stay visibly selected, and the whole block follows on drop as ONE undoable
  // MoveMany. node_ids land contiguously at the primary's drop slot (the core discounts
  // the moved-out siblings before it), so [alpha, gamma] reorder to sit before beta.
  it('Insert→Arrow→Insert moves the WHOLE selection as one MoveMany', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))                    // [alpha] (A, idx 0)
    fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true }) // [alpha, gamma], primary = gamma (C, idx 2)
    expect(selCount()).toBe(2)

    fireEvent.keyDown(window, { key: 'Insert' })   // grab the block (primary = gamma)
    fireEvent.keyDown(window, { key: 'ArrowUp' })  // primary moves optically (idx 2 → before beta)
    fireEvent.keyDown(window, { key: 'Insert' })   // drop → one MoveMany

    await waitFor(() =>
      expect(lastDispatch()).toMatchObject({ type: 'MoveMany', node_ids: ['A', 'C'], new_parent_id: 'root', index: 1 }))
    expect(singleMoveCount()).toBe(0)              // not a single-node Move
  })

  it('a single-node Insert carry still dispatches a plain Move (no MoveMany)', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/gamma/))     // single selection (C, idx 2)
    fireEvent.keyDown(window, { key: 'Insert' })
    fireEvent.keyDown(window, { key: 'ArrowUp' })
    fireEvent.keyDown(window, { key: 'Insert' })
    await waitFor(() => expect(lastDispatch()).toMatchObject({ type: 'Move', node_id: 'C' }))
    expect(window.pywebview.api.calls.filter((c) => c.args?.[1]?.type === 'MoveMany').length).toBe(0)
  })
})

describe('selection — closing a folder over it (audit round 68)', () => {
  const closeGroup = () => fireEvent.click(rowOf('Gruppe').querySelector('.tw-chevron'))

  it('moves the selection up to the folder: Delete never hits an entry that is not shown', async () => {
    const calls = installApi()
    render(<App />)
    fireEvent.click(await screen.findByText(/delta/))
    closeGroup()
    expect(isSel('Gruppe')).toBe(true)
    expect(selCount()).toBe(1)
    fireEvent.keyDown(window, { key: 'Delete' })
    await waitFor(() => expect(calls.filter((c) => c.method === 'dispatch').at(-1).args[1])
      .toEqual({ type: 'DeleteMany', node_ids: ['G'] }))
  })

  it('of several chosen entries the ones still shown stay chosen, the folder is not added', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/delta/), { ctrlKey: true })
    closeGroup()
    expect(isSel('alpha')).toBe(true)
    expect(selCount()).toBe(1)
    expect(primaryText()).toContain('alpha')
  })
})

describe('deleting on a slow machine (audit round 70)', () => {
  it('an entry chosen while the deletion runs stays chosen: a second Delete never hits another one', async () => {
    const [a, b, c] = [leaf('A', 'alpha'), leaf('B', 'beta'), leaf('C', 'gamma')]
    let answer
    installBridge(root(a, b, c), { dispatch: () => new Promise((done) => {
      answer = () => done({ ok: true, session: 's', tree: root(b, c), can_undo: true, can_redo: false })
    }) })
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    fireEvent.keyDown(document.body, { key: 'Delete' })
    await waitFor(() => expect(answer).toBeTruthy())
    fireEvent.click(screen.getByText(/gamma/))
    answer()
    await waitFor(() => expect(screen.queryByText(/alpha/)).toBeNull())
    await settle()
    expect([isSel('beta'), isSel('gamma')]).toEqual([false, true])
    expect(primaryText()).toMatch(/gamma/)
  })
})

describe('selection — collapse back to single', () => {
  it('a plain click after a multi-selection selects only the clicked node', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/gamma/), { shiftKey: true })  // [alpha, beta, gamma]
    expect(selCount()).toBe(3)
    fireEvent.click(screen.getByText(/delta/))                      // plain click on a non-primary node
    expect(selCount()).toBe(1)
    expect(isSel('delta')).toBe(true)
  })
})

describe('selection — a change landing late keeps the newer selection (F4, audit r1)', () => {
  it('selecting another node while an undo is pending: the newer pick stays selected after it resolves', async () => {
    let resolve
    const calls = installApi()
    // swap dispatch for a deferred one
    const api = window.pywebview.api
    window.pywebview.api = new Proxy({}, {
      get(t, prop) {
        if (prop === 'open') return () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false })
        if (prop === 'undo') return (...a) => { calls.push({ method: 'undo', args: a }); return new Promise((r) => { resolve = r }) }
        return api[prop]
      },
    })
    render(<App />)
    await screen.findByText(/alpha/)
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true })      // starts an undo
    await waitFor(() => expect(calls.some((c) => c.method === 'undo')).toBe(true))
    fireEvent.click(screen.getByText(/gamma/))                // user moves on while it runs
    resolve({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false })
    await new Promise((r) => setTimeout(r, 50))
    expect(primaryText()).toMatch(/gamma/)
    // `selected` itself (the preview driver) must be gamma too — the stale-closure
    // bug reset it to alpha while selectedIds/primary still showed gamma. The preview
    // geometry fetch is keyed by `selected`, so the LAST page_count call names it.
    const pc = calls.filter((c) => c.method === 'page_count')
    expect(pc.length).toBeGreaterThan(0)
    expect(pc[pc.length - 1].args[1]).toBe('C')
  })
})

describe('the preview follows the method list when only the selection changes (audit round 31)', () => {
  // The list said „PNG“ and offered to apply it, while the pages were the uncompressed ones again.
  const setup31 = async () => {
    installApi()
    const inner = window.pywebview.api
    const shown = []
    const px = 'data:image/png;base64,AAAA'
    window.pywebview = { api: new Proxy({}, { get(_, prop) {
      if (prop === 'then') return undefined
      if (prop === 'compress_options') return () => ({ ok: true, options: [{ method: 'png', size: 10 }], original_size: 100 })
      if (prop === 'page_count') return () => ({ ok: true, count: 1 })
      if (prop === 'page_dims') return () => ({ ok: true, dims: [[595, 842]] })
      if (prop === 'render_window') return () => { shown.push('plain'); return { ok: true, pages: [px] } }
      if (prop === 'render_compressed_window') return (_s, _id, _d, m) => { shown.push(m); return { ok: true, pages: [px] } }
      return inner[prop]
    } }) }
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    fireEvent.click(screen.getByText(/beta/), { ctrlKey: true })
    await waitFor(() => expect(shown.at(-1)).toBe('png'))
    expect(primaryText()).toMatch(/beta/)
    return shown
  }
  it.each([
    ['clicking the shown entry again', () => fireEvent.click(screen.getByText(/beta/)), /beta/],
    ['deselecting another entry', () => fireEvent.click(screen.getByText(/alpha/), { ctrlKey: true }), /beta/],
    ['deleting the entry above (context menu)', async () => {
      fireEvent.click(screen.getByText(/alpha/), { ctrlKey: true }) // only beta is selected
      fireEvent.contextMenu(screen.getByText(/alpha/))
      const { id, children, ...rest } = TREE
      window.pywebview.api = new Proxy(window.pywebview.api, { get: (t, p) => (p === 'dispatch'
        ? () => ({ ok: true, session: 's', tree: { id, ...rest, children: children.slice(1) } }) : t[p]) })
      fireEvent.click(screen.getByRole('menuitem', { name: 'Löschen' }))
      await waitFor(() => expect(screen.queryByText(/alpha/)).toBeNull())
    }, /beta/],
  ])('%s keeps the compressed preview', async (_n, act31, primary) => {
    const shown = await setup31()
    await act31()
    await new Promise((r) => { setTimeout(r, 60) })
    expect(primaryText()).toMatch(primary)
    expect(selCount()).toBe(1)
    expect(screen.getByRole('combobox', { name: 'Komprimierungsmethode' }).value).toBe('png')
    expect(shown.at(-1)).toBe('png')
  })
})

describe('selection — undo and folders (audit round 42)', () => {
  it('undo that removes the primary entry hands over to one that is still selected', async () => {
    installBridge(TREE, {
      open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      undo: () => ({ ok: true, session: 's', tree: { ...TREE, children: TREE.children.filter((c) => c.id !== 'C') }, can_undo: false, can_redo: false }),
    })
    render(<App />)
    await screen.findByText(/alpha/)
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
    fireEvent.click(screen.getByRole('button', { name: /Rückgängig/ }))
    await waitFor(() => expect(screen.queryByText(/gamma/)).toBeNull())
    expect(primaryText()).toMatch(/alpha/)
  })

  it('a folder shows no compression or rotation controls', async () => {
    await renderApp()
    fireEvent.click(screen.getByText(/Gruppe/))
    expect(document.querySelector('.preview-controls')).toBeNull()
    fireEvent.click(screen.getByText(/alpha/))
    expect(document.querySelector('.preview-controls')).not.toBeNull()
  })
})

describe('deleting a folder from the context menu asks like the Delete key (audit R3-UI-6)', () => {
  const T = root(folder('F', 'Ordner', [leaf('K', 'Kind')]))
  async function openMenuDelete() {
    const calls = installBridge(T)
    render(<App />)
    await screen.findByText(/Kind/)
    fireEvent.contextMenu(screen.getByText(/Ordner/).closest('.row'), { clientX: 20, clientY: 20 })
    fireEvent.click(await screen.findByText('Löschen'))
    await settle()
    return calls
  }
  it('cancelled confirm → no dispatch', async () => {
    const conf = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const calls = await openMenuDelete()
    expect(conf).toHaveBeenCalled()
    expect(dispatched(calls)).toEqual([])
  })
  it('accepted confirm → deletes the folder', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const calls = await openMenuDelete()
    expect(dispatched(calls)).toEqual([{ type: 'DeleteMany', node_ids: ['F'] }])
  })
})

it('„Löschen“ on an entry that is not marked deletes that one, not the marked ones (audit round 94)', async () => {
  const calls = installBridge(root(bridgeLeaf('A', 'alpha'), bridgeLeaf('B', 'beta'), bridgeLeaf('C', 'gamma')))
  render(<App />)
  fireEvent.click(await screen.findByText(/beta/))
  fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
  fireEvent.contextMenu(screen.getByText(/alpha/))
  fireEvent.click(await screen.findByText('Löschen'))
  await settle()
  expect(dispatched(calls)).toEqual([{ type: 'DeleteMany', node_ids: ['A'] }])
})

describe('the chosen entry goes away (audit round 72)', () => {
  it('after merging, the new entry is chosen and the arrow keys go on from there', async () => {
    const answers = {
      dispatch: () => ({ ok: true, session: 's', can_undo: true, can_redo: false,
        tree: root(bridgeLeaf('A', 'alpha'), bridgeLeaf('N', 'neu'), bridgeLeaf('D', 'delta')) }),
    }
    installBridge(root(bridgeLeaf('A', 'alpha'), bridgeLeaf('B', 'beta'), bridgeLeaf('C', 'gamma'), bridgeLeaf('D', 'delta')), answers)
    render(<App />)
    fireEvent.click(await screen.findByText(/beta/))
    fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
    fireEvent.contextMenu(screen.getByText(/gamma/))
    fireEvent.click(await screen.findByText(/Zusammenführen → 1 PDF/))
    await waitFor(() => expect(isSel('neu')).toBe(true))
    expect(primaryText()).toMatch(/neu/)
    expect(selCount()).toBe(1)
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    await waitFor(() => expect(isSel('delta')).toBe(true))
  })
})

describe('the chosen entry ends up in a closed folder (audit round 73)', () => {
  const closed = (...children) => ({ ...folder('F', 'Bank', children), collapsed: true })
  const answer = { ok: true, session: 's', can_undo: true, can_redo: true,
    tree: root(closed(bridgeLeaf('B', 'beta'), bridgeLeaf('C', 'gamma')), bridgeLeaf('D', 'delta')) }
  const start = async () => {
    const open = root(folder('F', 'Bank', [bridgeLeaf('B', 'beta'), bridgeLeaf('C', 'gamma')]), bridgeLeaf('D', 'delta'))
    const calls = installBridge(open, { open: () => ({ ...answer, tree: open }), undo: () => answer, dispatch: () => answer })
    render(<App />)
    fireEvent.click(await screen.findByText(/beta/))
    return calls
  }

  it('the folder takes its place: Delete asks about the folder, never removes what is not shown', async () => {
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const calls = await start()
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(screen.queryByText(/beta/)).toBeNull())
    expect(isSel('Bank')).toBe(true)
    expect(primaryText()).toMatch(/Bank/)
    fireEvent.keyDown(window, { key: 'Delete' })
    expect(asked).toHaveBeenCalledTimes(1)
    expect(dispatched(calls)).toEqual([])
  })

  it('of several chosen ones those still shown stay', async () => {
    await start()
    fireEvent.click(screen.getByText(/delta/), { ctrlKey: true })
    fireEvent.click(screen.getByText(/gamma/), { ctrlKey: true })
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(screen.queryByText(/beta/)).toBeNull())
    expect([selCount(), isSel('delta'), primaryText()]).toEqual([1, true, expect.stringMatching(/delta/)])
  })
})

describe('the chosen entry is hidden once a tag view ends (audit round 74)', () => {
  it('its closed folder takes its place at once: neither Delete nor the next answer acts on what is not shown', async () => {
    const F = folder('F', 'Bank', [bridgeLeaf('B', 'beta', { tags: ['Giro'] })], { collapsed: true })
    const calls = installBridge(root(F, bridgeLeaf('D', 'delta')))
    render(<App />)
    fireEvent.change(await screen.findByPlaceholderText('Tags suchen…'), { target: { value: 'giro' } })
    fireEvent.click(await screen.findByText(/beta/))
    expect(isSel('beta')).toBe(true)
    const into = vi.fn()
    Element.prototype.scrollIntoView = into
    fireEvent.click(screen.getByRole('button', { name: 'Ansicht zurücksetzen' }))
    expect(primaryText()).toMatch(/Bank/)
    expect(into.mock.contexts.at(-1)).toBe(document.querySelector('.row.primary')) // and it is in sight
    delete Element.prototype.scrollIntoView
    fireEvent.keyDown(window, { key: 'Delete' })
    await waitFor(() => expect(dispatched(calls)).toEqual([{ type: 'DeleteMany', node_ids: ['F'] }]))
  })
})

describe('what became of the chosen entries (audit round 98)', () => {
  const api = (more) => installBridge(root(bridgeLeaf('A', 'alpha'), bridgeLeaf('B', 'beta')), more)

  it('an undone import is no longer counted at the export button', async () => {
    api({ open: () => ({ ok: true, session: 's', tree: root(bridgeLeaf('A', 'alpha'), bridgeLeaf('B', 'beta')), can_undo: true }),
      undo: () => ({ ok: true, session: 's', tree: root(bridgeLeaf('A', 'alpha')), can_undo: false, can_redo: true }) })
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    fireEvent.click(screen.getByText(/beta/), { ctrlKey: true })
    expect(document.querySelector('.count-badge').textContent).toBe('2')
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true })
    await waitFor(() => expect(screen.queryByText(/beta/)).toBeNull())
    expect(document.querySelector('.count-badge').textContent).toBe('1')
  })

  it('a refused "open in the PDF tool" says why', async () => {
    api({ open_node_in_pdftool: () => ({ ok: false, error: 'Dieser Eintrag ist bereits im PDF-Tool geöffnet.' }) })
    render(<App />)
    fireEvent.contextMenu(await screen.findByText(/alpha/))
    fireEvent.click(await screen.findByText(/Im PDF-Tool öffnen/))
    expect(await screen.findByText(/bereits im PDF-Tool/)).toBeTruthy()
  })

  it('an entry carried with the keyboard is kept in view at every step', async () => {
    api()
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    const seen = []
    Element.prototype.scrollIntoView = function () { seen.push(this.textContent) }
    try {
      fireEvent.keyDown(window, { key: 'Insert' })
      seen.length = 0
      fireEvent.keyDown(window, { key: 'ArrowDown' })
      expect(seen.join()).toMatch(/alpha/)
    } finally { delete Element.prototype.scrollIntoView }
  })
})
