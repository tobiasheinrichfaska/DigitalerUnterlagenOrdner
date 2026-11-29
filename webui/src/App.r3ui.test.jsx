// Regression tests for the round-3 UI audit (R3-UI-1 … R3-UI-3, R3-UI-5, R3-UI-6).
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'

const leaf = (id, name, tags = []) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, tags, children: [] })
const folder = (id, name, children, extra = {}) => ({ id, name, is_folder: true, collapsed: false, tags: [], children, ...extra })
const root = (children) => ({ id: 'root', name: 'Dok', is_folder: true, children })

function installApi(tree) {
  const calls = []
  const resp = () => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false })
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: resp, dispatch: resp, import_bytes: () => ({ ...resp(), imported: 1 }),
    set_dirty: () => ({ ok: true }), page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }), render_window: () => ({ ok: true, pages: [] }),
  }
  const api = new Proxy({}, { get(t, p) {
    if (typeof p !== 'string' || p === 'then') return undefined
    return (...a) => { calls.push({ method: p, args: a }); return (base[p] || (() => ({ ok: true })))(...a) }
  } })
  window.pywebview = { api }
  return calls
}
const dispatches = (calls) => calls.filter((c) => c.method === 'dispatch').map((c) => c.args[1])
const settle = () => new Promise((r) => setTimeout(r, 120))
const DT = () => ({ types: [], setData() {}, effectAllowed: '' })

beforeEach(() => { try { localStorage.clear() } catch { /* */ } })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

describe('R3-UI-1 drop onto itself', () => {
  const T = root([folder('F', 'Aussen', [leaf('L', 'Blatt')]), leaf('Z', 'Zuletzt')])
  it('single: dropping a row on itself dispatches nothing', async () => {
    const calls = installApi(T)
    render(<App />)
    await screen.findByText(/Blatt/)
    const l = screen.getByText(/Blatt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(l, { dataTransfer: dt })
    fireEvent.dragOver(l, { dataTransfer: dt })
    fireEvent.drop(l, { dataTransfer: dt })
    await settle()
    expect(dispatches(calls)).toEqual([])
  })
  it('multi-select: dropping the primary on itself dispatches nothing', async () => {
    const calls = installApi(T)
    render(<App />)
    await screen.findByText(/Blatt/)
    fireEvent.click(screen.getByText(/Blatt/))
    fireEvent.click(screen.getByText(/Zuletzt/), { ctrlKey: true })
    const z = screen.getByText(/Zuletzt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(z, { dataTransfer: dt })
    fireEvent.dragOver(z, { dataTransfer: dt })
    fireEvent.drop(z, { dataTransfer: dt })
    await settle()
    expect(dispatches(calls)).toEqual([])
  })
})

describe('R3-UI-2 OS file drop on the empty tree area', () => {
  it('imports exactly once, into the root', async () => {
    const calls = installApi(root([leaf('A', 'Telekom')]))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    const file = new File(['%PDF-1.4'], 'x.pdf', { type: 'application/pdf' })
    fireEvent.drop(container.querySelector('ul.tree'), { dataTransfer: { types: ['Files'], files: [file] } })
    await settle()
    const imp = calls.filter((c) => c.method === 'import_bytes')
    expect(imp.length).toBe(1)
    expect(imp[0].args[3]).toBe('root')
  })
})

describe('R3-UI-3 keyboard navigation in a filtered view', () => {
  it('ArrowDown stays on visible rows', async () => {
    installApi(root([leaf('A', 'Telekom', ['Steuer']), leaf('C', 'Sonstiges'), leaf('D', 'Drittes', ['Steuer'])]))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    fireEvent.change(container.querySelector('.tvb-search input'), { target: { value: 'Steuer' } })
    expect(screen.queryByText(/Sonstiges/)).toBeNull()
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    await waitFor(() => {})
    const sel = [...container.querySelectorAll('.row.selected')].map((r) => r.textContent)
    expect(sel.join('')).toMatch(/Drittes/)
  })
  it('ArrowDown enters a folder that is persisted-collapsed but shown expanded in the view', async () => {
    installApi(root([
      leaf('A', 'Telekom', ['Steuer']),
      folder('F', 'Mappe', [leaf('K', 'Kindblatt', ['Steuer'])], { collapsed: true, tags: ['Steuer'] }),
    ]))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    fireEvent.change(container.querySelector('.tvb-search input'), { target: { value: 'Steuer' } })
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    await waitFor(() => {})
    const sel = [...container.querySelectorAll('.row.selected')].map((r) => r.textContent)
    expect(sel.join('')).toMatch(/Kindblatt/)
  })
})

describe('R3-UI-5 folder dropped onto its own descendant', () => {
  it('dispatches nothing and shows no drop-into marker', async () => {
    const calls = installApi(root([folder('F', 'Aussen', [folder('G', 'Innen', [])])]))
    render(<App />)
    await screen.findByText(/Innen/)
    const dt = DT()
    const outer = screen.getByText(/Aussen/).closest('.row')
    const inner = screen.getByText(/Innen/).closest('.row')
    inner.getBoundingClientRect = () => ({ top: 0, height: 100, left: 0 })
    fireEvent.dragStart(outer, { dataTransfer: dt })
    fireEvent.dragOver(inner, { dataTransfer: dt, clientY: 50 })
    expect(inner.className).not.toMatch(/drop-into/)
    fireEvent.drop(inner, { dataTransfer: dt, clientY: 50 })
    await settle()
    expect(dispatches(calls)).toEqual([])
  })
})

describe('R3-UI-6 context-menu delete asks like the Delete key', () => {
  const T = root([folder('F', 'Ordner', [leaf('K', 'Kind')])])
  async function openMenuDelete() {
    const calls = installApi(T)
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
    expect(dispatches(calls)).toEqual([])
  })
  it('accepted confirm → deletes the folder', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const calls = await openMenuDelete()
    expect(dispatches(calls)).toEqual([{ type: 'DeleteMany', node_ids: ['F'] }])
  })
})
